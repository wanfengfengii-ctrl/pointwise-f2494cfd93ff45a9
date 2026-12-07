import json
from dataclasses import dataclass, fields as dataclass_fields

from monitor.recovery import RecoveryBoundary
from store import artifact_id, canonical, counter, fail, fields, identifier, verify


@dataclass(frozen=True)
class ReceivedRecovery:
    session: str
    desk: str
    envelope: dict


def initialize_console_recoveries(db):
    db.execute('''CREATE TABLE IF NOT EXISTS received_recoveries (
        session TEXT NOT NULL REFERENCES openings(session), desk TEXT NOT NULL, body TEXT NOT NULL,
        PRIMARY KEY(session, desk)
    )''')


def load_received_recovery(db, session, desk):
    row = db.execute(
        'SELECT body FROM received_recoveries WHERE session = ? AND desk = ?', (session, desk),
    ).fetchone()
    return json.loads(row['body']) if row is not None else None


def validate_recovery_origin(context, keys, envelope):
    if type(envelope) is not dict:
        fail(409, 'invalid_evidence', kind='recovery')
    source = envelope.get('data')
    if type(source) is not dict:
        fail(409, 'invalid_evidence', kind='recovery')
    desk = identifier(source.get('desk'), 'desk')
    if desk not in context.desks:
        fail(409, 'material_origin_mismatch', desk=desk)
    data = verify(envelope, 'recovery', keys[desk])
    fields(data, tuple(field.name for field in dataclass_fields(RecoveryBoundary)))
    origin = context.opening
    expected = {
        'session': origin.session, 'revision_id': origin.revision_id,
        'order_id': artifact_id(origin.orders[desk]), 'install_id': artifact_id(origin.receipts[desk]),
        'opening_id': artifact_id(origin.passes[desk]),
    }
    if any(data[name] != value for name, value in expected.items()):
        fail(409, 'material_origin_mismatch', desk=desk, kind='recovery')
    identifier(data['recovery_id'], 'recovery_id')
    counter(data['old_last_sequence'])
    if context.opening.protected_desk != desk:
        fail(409, 'desk_not_protected', desk=desk)
    return ReceivedRecovery(origin.session, desk, envelope)


def receive_recovery(db, context, keys, envelope):
    if envelope is None:
        return None
    recovery = validate_recovery_origin(context, keys, envelope)
    previous = load_received_recovery(db, recovery.session, recovery.desk)
    body = canonical(envelope)
    if previous is not None and canonical(previous) != body:
        fail(409, 'recovery_material_conflict', desk=recovery.desk)
    db.execute(
        'INSERT OR IGNORE INTO received_recoveries VALUES (?, ?, ?)',
        (recovery.session, recovery.desk, body),
    )
    return recovery
