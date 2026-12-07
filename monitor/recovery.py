import json
from dataclasses import asdict, dataclass

from store import artifact_id, canonical, identifier, sign


@dataclass(frozen=True)
class RecoveryBoundary:
    session: str
    desk: str
    recovery_id: str
    old_last_sequence: int
    revision_id: str
    order_id: str
    install_id: str
    opening_id: str
    old_segment_id: str
    new_segment_id: str


def initialize_recoveries(db):
    db.execute('''CREATE TABLE IF NOT EXISTS recoveries (
        session TEXT PRIMARY KEY REFERENCES patches(session), body TEXT NOT NULL
    )''')


def load_recovery(db, session):
    row = db.execute('SELECT body FROM recoveries WHERE session = ?', (session,)).fetchone()
    return json.loads(row['body']) if row is not None else None


def build_recovery(db, key, session, desk, recovery_id, old_last_sequence, patch, segment_ids):
    data = asdict(RecoveryBoundary(
        identifier(session, 'session'), desk, identifier(recovery_id, 'recovery_id'), old_last_sequence,
        patch.revision.revision_id, patch.order_id, patch.install_id, patch.opening_id,
        segment_ids['old'], segment_ids['new'],
    ))
    envelope = sign('recovery', data, key)
    db.execute('INSERT INTO recoveries VALUES (?, ?)', (session, canonical(envelope)))
    return envelope


def recovery_id(envelope):
    return artifact_id(envelope)
