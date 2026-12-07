import json
import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path

from store import canonical, fail


def guard_path(db_path):
    return str(db_path) + '.guard.sqlite3'


@contextmanager
def guard_transaction(path, *, write):
    with closing(sqlite3.connect(path, timeout=5, isolation_level=None)) as connection:
        connection.row_factory = sqlite3.Row
        connection.execute('PRAGMA foreign_keys = ON')
        with connection:
            connection.execute('BEGIN IMMEDIATE' if write else 'BEGIN')
            yield connection


def initialize_guard(path, desk):
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    with guard_transaction(target, write=True) as db:
        db.execute('CREATE TABLE IF NOT EXISTS guard_identity (slot INTEGER PRIMARY KEY CHECK(slot = 1), body TEXT NOT NULL)')
        stored = db.execute('SELECT body FROM guard_identity WHERE slot = 1').fetchone()
        body = canonical({'service': 'desk-guard', 'desk': desk})
        if stored is None:
            db.execute('INSERT INTO guard_identity VALUES (1, ?)', (body,))
        elif stored['body'] != body:
            raise ValueError('Guard ledger belongs to another desk identity')
        db.execute('''CREATE TABLE IF NOT EXISTS guard_anchors (
            session TEXT PRIMARY KEY, opening_id TEXT NOT NULL, resumed INTEGER NOT NULL DEFAULT 0
        )''')
        db.execute('''CREATE TABLE IF NOT EXISTS guard_listening (
            session TEXT NOT NULL, operation TEXT NOT NULL, sequence INTEGER NOT NULL, body TEXT NOT NULL,
            PRIMARY KEY(session, operation), UNIQUE(session, sequence)
        )''')


def anchor_guard(path, session, opening_id):
    with guard_transaction(path, write=True) as db:
        db.execute('INSERT OR IGNORE INTO guard_anchors VALUES (?, ?, 0)', (session, opening_id))


def load_guard_anchor(path, session):
    with guard_transaction(path, write=False) as db:
        row = db.execute('SELECT opening_id FROM guard_anchors WHERE session = ?', (session,)).fetchone()
        return row['opening_id'] if row is not None else None


def guard_anchor_state(path, session):
    if not Path(path).exists():
        return None
    with guard_transaction(path, write=False) as db:
        row = db.execute('SELECT opening_id, resumed FROM guard_anchors WHERE session = ?', (session,)).fetchone()
        return None if row is None else (row['opening_id'], bool(row['resumed']))


def mark_guard_resumed(path, session):
    with guard_transaction(path, write=True) as db:
        db.execute('UPDATE guard_anchors SET resumed = 1 WHERE session = ?', (session,))


def write_guard_listening(path, session, operation, sequence, envelope):
    with guard_transaction(path, write=True) as db:
        prior = db.execute(
            'SELECT body FROM guard_listening WHERE session = ? AND operation = ?', (session, operation),
        ).fetchone()
        if prior is not None:
            if prior['body'] != canonical(envelope):
                fail(409, 'operation_conflict', operation=operation)
            return False
        db.execute(
            'INSERT INTO guard_listening VALUES (?, ?, ?, ?)',
            (session, operation, sequence, canonical(envelope)),
        )
        return True


def list_guard_listening(path, session):
    if not Path(path).exists():
        return []
    with guard_transaction(path, write=False) as db:
        rows = db.execute(
            'SELECT body FROM guard_listening WHERE session = ? ORDER BY sequence', (session,),
        )
        return [json.loads(row['body']) for row in rows]


def guard_last_sequence(path, session):
    if not Path(path).exists():
        return None
    with guard_transaction(path, write=False) as db:
        row = db.execute(
            'SELECT COALESCE(MAX(sequence), 0) AS last FROM guard_listening WHERE session = ?', (session,),
        ).fetchone()
        if row is None:
            return None
        return row['last']
