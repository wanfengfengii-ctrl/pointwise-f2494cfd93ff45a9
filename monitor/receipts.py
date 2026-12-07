import json
from dataclasses import asdict, dataclass, fields as dataclass_fields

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
    segment_id: str | None = None


LISTENING_FIELDS = tuple(field.name for field in dataclass_fields(ListeningReceipt))
V1_LISTENING_FIELDS = tuple(name for name in LISTENING_FIELDS if name != 'segment_id')


def initialize_listening_receipts(db):
    db.execute('''CREATE TABLE IF NOT EXISTS listening (
        session TEXT NOT NULL REFERENCES patches(session), operation TEXT NOT NULL,
        sequence INTEGER NOT NULL CHECK(sequence > 0), body TEXT NOT NULL,
        PRIMARY KEY(session, operation), UNIQUE(session, sequence)
    )''')
    db.execute('''CREATE TABLE IF NOT EXISTS listening_segments (
        session TEXT NOT NULL, operation TEXT NOT NULL, segment_id TEXT NOT NULL,
        PRIMARY KEY(session, operation),
        FOREIGN KEY(session, operation) REFERENCES listening(session, operation)
    )''')


def get_listening_receipt(db, session, operation):
    row = db.execute('SELECT body FROM listening WHERE session = ? AND operation = ?', (session, operation)).fetchone()
    return json.loads(row['body']) if row is not None else None


def last_sequence(db, session):
    row = db.execute('SELECT COALESCE(MAX(sequence), 0) AS last FROM listening WHERE session = ?', (session,)).fetchone()
    return row['last']


def listening_envelope(receipt, key):
    data = asdict(receipt)
    data['path'] = list(receipt.path)
    if receipt.segment_id is None:
        data.pop('segment_id')
    return sign('listening', data, key)


def append_listening_receipt(db, receipt, key):
    envelope = listening_envelope(receipt, key)
    db.execute(
        'INSERT INTO listening VALUES (?, ?, ?, ?)',
        (receipt.session, receipt.operation, receipt.sequence, canonical(envelope)),
    )
    if receipt.segment_id is not None:
        db.execute(
            'INSERT INTO listening_segments VALUES (?, ?, ?)',
            (receipt.session, receipt.operation, receipt.segment_id),
        )
    return envelope


def list_listening_receipts(db, session, last):
    rows = db.execute('SELECT body FROM listening WHERE session = ? AND sequence <= ? ORDER BY sequence', (session, last))
    return [json.loads(row['body']) for row in rows]
