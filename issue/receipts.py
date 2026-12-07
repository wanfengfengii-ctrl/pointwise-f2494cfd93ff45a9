import json

from desk.install import installation_facts
from issue.orders import decode_order, load_active_orders, load_order, orders_for_round
from store import artifact_data, artifact_id, canonical, fail, identifier, same, verify


def initialize_returned_receipts(db):
    db.execute('''CREATE TABLE IF NOT EXISTS returned_installations (
        order_id TEXT PRIMARY KEY REFERENCES orders(order_id), body TEXT NOT NULL
    )''')


def record_install_receipt(db, keys, session, receipt):
    source = artifact_data(receipt, 'install')
    desk = identifier(source.get('desk'), 'desk')
    if desk not in keys:
        fail(409, 'unknown_receipt_desk', desk=desk)
    data = verify(receipt, 'install', keys[desk])
    order_id = identifier(data.get('order_id'), 'order_id')
    order = decode_order(load_order(db, order_id)['data'])
    if session != order.session or not same(data, installation_facts(order, order_id)):
        fail(409, 'install_origin_mismatch', session=session, order_id=order_id)
    existing = db.execute('SELECT body FROM returned_installations WHERE order_id = ?', (order_id,)).fetchone()
    body = canonical(receipt)
    if existing is not None and existing['body'] != body:
        fail(409, 'receipt_conflict', order_id=order_id)
    db.execute('INSERT OR IGNORE INTO returned_installations VALUES (?, ?)', (order_id, body))
    return receipt


def current_install_receipts(db, state, round_number=None):
    orders = load_active_orders(db, state) if round_number is None else orders_for_round(db, state, round_number)
    receipts = []
    for order in orders:
        row = db.execute('SELECT body FROM returned_installations WHERE order_id = ?', (artifact_id(order),)).fetchone()
        if row is not None:
            receipts.append(json.loads(row['body']))
    return receipts
