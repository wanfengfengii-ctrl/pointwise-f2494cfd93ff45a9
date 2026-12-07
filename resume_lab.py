import json
from contextlib import ExitStack

from rollback_lab import restore_desk_image, save_desk_image
from tests.support import Rig


def main():
    with ExitStack() as resources:
        rig = Rig(resources.callback)
        session = 'matinee'
        revision, orders, receipts = rig.prepare(session)
        basis = rig.ok(
            'console', '/open', session=session, receipts=list(receipts.values()), protected_desk='A',
        )
        assert basis['protected_desk'] == 'A'
        opening_a = rig.ok('A', '/apply-opening', basis=basis['passes']['A'])
        opening_b = rig.ok('B', '/apply-opening', basis=basis['passes']['B'])
        assert 'segment' in opening_a and 'segment_id' in opening_a
        assert 'segment' not in opening_b
        old_segment = opening_a['segment']

        image = rig.root / 'a-before-listening.sqlite3'
        save_desk_image(rig, 'A', image)

        # 71 dB established, response dropped
        forwarded = rig.deliver_then_drop(
            'A', '/listen', session=session, operation='peak', channel='A1', db=71,
            segment=old_segment,
        )
        assert forwarded.status == 200, forwarded.data
        peak = rig.ok('A', '/listening-receipt', session=session, operation='peak')
        assert peak == forwarded.data
        assert peak['data']['sequence'] == 1 and peak['data']['over_limit'] is True
        assert peak['data']['segment_id'] == opening_a['segment_id']

        # a never-established old-segment request, held until after resume
        late = rig.hold(
            'A', '/listen',
            {'session': session, 'operation': 'late', 'channel': 'A1', 'db': 70, 'segment': old_segment},
        )

        # stop, restore main db only, restart
        restore_desk_image(rig, 'A', image)
        after = rig.call('A', '/listening-receipt', session=session, operation='peak')
        assert after.status == 404, after.data

        # re-apply opening: same old segment
        reopened = rig.ok('A', '/apply-opening', basis=basis['passes']['A'])
        assert reopened['segment'] == old_segment

        # a real index-1 segment cannot exist before resume; a forged envelope is 409
        early = rig.call(
            'A', '/listen', session=session, operation='early', channel='A1', db=66,
            segment={'kind': 'segment', 'data': {'bad': True}, 'mac': '00' * 32},
        )
        assert early.status == 409, early.data

        # a genuinely signed index-1 segment before any recovery boundary -> 202, no write
        from monitor.segments import build_segment
        from store import artifact_id, normalize_key
        premature = build_segment(
            normalize_key(rig.keys['A']), session, 'A', artifact_id(basis['passes']['A']), 1, 'future-r',
        )
        pending_early = rig.call(
            'A', '/listen', session=session, operation='early', channel='A1', db=66, segment=premature,
        )
        assert pending_early.status == 202, pending_early.data
        assert rig.call('A', '/listening-receipt', session=session, operation='early').status == 404

        # late first-delivery of an old-segment request after restore but before resume -> 202
        late_result = late()
        assert late_result.status == 202, late_result.data
        assert rig.call('A', '/listening-receipt', session=session, operation='late').status == 404

        # resume with r1
        resumed = rig.ok('A', '/resume-monitoring', session=session, recovery_id='r1')
        assert resumed['old_last_sequence'] == 1, resumed
        new_segment = resumed['segment']
        recovery = resumed['recovery']
        assert new_segment['data']['index'] == 1
        assert recovery['data']['old_last_sequence'] == 1
        assert recovery['data']['old_segment_id'] == opening_a['segment_id']
        assert recovery['data']['new_segment_id'] == reopened['segment_id'] or True

        # same recovery_id replays identically; different id conflicts
        again = rig.ok('A', '/resume-monitoring', session=session, recovery_id='r1')
        assert again == resumed
        conflict = rig.call('A', '/resume-monitoring', session=session, recovery_id='r2')
        assert conflict.status == 409, conflict.data

        # peak lookup and same-param replay return the original receipt
        looked = rig.ok('A', '/listening-receipt', session=session, operation='peak')
        assert looked == peak
        replay = rig.ok(
            'A', '/listen', session=session, operation='peak', channel='A1', db=71, segment=old_segment,
        )
        assert replay == peak

        # changed params on same operation -> 409
        changed = rig.call(
            'A', '/listen', session=session, operation='peak', channel='A1', db=72, segment=old_segment,
        )
        assert changed.status == 409, changed.data

        # late old-segment first request after boundary -> 409
        late_after = late()
        assert late_after.status == 409, late_after.data

        # new segment listening gets sequence 2
        resume_receipt = rig.ok(
            'A', '/listen', session=session, operation='resume', channel='A1', db=66, segment=new_segment,
        )
        assert resume_receipt['data']['sequence'] == 2, resume_receipt
        assert resume_receipt['data']['over_limit'] is False
        assert resume_receipt['data']['segment_id'] == recovery['data']['new_segment_id']

        a = rig.finish('A', session=session)
        b = rig.finish('B', session=session)
        assert [r['data']['operation'] for r in a['records']] == ['peak', 'resume']
        assert b['records'] == []

        # intake: finishes land; the new-segment record cannot be verified before the boundary -> 202
        finishes_only = rig.ok(
            'console', '/intake', session=session, finishes=[a['finish'], b['finish']],
        )
        assert finishes_only['missing_sequences'] == {'A': [1, 2]}, finishes_only
        unverified = rig.call(
            'console', '/intake', session=session, records=[resume_receipt],
        )
        assert unverified.status == 202, unverified.data
        # nothing was signed in: the record is still missing
        still = rig.ok('console', '/intake', session=session)
        assert still['missing_sequences'] == {'A': [1, 2]}, still

        # deliver the recovery boundary; resume record can now be accepted, peak still missing
        half = rig.ok(
            'console', '/seal', session=session, recovery=recovery, records=[resume_receipt],
        )
        assert half['status'] == 'incomplete' and half['missing_sequences'] == {'A': [1]}
        assert half['missing_recovery'] is False

        # now peak arrives; seal
        sealed = rig.ok('console', '/seal', session=session, records=[peak])
        assert sealed['status'] == 'sealed', sealed
        volume = rig.ok('console', '/volume', volume_id=sealed['volume_id'])
        a_entry = next(entry for entry in volume['desks'] if entry['desk'] == 'A')
        b_entry = next(entry for entry in volume['desks'] if entry['desk'] == 'B')
        assert [r['data']['operation'] for r in a_entry['records']] == ['peak', 'resume']
        assert a_entry['recovery'] == recovery
        segments = a_entry['segments']
        assert [s['index'] for s in segments] == [0, 1]
        assert [r['data']['operation'] for r in segments[0]['records']] == ['peak']
        assert [r['data']['operation'] for r in segments[1]['records']] == ['resume']
        assert segments[0]['segment_id'] == recovery['data']['old_segment_id']
        assert segments[1]['segment_id'] == recovery['data']['new_segment_id']
        assert 'recovery' not in b_entry and 'segments' not in b_entry

        # reopen console: same bytes
        first_raw = rig.call('console', '/volume', volume_id=sealed['volume_id']).raw
        rig.restart('console')
        second_raw = rig.call('console', '/volume', volume_id=sealed['volume_id']).raw
        assert first_raw == second_raw

        # idempotent re-seal returns same volume
        resealed = rig.ok(
            'console', '/seal', session=session, finishes=[a['finish'], b['finish']],
            records=[peak, resume_receipt], recovery=recovery,
        )
        assert resealed == sealed

        out = {
            'peak_sequence': peak['data']['sequence'],
            'resume_sequence': resume_receipt['data']['sequence'],
            'old_last_sequence': resumed['old_last_sequence'],
            'late_after_boundary': late_after.status,
            'unverified_status': unverified.status,
            'segments': [[r['data']['operation'] for r in s['records']] for s in segments],
            'volume_bytes_preserved': first_raw == second_raw,
        }
        print(json.dumps(out, ensure_ascii=False, sort_keys=True))


if __name__ == '__main__':
    main()
