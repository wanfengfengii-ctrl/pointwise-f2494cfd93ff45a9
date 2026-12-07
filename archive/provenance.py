from dataclasses import dataclass, fields as dataclass_fields

from issue.admission import OpeningBasis, load_opening
from issue.session import load_session
from monitor.finish import FinishReceipt
from monitor.levels import is_over_limit, validate_decibels
from monitor.receipts import LISTENING_FIELDS, ListeningReceipt, V1_LISTENING_FIELDS
from monitor.segments import old_segment_id
from store import BusinessError, artifact_data, artifact_id, counter, fail, fields, identifier, verify
from wiring.presets import preset_for_desk
from wiring.revisions import FrozenRevision, load_revision


@dataclass(frozen=True)
class ArchiveContext:
    opening: OpeningBasis
    revision: FrozenRevision
    desks: tuple[str, ...]
    keys: dict


def load_archive_context(db, session, keys):
    state = load_session(db, session)
    if not state.opened:
        fail(409, 'session_not_open', session=session)
    opening = load_opening(db, session)
    return ArchiveContext(opening, load_revision(db, opening.revision_id), state.desks, keys)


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


def validate_listening_origin(context, keys, envelope, recovery_by_desk):
    protected_desk = context.opening.protected_desk
    source = artifact_data(envelope, 'listening')
    desk = identifier(source.get('desk'), 'desk')
    if desk not in context.desks:
        fail(409, 'material_origin_mismatch', desk=desk)
    data = verify(envelope, 'listening', keys[desk])
    allowed = LISTENING_FIELDS if desk == protected_desk else V1_LISTENING_FIELDS
    fields(data, allowed)
    origin = context.opening
    expected = {
        'session': origin.session, 'revision_id': origin.revision_id,
        'order_id': artifact_id(origin.orders[desk]), 'install_id': artifact_id(origin.receipts[desk]),
        'opening_id': artifact_id(origin.passes[desk]),
    }
    if any(data[name] != value for name, value in expected.items()):
        fail(409, 'material_origin_mismatch', desk=desk, kind='listening')
    identifier(data['operation'], 'operation')
    counter(data['sequence'], 1)
    channel = identifier(data['channel'], 'channel')
    preset = preset_for_desk(context.revision.presets, desk)
    if channel not in preset.channels or data['path'] != list(context.revision.paths[channel]):
        fail(409, 'material_path_mismatch', desk=desk, channel=channel)
    reading = validate_decibels(data['db'])
    if data['over_limit'] is not is_over_limit(reading, preset.limit_db):
        fail(409, 'material_level_mismatch', desk=desk, channel=channel)
    if desk == protected_desk:
        segment_id = data.get('segment_id')
        identifier(segment_id, 'segment_id')
        recovery = recovery_by_desk.get(desk)
        if recovery is None:
            expected_segment = old_segment_id(keys[desk], origin.session, desk, expected['opening_id'])
            if segment_id != expected_segment:
                raise BusinessError(202, 'protection_pending', session=origin.session, desk=desk)
        else:
            boundary = recovery['data']
            valid_segments = {boundary['old_segment_id'], boundary['new_segment_id']}
            if segment_id not in valid_segments:
                fail(409, 'segment_evidence_mismatch', desk=desk)
            if data['sequence'] <= boundary['old_last_sequence'] and segment_id != boundary['old_segment_id']:
                fail(409, 'segment_evidence_mismatch', desk=desk, sequence=data['sequence'])
            if data['sequence'] > boundary['old_last_sequence'] and segment_id != boundary['new_segment_id']:
                fail(409, 'segment_evidence_mismatch', desk=desk, sequence=data['sequence'])
    elif 'segment_id' in data:
        fail(409, 'segment_not_allowed', desk=desk)
    return ListeningReceipt(**{**data, 'path': tuple(data['path'])})
