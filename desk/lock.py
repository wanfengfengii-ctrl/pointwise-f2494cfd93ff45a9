from desk.patch import describe_patch, load_patch, mark_protected
from issue.admission import opening_data
from monitor.guard import anchor_guard, initialize_guard
from monitor.segments import build_segment, segment_identifier
from store import artifact_id, fail, identifier, same, verify


def apply_opening(db, desk, key, envelope, guard_file):
    data = verify(envelope, 'opening', key)
    session = identifier(data.get('session'), 'session')
    protected = data.get('protected_desk') == desk
    patch = load_patch(db, session)
    expected_protected = desk if protected else None
    if patch is None or patch.order.desk != desk or not same(
        data, opening_data(patch.order, patch.order_id, patch.install_id, expected_protected),
    ):
        fail(409, 'opening_patch_mismatch', session=session)
    opening_id = artifact_id(envelope)
    if patch.opening_id is not None and patch.opening_id != opening_id:
        fail(409, 'opening_conflict', session=session)
    db.execute('UPDATE patches SET opening_id = ? WHERE session = ? AND opening_id IS NULL', (opening_id, session))
    if protected and not patch.protected:
        mark_protected(db, session)
    locked = describe_patch(require_locked_patch(db, desk, session))
    if protected:
        initialize_guard(guard_file, desk)
        anchor_guard(guard_file, session, opening_id)
        segment = build_segment(key, session, desk, opening_id, 0)
        locked['segment'] = segment
        locked['segment_id'] = segment_identifier(segment)
    return locked


def require_locked_patch(db, desk, session):
    patch = load_patch(db, session)
    if patch is None or patch.opening_id is None or patch.order.desk != desk:
        fail(409, 'desk_not_open', session=session, desk=desk)
    return patch
