from desk.patch import describe_patch, load_patch
from issue.admission import opening_data
from store import artifact_id, fail, identifier, same, verify


def apply_opening(db, desk, key, envelope):
    data = verify(envelope, 'opening', key)
    session = identifier(data.get('session'), 'session')
    patch = load_patch(db, session)
    if patch is None or patch.order.desk != desk or not same(data, opening_data(patch.order, patch.order_id, patch.install_id)):
        fail(409, 'opening_patch_mismatch', session=session)
    opening_id = artifact_id(envelope)
    if patch.opening_id is not None and patch.opening_id != opening_id:
        fail(409, 'opening_conflict', session=session)
    db.execute('UPDATE patches SET opening_id = ? WHERE session = ? AND opening_id IS NULL', (opening_id, session))
    return describe_patch(require_locked_patch(db, desk, session))


def require_locked_patch(db, desk, session):
    patch = load_patch(db, session)
    if patch is None or patch.opening_id is None or patch.order.desk != desk:
        fail(409, 'desk_not_open', session=session, desk=desk)
    return patch
