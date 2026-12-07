import json
from dataclasses import dataclass

from store import canonical, fail, identifier
from wiring.presets import DeskPreset, encode_preset, normalize_presets
from wiring.sources import SourceLayout, encode_layout, normalize_layout


@dataclass(frozen=True)
class WiringDraft:
    draft: str
    layout: SourceLayout
    presets: tuple[DeskPreset, ...]


def initialize_drafts(db):
    db.execute('CREATE TABLE IF NOT EXISTS drafts (name TEXT PRIMARY KEY, body TEXT NOT NULL)')


def encode_draft(draft):
    return {
        'draft': draft.draft,
        'layout': encode_layout(draft.layout),
        'presets': [encode_preset(preset) for preset in draft.presets],
    }


def make_draft(name, layout, presets):
    name = identifier(name, 'draft')
    normalized = normalize_layout(layout)
    return WiringDraft(name, normalized, normalize_presets(presets, normalized))


def save_draft(db, name, layout, presets):
    draft = make_draft(name, layout, presets)
    db.execute(
        'INSERT INTO drafts VALUES (?, ?) ON CONFLICT(name) DO UPDATE SET body = excluded.body',
        (draft.draft, canonical(encode_draft(draft))),
    )
    return draft


def load_draft(db, name):
    name = identifier(name, 'draft')
    row = db.execute('SELECT body FROM drafts WHERE name = ?', (name,)).fetchone()
    if row is None:
        fail(404, 'draft_not_found', draft=name)
    value = json.loads(row['body'])
    return make_draft(name, value['layout'], value['presets'])
