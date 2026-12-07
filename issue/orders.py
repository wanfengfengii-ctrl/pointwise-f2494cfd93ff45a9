import json
from dataclasses import asdict, dataclass

from issue.session import load_session, set_current_issue
from store import artifact_id, canonical, counter, fail, fields, identifier, sign, verify
from wiring.presets import encode_preset, preset_for_desk
from wiring.revisions import load_revision


@dataclass(frozen=True)
class PreparationOrder:
    session: str
    round: int
    desk: str
    revision_id: str
    preset: dict


def initialize_orders(db):
    db.execute('''CREATE TABLE IF NOT EXISTS orders (
        order_id TEXT PRIMARY KEY, session TEXT NOT NULL REFERENCES sessions(session),
        round INTEGER NOT NULL, desk TEXT NOT NULL, body TEXT NOT NULL,
        UNIQUE(session, round, desk)
    )''')


def decode_order(data):
    fields(data, ('session', 'round', 'desk', 'revision_id', 'preset'))
    for key in ('session', 'desk', 'revision_id'):
        identifier(data[key], key)
    counter(data['round'], 1)
    fields(data['preset'], ('desk', 'channels', 'limit_db'))
    return PreparationOrder(**data)


def verify_order(value, key):
    return decode_order(verify(value, 'prepare', key))


def load_order(db, order_id):
    row = db.execute('SELECT body FROM orders WHERE order_id = ?', (order_id,)).fetchone()
    if row is None:
        fail(409, 'unknown_order', order_id=order_id)
    return json.loads(row['body'])


def orders_for_round(db, state, round_number):
    round_number = counter(round_number, 1)
    rows = db.execute('SELECT desk, body FROM orders WHERE session = ? AND round = ?', (state.session, round_number))
    found = {row['desk']: json.loads(row['body']) for row in rows}
    if not found:
        fail(404, 'issue_round_not_found', session=state.session, round=round_number)
    return [found[desk] for desk in state.desks]


def load_active_orders(db, state):
    if state.round == 0:
        fail(409, 'not_issued', session=state.session)
    return orders_for_round(db, state, state.round)


def issue_orders(db, keys, session, revision_id):
    state = load_session(db, session)
    if state.opened:
        fail(409, 'session_open', session=session)
    revision = load_revision(db, revision_id)
    if set(revision.layout.desks) != set(state.desks):
        fail(409, 'revision_desks_mismatch', session=session)
    if state.revision_id == revision_id:
        return load_active_orders(db, state)
    round_number = state.round + 1
    orders = []
    for desk in state.desks:
        group = encode_preset(preset_for_desk(revision.presets, desk))
        order = PreparationOrder(session, round_number, desk, revision_id, group)
        envelope = sign('prepare', asdict(order), keys[desk])
        db.execute('INSERT INTO orders VALUES (?, ?, ?, ?, ?)', (artifact_id(envelope), session, round_number, desk, canonical(envelope)))
        orders.append(envelope)
    set_current_issue(db, state, round_number, revision_id)
    return orders
