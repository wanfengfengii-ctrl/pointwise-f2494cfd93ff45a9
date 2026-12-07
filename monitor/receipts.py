import json
from dataclasses import asdict, dataclass

from store import canonical, sign


@dataclass(frozen=True)
class ListeningReceipt:
    session: str
    desk: str
    operation: str
    sequence: int
    channel: str
    db: int
    path: tuple[str, ...]
    over_limit: bool
    revision_id: str
    order_id: str
    install_id: str
    opening_id: str


def initialize_listening_receipts(db):
    db.execute('''CREATE TABLE IF NOT EXISTS listening (
        session TEXT NOT NULL REFERENCES patches(session), operation TEXT NOT NULL,
        sequence INTEGER NOT NULL CHECK(sequence > 0), body TEXT NOT NULL,
        PRIMARY KEY(session, operation), UNIQUE(session, sequence)
    )''')


def get_listening_receipt(db, session, operation):
    row = db.execute('SELECT body FROM listening WHERE session = ? AND operation = ?', (session, operation)).fetchone()
    return json.loads(row['body']) if row is not None else None


def last_sequence(db, session):
    row = db.execute('SELECT COALESCE(MAX(sequence), 0) AS last FROM listening WHERE session = ?', (session,)).fetchone()
    return row['last']


def append_listening_receipt(db, receipt, key):
    data = asdict(receipt)
    data['path'] = list(receipt.path)
    envelope = sign('listening', data, key)
    db.execute(
        'INSERT INTO listening VALUES (?, ?, ?, ?)',
        (receipt.session, receipt.operation, receipt.sequence, canonical(envelope)),
    )
    return envelope


def list_listening_receipts(db, session, last):
    rows = db.execute('SELECT body FROM listening WHERE session = ? AND sequence <= ? ORDER BY sequence', (session, last))
    return [json.loads(row['body']) for row in rows]
