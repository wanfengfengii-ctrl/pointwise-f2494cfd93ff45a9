import json
from dataclasses import dataclass

from archive.provenance import validate_finish_origin, validate_listening_origin
from archive.recovery import receive_recovery
from store import array, canonical, fail


@dataclass(frozen=True)
class ReceivedMaterials:
    finishes: dict[str, dict]
    records: dict[str, dict[int, dict]]
    recoveries: dict[str, dict]


def initialize_intake(db):
    db.execute('''CREATE TABLE IF NOT EXISTS received_finishes (
        session TEXT NOT NULL REFERENCES openings(session), desk TEXT NOT NULL, body TEXT NOT NULL,
        PRIMARY KEY(session, desk)
    )''')
    db.execute('''CREATE TABLE IF NOT EXISTS received_listening (
        session TEXT NOT NULL, desk TEXT NOT NULL, sequence INTEGER NOT NULL, body TEXT NOT NULL,
        PRIMARY KEY(session, desk, sequence), FOREIGN KEY(session, desk) REFERENCES received_finishes(session, desk)
    )''')


def load_received(db, session):
    finishes = {
        row['desk']: json.loads(row['body'])
        for row in db.execute('SELECT desk, body FROM received_finishes WHERE session = ?', (session,))
    }
    records = {}
    for row in db.execute('SELECT desk, sequence, body FROM received_listening WHERE session = ?', (session,)):
        records.setdefault(row['desk'], {})[row['sequence']] = json.loads(row['body'])
    recoveries = {
        row['desk']: json.loads(row['body'])
        for row in db.execute('SELECT desk, body FROM received_recoveries WHERE session = ?', (session,))
    }
    return ReceivedMaterials(finishes, records, recoveries)


def receive_materials(db, context, keys, finishes, records, recovery=None):
    session = context.opening.session
    received = load_received(db, session)
    if recovery is not None:
        boundary = receive_recovery(db, context, keys, recovery)
        received.recoveries[boundary.desk] = boundary.envelope
    for envelope in array(finishes):
        finish = validate_finish_origin(context, keys, envelope)
        previous = received.finishes.get(finish.desk)
        body = canonical(envelope)
        if previous is not None and canonical(previous) != body:
            fail(409, 'finish_material_conflict', desk=finish.desk)
        db.execute('INSERT OR IGNORE INTO received_finishes VALUES (?, ?, ?)', (session, finish.desk, body))
        received.finishes[finish.desk] = envelope
    for envelope in array(records):
        record = validate_listening_origin(context, keys, envelope, received.recoveries)
        finish = received.finishes.get(record.desk)
        if finish is None:
            fail(409, 'finish_required', desk=record.desk)
        if record.sequence > finish['data']['last_sequence']:
            fail(409, 'record_outside_finish', desk=record.desk, sequence=record.sequence)
        desk_records = received.records.setdefault(record.desk, {})
        previous = desk_records.get(record.sequence)
        body = canonical(envelope)
        if previous is not None and canonical(previous) != body:
            fail(409, 'listening_material_conflict', desk=record.desk, sequence=record.sequence)
        db.execute('INSERT OR IGNORE INTO received_listening VALUES (?, ?, ?, ?)', (session, record.desk, record.sequence, body))
        desk_records[record.sequence] = envelope
    return received
