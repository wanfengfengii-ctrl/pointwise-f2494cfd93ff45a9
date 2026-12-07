from dataclasses import asdict, dataclass

from archive.coverage import check_coverage, order_received_records
from archive.intake import receive_materials
from archive.provenance import load_archive_context
from store import canonical, fingerprint
from wiring.revisions import encode_revision


@dataclass(frozen=True)
class SealedVolume:
    volume_id: str
    body: str


def initialize_volumes(db):
    db.execute('''CREATE TABLE IF NOT EXISTS volumes (
        volume_id TEXT PRIMARY KEY, session TEXT UNIQUE NOT NULL REFERENCES openings(session), body TEXT NOT NULL
    )''')


def load_sealed_volume(db, volume_id):
    row = db.execute('SELECT body FROM volumes WHERE volume_id = ?', (volume_id,)).fetchone()
    return SealedVolume(volume_id, row['body']) if row is not None else None


def seal_session(db, keys, session, finishes, records):
    context = load_archive_context(db, session)
    received = receive_materials(db, context, keys, finishes, records)
    previous = db.execute('SELECT volume_id FROM volumes WHERE session = ?', (session,)).fetchone()
    if previous is not None:
        return {'status': 'sealed', 'volume_id': previous['volume_id']}
    coverage = check_coverage(context, received)
    if not coverage.complete:
        return {'status': 'incomplete', **asdict(coverage)}
    opening = context.opening
    core = {
        'session': session, 'round': opening.round, 'revision': encode_revision(context.revision),
        'desks': [
            {
                'desk': desk, 'order': opening.orders[desk], 'install': opening.receipts[desk],
                'opening': opening.passes[desk], 'finish': received.finishes[desk],
                'records': order_received_records(received, desk),
            }
            for desk in context.desks
        ],
    }
    volume_id = fingerprint('volume', core)
    volume = SealedVolume(volume_id, canonical({'volume_id': volume_id, **core}))
    db.execute('INSERT INTO volumes VALUES (?, ?, ?)', (volume.volume_id, session, volume.body))
    return {'status': 'sealed', 'volume_id': volume.volume_id}
