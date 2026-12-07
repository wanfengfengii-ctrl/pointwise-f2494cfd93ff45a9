from dataclasses import asdict, dataclass

from store import artifact_id, fail, identifier, sign, verify


@dataclass(frozen=True)
class SegmentBasis:
    session: str
    desk: str
    opening_id: str
    index: int
    recovery_id: str | None


def segment_data(session, desk, opening_id, index, recovery_id):
    session = identifier(session, 'session')
    desk = identifier(desk, 'desk')
    opening_id = identifier(opening_id, 'opening_id')
    if index not in (0, 1):
        fail(409, 'invalid_evidence', kind='segment')
    if recovery_id is not None:
        recovery_id = identifier(recovery_id, 'recovery_id')
    return asdict(SegmentBasis(session, desk, opening_id, index, recovery_id))


def build_segment(key, session, desk, opening_id, index, recovery_id=None):
    data = segment_data(session, desk, opening_id, index, recovery_id)
    return sign('segment', data, key)


def verify_segment(envelope, key, desk, session, opening_id):
    data = verify(envelope, 'segment', key)
    expected = segment_data(session, desk, opening_id, data.get('index'), data.get('recovery_id'))
    if data != expected:
        fail(409, 'invalid_evidence', kind='segment')
    return SegmentBasis(**data)


def segment_identifier(envelope):
    return artifact_id(envelope)


def old_segment_id(key, session, desk, opening_id):
    return artifact_id(build_segment(key, session, desk, opening_id, 0))
