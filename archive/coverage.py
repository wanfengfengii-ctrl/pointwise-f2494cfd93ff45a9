from dataclasses import dataclass

from monitor.segments import old_segment_id
from store import artifact_id


@dataclass(frozen=True)
class CoverageReport:
    missing_finishes: list[str]
    missing_sequences: dict[str, list[int]]
    missing_recovery: bool = False

    @property
    def complete(self):
        return not self.missing_finishes and not self.missing_sequences and not self.missing_recovery


def _resumed_protected_desk(context, received):
    protected = context.opening.protected_desk
    if protected is None:
        return None
    records = received.records.get(protected, {})
    if not records:
        return None
    origin = context.opening
    segment_zero = old_segment_id(
        context.keys[protected], origin.session, protected, artifact_id(origin.passes[protected]),
    )
    if any(envelope['data'].get('segment_id') != segment_zero for envelope in records.values()):
        return protected
    return None


def check_coverage(context, received):
    missing_finishes = []
    missing_sequences = {}
    for desk in context.desks:
        finish = received.finishes.get(desk)
        if finish is None:
            missing_finishes.append(desk)
            continue
        actual = received.records.get(desk, {})
        last = finish['data']['last_sequence']
        missing = [sequence for sequence in range(1, last + 1) if sequence not in actual]
        if missing:
            missing_sequences[desk] = missing
    missing_recovery = _resumed_protected_desk(context, received) is not None and not received.recoveries
    report = CoverageReport(missing_finishes, missing_sequences, missing_recovery)
    if context.opening.protected_desk is None:
        return CoverageReport(missing_finishes, missing_sequences, False)
    return report


def order_received_records(received, desk):
    records = received.records.get(desk, {})
    return [records[sequence] for sequence in sorted(records)]
