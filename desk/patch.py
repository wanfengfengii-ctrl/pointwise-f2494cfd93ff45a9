import json
from dataclasses import asdict, dataclass

from issue.orders import PreparationOrder, decode_order
from store import canonical, fail
from wiring.revisions import FrozenRevision, decode_revision, encode_revision


@dataclass(frozen=True)
class InstalledPatch:
    order: PreparationOrder
    order_id: str
    install_id: str
    revision: FrozenRevision
    opening_id: str | None
    protected: bool = False


def initialize_patches(db):
    db.execute('CREATE TABLE IF NOT EXISTS patches (session TEXT PRIMARY KEY, body TEXT NOT NULL, opening_id TEXT)')


def load_patch(db, session):
    row = db.execute('SELECT body, opening_id FROM patches WHERE session = ?', (session,)).fetchone()
    if row is None:
        return None
    data = json.loads(row['body'])
    return InstalledPatch(
        decode_order(data['order']), data['order_id'], data['install_id'],
        decode_revision(data['revision']), row['opening_id'], bool(data.get('protected')),
    )


def write_installed_group(db, order, order_id, install_id, revision):
    body = {'order': asdict(order), 'order_id': order_id, 'install_id': install_id, 'revision': encode_revision(revision)}
    change = db.execute('''INSERT INTO patches VALUES (?, ?, NULL)
        ON CONFLICT(session) DO UPDATE SET body = excluded.body WHERE patches.opening_id IS NULL''',
        (order.session, canonical(body)))
    if change.rowcount != 1:
        fail(409, 'locked_patch', session=order.session)


def mark_protected(db, session):
    row = db.execute('SELECT body FROM patches WHERE session = ?', (session,)).fetchone()
    body = json.loads(row['body'])
    body['protected'] = True
    db.execute('UPDATE patches SET body = ? WHERE session = ?', (canonical(body), session))


def describe_patch(patch):
    group = patch.order.preset
    return {
        'session': patch.order.session, 'desk': patch.order.desk, 'round': patch.order.round,
        'revision_id': patch.revision.revision_id, 'order_id': patch.order_id, 'install_id': patch.install_id,
        'opening_id': patch.opening_id, 'preset': group,
        'upstream': {
            route.ref.channel: route.upstream for route in patch.revision.layout.routes
            if route.ref.channel in group['channels']
        },
    }
