import json
from dataclasses import asdict, dataclass

from desk.lock import require_locked_patch
from monitor.receipts import last_sequence, list_listening_receipts
from store import canonical, fail, identifier, sign


@dataclass(frozen=True)
class FinishReceipt:
    session: str
    desk: str
    operation: str
    last_sequence: int
    revision_id: str
    order_id: str
    install_id: str
    opening_id: str


def initialize_finishes(db):
    db.execute('CREATE TABLE IF NOT EXISTS finishes (session TEXT PRIMARY KEY REFERENCES patches(session), body TEXT NOT NULL)')


def load_finish(db, session):
    row = db.execute('SELECT body FROM finishes WHERE session = ?', (session,)).fetchone()
    return json.loads(row['body']) if row is not None else None


def finish_checks(db, desk, key, session, operation):
    operation = identifier(operation, 'operation')
    patch = require_locked_patch(db, desk, session)
    envelope = load_finish(db, session)
    if envelope is None:
        receipt = FinishReceipt(
            session, desk, operation, last_sequence(db, session), patch.revision.revision_id,
            patch.order_id, patch.install_id, patch.opening_id,
        )
        envelope = sign('finish', asdict(receipt), key)
        db.execute('INSERT INTO finishes VALUES (?, ?)', (session, canonical(envelope)))
    elif envelope['data']['operation'] != operation:
        fail(409, 'finish_conflict', session=session)
    return {'finish': envelope, 'records': list_listening_receipts(db, session, envelope['data']['last_sequence'])}
