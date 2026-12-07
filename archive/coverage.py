from dataclasses import dataclass


@dataclass(frozen=True)
class CoverageReport:
    missing_finishes: list[str]
    missing_sequences: dict[str, list[int]]

    @property
    def complete(self):
        return not self.missing_finishes and not self.missing_sequences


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
    return CoverageReport(missing_finishes, missing_sequences)


def order_received_records(received, desk):
    records = received.records.get(desk, {})
    return [records[sequence] for sequence in sorted(records)]
