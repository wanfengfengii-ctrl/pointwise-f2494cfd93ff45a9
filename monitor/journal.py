from desk.listen import resolve_installed_path
from desk.patch import load_patch
from monitor.finish import load_finish
from monitor.guard import guard_anchor_state, guard_last_sequence, write_guard_listening
from monitor.levels import is_over_limit, validate_decibels
from monitor.receipts import (
    ListeningReceipt, append_listening_receipt, get_listening_receipt, last_sequence, listening_envelope,
)
from monitor.recovery import load_recovery
from monitor.segments import verify_segment
from store import BusinessError, artifact_id, fail, identifier


def pending_protection(session):
    raise BusinessError(202, 'protection_pending', session=session)


def _prior_matches(prior, channel, db_value, segment_id):
    data = prior['data']
    if (data['channel'], data['db']) != (channel, db_value):
        return False
    return data.get('segment_id') == segment_id


def record_listening(db, desk, key, session, operation, channel, db_value, segment_envelope, guard_file):
    operation = identifier(operation, 'operation')
    channel = identifier(channel, 'channel')
    db_value = validate_decibels(db_value)
    patch = load_patch(db, session)
    if patch is None or patch.order.desk != desk or patch.opening_id is None:
        fail(409, 'desk_not_open', session=session, desk=desk)
    protected = patch.protected
    recovery = load_recovery(db, session)
    if protected:
        if segment_envelope is None:
            fail(400, 'segment_required', session=session)
        segment = verify_segment(segment_envelope, key, desk, session, patch.opening_id)
        segment_id = artifact_id(segment_envelope)
        if segment.index == 1:
            if recovery is None:
                pending_protection(session)
            if segment.recovery_id is None or segment.recovery_id != recovery['data']['recovery_id']:
                fail(409, 'invalid_evidence', kind='segment')
        elif segment.index != 0:
            fail(409, 'invalid_evidence', kind='segment')
        anchor_state = guard_anchor_state(guard_file, session)
        if anchor_state is None:
            pending_protection(session)
        anchor, guard_resumed = anchor_state
        if anchor != patch.opening_id:
            fail(409, 'invalid_evidence', kind='segment')
    else:
        if segment_envelope is not None:
            fail(400, 'segment_not_allowed', session=session)
        segment_id = None
    if load_finish(db, session) is not None:
        fail(409, 'desk_finished', session=session)
    prior = get_listening_receipt(db, session, operation)
    if prior is not None:
        if not _prior_matches(prior, channel, db_value, segment_id):
            fail(409, 'operation_conflict', operation=operation)
        return prior
    if protected:
        main_last = last_sequence(db, session)
        guard_last = guard_last_sequence(guard_file, session)
        if guard_last is not None and guard_last > main_last:
            pending_protection(session)
        if recovery is not None and segment.index == 0:
            fail(409, 'segment_closed', session=session)
        if recovery is None and guard_resumed:
            pending_protection(session)
    heard = resolve_installed_path(db, desk, session, channel)
    next_sequence = last_sequence(db, session) + 1
    receipt = ListeningReceipt(
        session, desk, operation, next_sequence, channel, db_value,
        heard.path, is_over_limit(db_value, heard.limit_db), heard.revision_id,
        heard.order_id, heard.install_id, heard.opening_id, segment_id,
    )
    if protected:
        envelope = listening_envelope(receipt, key)
        write_guard_listening(guard_file, session, operation, receipt.sequence, envelope)
        return append_listening_receipt(db, receipt, key)
    return append_listening_receipt(db, receipt, key)