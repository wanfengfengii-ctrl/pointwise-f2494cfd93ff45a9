from desk.listen import resolve_installed_path
from monitor.finish import load_finish
from monitor.levels import is_over_limit, validate_decibels
from monitor.receipts import ListeningReceipt, append_listening_receipt, get_listening_receipt, last_sequence
from store import fail, identifier


def record_listening(db, desk, key, session, operation, channel, db_value):
    operation = identifier(operation, 'operation')
    channel = identifier(channel, 'channel')
    db_value = validate_decibels(db_value)
    if load_finish(db, session) is not None:
        fail(409, 'desk_finished', session=session)
    prior = get_listening_receipt(db, session, operation)
    if prior is not None:
        data = prior['data']
        if (data['channel'], data['db']) != (channel, db_value):
            fail(409, 'operation_conflict', operation=operation)
        return prior
    heard = resolve_installed_path(db, desk, session, channel)
    receipt = ListeningReceipt(
        session, desk, operation, last_sequence(db, session) + 1, channel, db_value,
        heard.path, is_over_limit(db_value, heard.limit_db), heard.revision_id,
        heard.order_id, heard.install_id, heard.opening_id,
    )
    return append_listening_receipt(db, receipt, key)
