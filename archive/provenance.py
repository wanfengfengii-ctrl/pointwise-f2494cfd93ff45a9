from dataclasses import dataclass, fields as dataclass_fields

from issue.admission import OpeningBasis, load_opening
from issue.session import load_session
from monitor.finish import FinishReceipt
from monitor.levels import is_over_limit, validate_decibels
from monitor.receipts import ListeningReceipt
from store import artifact_data, artifact_id, counter, fail, fields, identifier, verify
from wiring.presets import preset_for_desk
from wiring.revisions import FrozenRevision, load_revision


@dataclass(frozen=True)
class ArchiveContext:
    opening: OpeningBasis
    revision: FrozenRevision
    desks: tuple[str, ...]


def load_archive_context(db, session):
    state = load_session(db, session)
    if not state.opened:
        fail(409, 'session_not_open', session=session)
    opening = load_opening(db, session)
    return ArchiveContext(opening, load_revision(db, opening.revision_id), state.desks)


def verified_origin(context, keys, envelope, kind, model):
    source = artifact_data(envelope, kind)
    desk = identifier(source.get('desk'), 'desk')
    if desk not in context.desks:
        fail(409, 'material_origin_mismatch', desk=desk)
    data = verify(envelope, kind, keys[desk])
    fields(data, tuple(field.name for field in dataclass_fields(model)))
    origin = context.opening
    expected = {
        'session': origin.session, 'revision_id': origin.revision_id,
        'order_id': artifact_id(origin.orders[desk]), 'install_id': artifact_id(origin.receipts[desk]),
        'opening_id': artifact_id(origin.passes[desk]),
    }
    if any(data[name] != value for name, value in expected.items()):
        fail(409, 'material_origin_mismatch', desk=desk, kind=kind)
    identifier(data['operation'], 'operation')
    return data


def validate_finish_origin(context, keys, envelope):
    data = verified_origin(context, keys, envelope, 'finish', FinishReceipt)
    counter(data['last_sequence'])
    return FinishReceipt(**data)


def validate_listening_origin(context, keys, envelope):
    data = verified_origin(context, keys, envelope, 'listening', ListeningReceipt)
    counter(data['sequence'], 1)
    channel = identifier(data['channel'], 'channel')
    preset = preset_for_desk(context.revision.presets, data['desk'])
    if channel not in preset.channels or data['path'] != list(context.revision.paths[channel]):
        fail(409, 'material_path_mismatch', desk=data['desk'], channel=channel)
    reading = validate_decibels(data['db'])
    if data['over_limit'] is not is_over_limit(reading, preset.limit_db):
        fail(409, 'material_level_mismatch', desk=data['desk'], channel=channel)
    return ListeningReceipt(**{**data, 'path': tuple(data['path'])})
