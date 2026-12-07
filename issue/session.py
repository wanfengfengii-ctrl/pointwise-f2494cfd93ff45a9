import json
from dataclasses import dataclass

from store import canonical, fail, identifier
from wiring.sources import normalize_desks


@dataclass(frozen=True)
class RehearsalSession:
    session: str
    desks: tuple[str, ...]
    round: int
    revision_id: str | None
    opened: bool


def initialize_sessions(db):
    db.execute('''CREATE TABLE IF NOT EXISTS sessions (
        session TEXT PRIMARY KEY, desks TEXT NOT NULL, round INTEGER NOT NULL DEFAULT 0,
        revision_id TEXT REFERENCES revisions(revision_id), opened INTEGER NOT NULL DEFAULT 0
    )''')


def load_session(db, session):
    session = identifier(session, 'session')
    row = db.execute('SELECT * FROM sessions WHERE session = ?', (session,)).fetchone()
    if row is None:
        fail(404, 'session_not_found', session=session)
    return RehearsalSession(session, tuple(json.loads(row['desks'])), row['round'], row['revision_id'], bool(row['opened']))


def create_session(db, session, desks):
    session = identifier(session, 'session')
    desks = normalize_desks(desks)
    db.execute('INSERT OR IGNORE INTO sessions(session, desks) VALUES (?, ?)', (session, canonical(desks)))
    stored = load_session(db, session)
    if stored.desks != desks:
        fail(409, 'session_desks_conflict', session=session)
    return stored


def set_current_issue(db, state, round_number, revision_id):
    changed = db.execute(
        'UPDATE sessions SET round = ?, revision_id = ? WHERE session = ? AND round = ? AND opened = 0',
        (round_number, revision_id, state.session, state.round),
    )
    if changed.rowcount != 1:
        fail(409, 'issue_state_changed', session=state.session)


def mark_open(db, state):
    changed = db.execute(
        'UPDATE sessions SET opened = 1 WHERE session = ? AND round = ? AND opened = 0',
        (state.session, state.round),
    )
    if changed.rowcount != 1:
        fail(409, 'issue_state_changed', session=state.session)
