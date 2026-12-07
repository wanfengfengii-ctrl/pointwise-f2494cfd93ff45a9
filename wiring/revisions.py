import json
from dataclasses import dataclass

from store import canonical, fail, fields, fingerprint, identifier, same
from wiring.check import resolve_paths
from wiring.drafts import load_draft
from wiring.presets import DeskPreset, encode_preset, normalize_presets
from wiring.sources import SourceLayout, encode_layout, normalize_layout


@dataclass(frozen=True)
class FrozenRevision:
    revision_id: str
    layout: SourceLayout
    presets: tuple[DeskPreset, ...]
    paths: dict[str, tuple[str, ...]]


def snapshot(layout, presets, paths):
    return {
        'layout': encode_layout(layout),
        'presets': [encode_preset(preset) for preset in presets],
        'paths': {channel: list(path) for channel, path in paths.items()},
    }


def encode_revision(revision):
    return {'revision_id': revision.revision_id, **snapshot(revision.layout, revision.presets, revision.paths)}


def freeze(layout, presets):
    report = resolve_paths(layout)
    if report.errors:
        fail(422, 'invalid_routes', diagnostics=list(report.errors))
    core = snapshot(layout, presets, report.paths)
    return FrozenRevision(fingerprint('revision', core), layout, presets, report.paths)


def decode_revision(value):
    fields(value, ('revision_id', 'layout', 'presets', 'paths'))
    layout = normalize_layout(value['layout'])
    revision = freeze(layout, normalize_presets(value['presets'], layout))
    if not same(value, encode_revision(revision)):
        fail(409, 'revision_content_mismatch')
    return revision


def initialize_revisions(db):
    db.execute('CREATE TABLE IF NOT EXISTS revisions (revision_id TEXT PRIMARY KEY, body TEXT NOT NULL)')


def publish_revision(db, draft_name):
    draft = load_draft(db, draft_name)
    revision = freeze(draft.layout, draft.presets)
    db.execute('INSERT OR IGNORE INTO revisions VALUES (?, ?)', (revision.revision_id, canonical(encode_revision(revision))))
    return revision


def load_revision(db, revision_id):
    revision_id = identifier(revision_id, 'revision_id')
    row = db.execute('SELECT body FROM revisions WHERE revision_id = ?', (revision_id,)).fetchone()
    if row is None:
        fail(404, 'revision_not_found', revision_id=revision_id)
    return decode_revision(json.loads(row['body']))


def comparison(left, right, key):
    return [
        {key: name, 'before': left.get(name), 'after': right.get(name)}
        for name in sorted(left.keys() | right.keys()) if left.get(name) != right.get(name)
    ]


def channel_facts(revision):
    return {
        route.ref.channel: {'desk': route.ref.desk, 'upstream': route.upstream, 'path': list(revision.paths[route.ref.channel])}
        for route in revision.layout.routes
    }


def compare_revisions(db, before, after):
    left, right = load_revision(db, before), load_revision(db, after)
    return {
        'before': left.revision_id,
        'after': right.revision_id,
        'host': {'before': left.layout.host, 'after': right.layout.host},
        'desk_order': {'before': list(left.layout.desks), 'after': list(right.layout.desks)},
        'channels': comparison(channel_facts(left), channel_facts(right), 'channel'),
        'presets': comparison(
            {preset.desk: encode_preset(preset) for preset in left.presets},
            {preset.desk: encode_preset(preset) for preset in right.presets}, 'desk',
        ),
    }
