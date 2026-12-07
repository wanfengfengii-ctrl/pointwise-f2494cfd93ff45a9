import json
from dataclasses import asdict, dataclass

from issue.orders import decode_order, load_active_orders
from issue.receipts import current_install_receipts, record_install_receipt
from issue.session import load_session, mark_open
from store import array, artifact_data, artifact_id, canonical, fail, identifier, same, sign


@dataclass(frozen=True)
class OpeningBasis:
    session: str
    round: int
    revision_id: str
    protected_desk: str | None
    orders: dict[str, dict]
    receipts: dict[str, dict]
    passes: dict[str, dict]


def initialize_openings(db):
    db.execute('CREATE TABLE IF NOT EXISTS openings (session TEXT PRIMARY KEY REFERENCES sessions(session), body TEXT NOT NULL)')


def load_opening(db, session):
    row = db.execute('SELECT body FROM openings WHERE session = ?', (session,)).fetchone()
    if row is None:
        fail(404, 'opening_not_found', session=session)
    return OpeningBasis(**json.loads(row['body']))


def opening_data(order, order_id, install_id, protected_desk):
    return {
        'session': order.session, 'desk': order.desk, 'round': order.round,
        'revision_id': order.revision_id, 'order_id': order_id, 'install_id': install_id,
        'protected_desk': protected_desk if order.desk == protected_desk else None,
    }


def open_session(db, keys, session, submitted, protected_desk=None):
    state = load_session(db, session)
    if protected_desk is not None:
        protected_desk = identifier(protected_desk, 'protected_desk')
        if protected_desk not in state.desks:
            fail(409, 'unknown_protected_desk', desk=protected_desk)
    orders = {order['data']['desk']: order for order in load_active_orders(db, state)}
    supplied = {}
    for receipt in array(submitted):
        data = artifact_data(receipt, 'install')
        desk = identifier(data.get('desk'), 'desk')
        if desk in supplied:
            fail(409, 'duplicate_opening_desk', desk=desk)
        if desk not in orders or data.get('order_id') != artifact_id(orders[desk]):
            fail(409, 'not_current_receipt', desk=desk)
        supplied[desk] = receipt
    missing = [desk for desk in state.desks if desk not in supplied]
    if missing:
        fail(409, 'opening_incomplete', missing_desks=missing)
    if state.opened:
        previous = load_opening(db, session)
        if not same(supplied, previous.receipts) or previous.protected_desk != protected_desk:
            fail(409, 'opening_conflict', session=session)
        return previous
    for desk in state.desks:
        record_install_receipt(db, keys, session, supplied[desk])
    received = {item['data']['desk']: item for item in current_install_receipts(db, state)}
    passes = {}
    for desk in state.desks:
        order = decode_order(orders[desk]['data'])
        data = opening_data(order, artifact_id(orders[desk]), artifact_id(received[desk]), protected_desk)
        passes[desk] = sign('opening', data, keys[desk])
    opening = OpeningBasis(session, state.round, state.revision_id, protected_desk, orders, received, passes)
    mark_open(db, state)
    db.execute('INSERT INTO openings VALUES (?, ?)', (session, canonical(asdict(opening))))
    return opening
