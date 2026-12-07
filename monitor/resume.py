from desk.lock import require_locked_patch
from monitor.finish import load_finish
from monitor.guard import guard_anchor_state, list_guard_listening, mark_guard_resumed
from monitor.recovery import build_recovery, load_recovery
from monitor.receipts import last_sequence
from monitor.segments import build_segment, segment_identifier
from store import BusinessError, canonical, fail, identifier


def protection_pending(session):
    raise BusinessError(202, 'protection_pending', session=session)


def resume_monitoring(db, desk, key, session, recovery_id, guard_file):
    session = identifier(session, 'session')
    recovery_id = identifier(recovery_id, 'recovery_id')
    existing = load_recovery(db, session)
    if existing is not None:
        if existing['data']['recovery_id'] != recovery_id:
            fail(409, 'recovery_conflict', session=session)
        data = existing['data']
        segment_new = build_segment(key, session, desk, data['opening_id'], 1, data['recovery_id'])
        return {
            'old_last_sequence': data['old_last_sequence'],
            'segment': segment_new,
            'recovery': existing,
        }
    if load_finish(db, session) is not None:
        fail(409, 'desk_finished', session=session)
    patch = require_locked_patch(db, desk, session)
    if not patch.protected:
        fail(409, 'desk_not_protected', session=session, desk=desk)
    state = guard_anchor_state(guard_file, session)
    if state is None:
        protection_pending(session)
    anchor, resumed = state
    if anchor != patch.opening_id:
        fail(409, 'invalid_evidence', kind='segment')
    guarded = list_guard_listening(guard_file, session)
    old_last = max((envelope['data']['sequence'] for envelope in guarded), default=0)
    for envelope in guarded:
        body = canonical(envelope)
        db.execute(
            'INSERT OR IGNORE INTO listening(session, operation, sequence, body) VALUES (?, ?, ?, ?)',
            (session, envelope['data']['operation'], envelope['data']['sequence'], body),
        )
        if envelope['data'].get('segment_id') is not None:
            db.execute(
                'INSERT OR IGNORE INTO listening_segments(session, operation, segment_id) VALUES (?, ?, ?)',
                (session, envelope['data']['operation'], envelope['data']['segment_id']),
            )
    if last_sequence(db, session) != old_last:
        fail(409, 'recovery_conflict', session=session)
    segment_old = build_segment(key, session, desk, patch.opening_id, 0)
    segment_new = build_segment(key, session, desk, patch.opening_id, 1, recovery_id)
    recovery = build_recovery(
        db, key, session, desk, recovery_id, old_last, patch,
        {'old': segment_identifier(segment_old), 'new': segment_identifier(segment_new)},
    )
    mark_guard_resumed(guard_file, session)
    return {
        'old_last_sequence': old_last,
        'segment': segment_new,
        'recovery': recovery,
    }
