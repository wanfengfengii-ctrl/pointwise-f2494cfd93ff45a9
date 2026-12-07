from copy import deepcopy

from rollback_lab import restore_desk_image, save_desk_image
from store import artifact_id, normalize_key
from monitor.segments import build_segment
from tests.support import RehearsalTest, scenario


class TestResume(RehearsalTest):
    def protected_setup(self, session='show'):
        revision, orders, receipts, basis = self.rig.opened(session, protected_desk='A')
        applied = self.rig.ok('A', '/apply-opening', basis=basis['passes']['A'])
        self.assertEqual(applied['segment']['data']['index'], 0)
        old_segment = applied['segment']
        applied_b = self.rig.ok('B', '/apply-opening', basis=basis['passes']['B'])
        self.assertNotIn('segment', applied_b)
        return revision, orders, receipts, basis, old_segment

    def test_protection_fixed_with_opening(self):
        _, _, _, basis, _ = self.protected_setup()
        self.assertEqual(basis['protected_desk'], 'A')
        stored = self.rig.ok('console', '/opening', session='show')
        self.assertEqual(stored['protected_desk'], 'A')
        self.assertEqual(stored['passes']['A']['data']['protected_desk'], 'A')
        self.assertIsNone(stored['passes']['B']['data']['protected_desk'])
        retry = self.rig.ok(
            'console', '/open', session='show',
            receipts=list(basis['receipts'].values()), protected_desk='A',
        )
        self.assertEqual(retry, basis)
        changed = self.rig.call(
            'console', '/open', session='show',
            receipts=list(basis['receipts'].values()), protected_desk='B',
        )
        self.assert_error(changed, 409, 'opening_conflict')

    def test_protected_desk_must_be_declared(self):
        self.rig.prepare('show')
        response = self.rig.call(
            'console', '/open', session='show', receipts=[], protected_desk='C',
        )
        self.assert_error(response, 409, 'unknown_protected_desk')

    def test_segment_required_and_rejected_on_plain_desk(self):
        _, _, _, _, old_segment = self.protected_setup()
        missing = self.rig.call('A', '/listen', session='show', operation='x', channel='A1', db=70)
        self.assert_error(missing, 400, 'segment_required')
        extra = self.rig.call(
            'B', '/listen', session='show', operation='y', channel='B1', db=70, segment=old_segment,
        )
        self.assert_error(extra, 400, 'segment_not_allowed')
        bad_type = self.rig.call(
            'console', '/open', session='show', receipts=[], protected_desk=5,
        )
        self.assert_error(bad_type, 400, 'invalid_identifier')

    def test_replay_keeps_original_receipt_after_restore(self):
        revision, _, _, basis, old_segment = self.protected_setup('matinee')
        image = self.rig.root / 'a-image.sqlite3'
        save_desk_image(self.rig, 'A', image)
        lost = self.rig.deliver_then_drop(
            'A', '/listen', session='matinee', operation='peak', channel='A1', db=71, segment=old_segment,
        )
        self.assertEqual(lost.status, 200)
        peak = self.rig.ok('A', '/listening-receipt', session='matinee', operation='peak')
        self.assertEqual(peak, lost.data)
        self.assertEqual(peak['data']['sequence'], 1)
        self.assertTrue(peak['data']['over_limit'])
        self.assertEqual(peak['data']['segment_id'], artifact_id(old_segment))

        restore_desk_image(self.rig, 'A', image)
        self.assert_error(
            self.rig.call('A', '/listening-receipt', session='matinee', operation='peak'),
            404, 'listening_receipt_not_found',
        )
        self.rig.ok('A', '/apply-opening', basis=basis['passes']['A'])
        resumed = self.rig.resume_monitoring('A', 'matinee', 'r1')
        self.assertEqual(resumed['old_last_sequence'], 1)
        self.assertEqual(resumed['recovery']['data']['old_segment_id'], artifact_id(old_segment))
        looked = self.rig.ok('A', '/listening-receipt', session='matinee', operation='peak')
        self.assertEqual(looked, peak)
        replay = self.rig.protected_listen('A', old_segment, 'peak', 71, session='matinee')
        self.assertEqual(replay, peak)
        changed = self.rig.call(
            'A', '/listen', session='matinee', operation='peak', channel='A1', db=72, segment=old_segment,
        )
        self.assert_error(changed, 409, 'operation_conflict')

    def test_late_first_old_segment_request(self):
        _, _, _, basis, old_segment = self.protected_setup('matinee')
        image = self.rig.root / 'a-image.sqlite3'
        save_desk_image(self.rig, 'A', image)
        self.rig.protected_listen('A', old_segment, 'peak', 71, session='matinee')
        held = self.rig.hold(
            'A', '/listen',
            {'session': 'matinee', 'operation': 'late', 'channel': 'A1', 'db': 70, 'segment': old_segment},
        )
        restore_desk_image(self.rig, 'A', image)
        self.rig.ok('A', '/apply-opening', basis=basis['passes']['A'])
        before_resume = held()
        self.assertEqual(before_resume.status, 202, before_resume.data)
        self.rig.resume_monitoring('A', 'matinee', 'r1')
        after_boundary = held()
        self.assert_error(after_boundary, 409, 'segment_closed')
        self.assert_error(
            self.rig.call('A', '/listening-receipt', session='matinee', operation='late'),
            404, 'listening_receipt_not_found',
        )

    def test_new_segment_before_resume_is_pending(self):
        _, _, _, basis, _ = self.protected_setup('matinee')
        premature = build_segment(
            normalize_key(self.rig.keys['A']), 'matinee', 'A',
            artifact_id(basis['passes']['A']), 1, 'future',
        )
        response = self.rig.call(
            'A', '/listen', session='matinee', operation='early', channel='A1', db=66, segment=premature,
        )
        self.assertEqual(response.status, 202)
        self.assertEqual(response.data['error'], 'protection_pending')
        self.assert_error(
            self.rig.call('A', '/listening-receipt', session='matinee', operation='early'),
            404, 'listening_receipt_not_found',
        )

    def test_resume_conflicts_and_idempotency(self):
        _, _, _, basis, old_segment = self.protected_setup('matinee')
        image = self.rig.root / 'a-image.sqlite3'
        save_desk_image(self.rig, 'A', image)
        self.rig.protected_listen('A', old_segment, 'peak', 71, session='matinee')
        restore_desk_image(self.rig, 'A', image)
        self.rig.ok('A', '/apply-opening', basis=basis['passes']['A'])
        first = self.rig.resume_monitoring('A', 'matinee', 'r1')
        second = self.rig.resume_monitoring('A', 'matinee', 'r1')
        self.assertEqual(first, second)
        conflict = self.rig.call('A', '/resume-monitoring', session='matinee', recovery_id='r2')
        self.assert_error(conflict, 409, 'recovery_conflict')
        new_segment = first['segment']
        receipt = self.rig.protected_listen('A', new_segment, 'resume', 66, session='matinee')
        self.assertEqual(receipt['data']['sequence'], 2)
        self.assertEqual(receipt['data']['segment_id'], first['recovery']['data']['new_segment_id'])
        # new segment replay same params returns the same receipt
        again = self.rig.protected_listen('A', new_segment, 'resume', 66, session='matinee')
        self.assertEqual(again, receipt)
        wrong_segment = deepcopy(new_segment)
        wrong_segment['data']['recovery_id'] = 'r2'
        bad = self.rig.call(
            'A', '/listen', session='matinee', operation='other', channel='A1', db=66, segment=wrong_segment,
        )
        self.assert_error(bad, 409, 'invalid_evidence')

    def test_resume_before_finish_only(self):
        _, _, _, _, old_segment = self.protected_setup('matinee')
        self.rig.protected_listen('A', old_segment, 'peak', 71, session='matinee')
        self.rig.finish('A', 'matinee')
        response = self.rig.call('A', '/resume-monitoring', session='matinee', recovery_id='r1')
        self.assert_error(response, 409, 'desk_finished')

    def test_resume_requires_protection(self):
        self.rig.opened('plain')
        response = self.rig.call('A', '/resume-monitoring', session='plain', recovery_id='r1')
        self.assert_error(response, 409, 'desk_not_protected')

    def test_empty_old_segment(self):
        _, _, _, basis, _ = self.protected_setup('matinee')
        image = self.rig.root / 'a-image.sqlite3'
        save_desk_image(self.rig, 'A', image)
        restore_desk_image(self.rig, 'A', image)
        self.rig.ok('A', '/apply-opening', basis=basis['passes']['A'])
        resumed = self.rig.resume_monitoring('A', 'matinee', 'r1')
        self.assertEqual(resumed['old_last_sequence'], 0)
        receipt = self.rig.protected_listen('A', resumed['segment'], 'first', 66, session='matinee')
        self.assertEqual(receipt['data']['sequence'], 1)
        self.assertEqual(receipt['data']['segment_id'], resumed['recovery']['data']['new_segment_id'])

    def test_console_recovery_and_segmented_volume(self):
        _, _, _, basis, old_segment = self.protected_setup('matinee')
        image = self.rig.root / 'a-image.sqlite3'
        save_desk_image(self.rig, 'A', image)
        peak = self.rig.protected_listen('A', old_segment, 'peak', 71, session='matinee')
        restore_desk_image(self.rig, 'A', image)
        self.rig.ok('A', '/apply-opening', basis=basis['passes']['A'])
        resumed = self.rig.resume_monitoring('A', 'matinee', 'r1')
        resume_receipt = self.rig.protected_listen(
            'A', resumed['segment'], 'resume', 66, session='matinee',
        )
        a = self.rig.finish('A', 'matinee')
        b = self.rig.finish('B', 'matinee')

        # new segment record before the boundary cannot be verified: 202, not stored
        pending = self.rig.call(
            'console', '/intake', session='matinee',
            finishes=[a['finish'], b['finish']], records=[resume_receipt],
        )
        self.assertEqual(pending.status, 202)
        coverage = self.rig.ok(
            'console', '/intake', session='matinee', finishes=[a['finish'], b['finish']],
        )
        self.assertEqual(coverage['missing_sequences'], {'A': [1, 2]})

        # boundary plus new segment; peak still missing
        half = self.rig.ok(
            'console', '/seal', session='matinee',
            recovery=resumed['recovery'], records=[resume_receipt],
        )
        self.assertEqual(half['status'], 'incomplete')
        self.assertEqual(half['missing_sequences'], {'A': [1]})
        self.assertFalse(half['missing_recovery'])

        sealed = self.rig.ok('console', '/seal', session='matinee', records=[peak])
        self.assertEqual(sealed['status'], 'sealed')
        volume = self.rig.ok('console', '/volume', volume_id=sealed['volume_id'])
        a_entry = next(entry for entry in volume['desks'] if entry['desk'] == 'A')
        self.assertEqual(a_entry['recovery'], resumed['recovery'])
        segments = a_entry['segments']
        self.assertEqual(
            [r['data']['operation'] for r in segments[0]['records']], ['peak'],
        )
        self.assertEqual(
            [r['data']['operation'] for r in segments[1]['records']], ['resume'],
        )
        self.assertEqual(segments[0]['records'][0], peak)
        self.assertEqual(segments[1]['records'][0], resume_receipt)
        raw_first = self.rig.call('console', '/volume', volume_id=sealed['volume_id']).raw
        self.rig.restart('console')
        raw_second = self.rig.call('console', '/volume', volume_id=sealed['volume_id']).raw
        self.assertEqual(raw_first, raw_second)

    def test_protected_session_without_resume_seals_normally(self):
        _, _, _, _, old_segment = self.protected_setup('matinee')
        only = self.rig.protected_listen('A', old_segment, 'only', 66, session='matinee')
        a = self.rig.finish('A', 'matinee')
        b = self.rig.finish('B', 'matinee')
        coverage = self.rig.ok(
            'console', '/intake', session='matinee', finishes=[a['finish'], b['finish']],
        )
        self.assertFalse(coverage['missing_recovery'])
        sealed = self.rig.ok(
            'console', '/seal', session='matinee',
            finishes=[a['finish'], b['finish']], records=[only],
        )
        self.assertEqual(sealed['status'], 'sealed')
        volume = self.rig.ok('console', '/volume', volume_id=sealed['volume_id'])
        a_entry = next(entry for entry in volume['desks'] if entry['desk'] == 'A')
        self.assertNotIn('recovery', a_entry)
        self.assertNotIn('segments', a_entry)
        self.assertEqual(a_entry['records'], [only])

    def test_wrong_recovery_rejected(self):
        _, _, _, basis, old_segment = self.protected_setup('matinee')
        image = self.rig.root / 'a-image.sqlite3'
        save_desk_image(self.rig, 'A', image)
        self.rig.protected_listen('A', old_segment, 'peak', 71, session='matinee')
        restore_desk_image(self.rig, 'A', image)
        self.rig.ok('A', '/apply-opening', basis=basis['passes']['A'])
        resumed = self.rig.resume_monitoring('A', 'matinee', 'r1')
        a = self.rig.finish('A', 'matinee')
        b = self.rig.finish('B', 'matinee')
        forged = deepcopy(resumed['recovery'])
        forged['data']['old_last_sequence'] = 0
        response = self.rig.call(
            'console', '/seal', session='matinee',
            finishes=[a['finish'], b['finish']], recovery=forged,
        )
        self.assert_error(response, 409, 'invalid_evidence')

    def test_cross_session_recovery_rejected(self):
        _, _, _, basis, old_segment = self.protected_setup('matinee')
        self.rig.opened('other')
        image = self.rig.root / 'a-image.sqlite3'
        save_desk_image(self.rig, 'A', image)
        self.rig.protected_listen('A', old_segment, 'peak', 71, session='matinee')
        restore_desk_image(self.rig, 'A', image)
        self.rig.ok('A', '/apply-opening', basis=basis['passes']['A'])
        resumed = self.rig.resume_monitoring('A', 'matinee', 'r1')
        response = self.rig.call(
            'console', '/seal', session='other', recovery=resumed['recovery'],
        )
        self.assert_error(response, 409, 'material_origin_mismatch')

    def test_guard_survives_only_main_db_restore(self):
        _, _, _, basis, old_segment = self.protected_setup('matinee')
        image = self.rig.root / 'a-image.sqlite3'
        save_desk_image(self.rig, 'A', image)
        self.rig.protected_listen('A', old_segment, 'peak', 71, session='matinee')
        guard = self.rig.root / ('A.sqlite3.guard.sqlite3')
        self.assertTrue(guard.exists())
        restore_desk_image(self.rig, 'A', image)
        self.assertTrue(guard.exists())
        self.rig.ok('A', '/apply-opening', basis=basis['passes']['A'])
        resumed = self.rig.resume_monitoring('A', 'matinee', 'r1')
        self.assertEqual(resumed['old_last_sequence'], 1)
        scenario(
            'v9.guard_ledger', {'restore': 'main sqlite only'}, 1, resumed['old_last_sequence'],
            'guard retained', 'guard retained',
            ['monitor/guard.py', 'monitor/resume.py'],
            'Only the main database file is restored; the guard ledger keeps the established receipt.',
        )

    def test_missing_guard_returns_pending_without_writes(self):
        _, _, _, basis, old_segment = self.protected_setup('matinee')
        image = self.rig.root / 'a-image.sqlite3'
        save_desk_image(self.rig, 'A', image)
        self.rig.protected_listen('A', old_segment, 'peak', 71, session='matinee')
        restore_desk_image(self.rig, 'A', image)
        guard = self.rig.root / 'A.sqlite3.guard.sqlite3'
        guard.unlink()
        # without the guard ledger the protected basis cannot be verified: 202, no writes
        response = self.rig.call('A', '/resume-monitoring', session='matinee', recovery_id='r1')
        self.assertEqual(response.status, 202)
        self.assertEqual(response.data['error'], 'protection_pending')
        listen = self.rig.call(
            'A', '/listen', session='matinee', operation='x', channel='A1', db=70, segment=old_segment,
        )
        self.assertEqual(listen.status, 202)
        self.assert_error(
            self.rig.call('A', '/listening-receipt', session='matinee', operation='x'),
            404, 'listening_receipt_not_found',
        )

    def test_resume_idempotent_across_restart(self):
        _, _, _, basis, old_segment = self.protected_setup('matinee')
        image = self.rig.root / 'a-image.sqlite3'
        save_desk_image(self.rig, 'A', image)
        self.rig.protected_listen('A', old_segment, 'peak', 71, session='matinee')
        restore_desk_image(self.rig, 'A', image)
        self.rig.ok('A', '/apply-opening', basis=basis['passes']['A'])
        first = self.rig.resume_monitoring('A', 'matinee', 'r1')
        self.rig.restart('A')
        second = self.rig.resume_monitoring('A', 'matinee', 'r1')
        self.assertEqual(first, second)
        self.assertEqual(
            self.rig.ok('A', '/listening-receipt', session='matinee', operation='peak')['data']['sequence'], 1,
        )

    def test_invalid_console_fields(self):
        self.protected_setup('matinee')
        bad_recovery = self.rig.call(
            'console', '/seal', session='matinee', recovery='not-an-envelope',
        )
        self.assert_error(bad_recovery, 409, 'invalid_evidence')
        unknown_field = self.rig.call(
            'console', '/intake', session='matinee', unexpected=1,
        )
        self.assert_error(unknown_field, 400, 'invalid_fields')
        bad_resume = self.rig.call(
            'A', '/resume-monitoring', session='matinee', recovery_id=7,
        )
        self.assert_error(bad_resume, 400, 'invalid_identifier')

    def test_coverage_flags_missing_recovery(self):
        from types import SimpleNamespace

        from archive.coverage import check_coverage
        from archive.intake import ReceivedMaterials
        from store import artifact_id, sign

        _, _, _, basis, old_segment = self.protected_setup('matinee')
        receipt = self.rig.protected_listen('A', old_segment, 'peak', 71, session='matinee')
        a = self.rig.finish('A', 'matinee')
        b = self.rig.finish('B', 'matinee')
        opening_id = artifact_id(basis['passes']['A'])
        # craft a new-segment envelope directly with the A key, bypassing desk resume
        key = normalize_key(self.rig.keys['A'])
        new_envelope = sign('segment', {
            'session': 'matinee', 'desk': 'A', 'opening_id': opening_id,
            'index': 1, 'recovery_id': 'r1',
        }, key)
        new_receipt = deepcopy(receipt)
        new_receipt['data']['operation'] = 'resume'
        new_receipt['data']['sequence'] = 2
        new_receipt['data']['db'] = 66
        new_receipt['data']['over_limit'] = False
        new_receipt['data']['segment_id'] = artifact_id(new_envelope)
        new_receipt = sign('listening', new_receipt['data'], key)

        opening = SimpleNamespace(
            session='matinee', protected_desk='A', passes=basis['passes'],
        )
        context = SimpleNamespace(
            opening=opening, desks=('A', 'B'),
            keys={d: normalize_key(k) for d, k in self.rig.keys.items()},
        )
        received = ReceivedMaterials(
            {'A': a['finish'], 'B': b['finish']},
            {'A': {1: receipt, 2: new_receipt}}, {},
        )
        report = check_coverage(context, received)
        self.assertTrue(report.missing_recovery)
        self.assertFalse(report.complete)

    def test_finish_covers_both_segments(self):
        _, _, _, basis, old_segment = self.protected_setup('matinee')
        image = self.rig.root / 'a-image.sqlite3'
        save_desk_image(self.rig, 'A', image)
        peak = self.rig.protected_listen('A', old_segment, 'peak', 71, session='matinee')
        restore_desk_image(self.rig, 'A', image)
        self.rig.ok('A', '/apply-opening', basis=basis['passes']['A'])
        resumed = self.rig.resume_monitoring('A', 'matinee', 'r1')
        follow = self.rig.protected_listen(
            'A', resumed['segment'], 'resume', 66, session='matinee',
        )
        finish = self.rig.finish('A', 'matinee')
        self.assertEqual(finish['finish']['data']['last_sequence'], 2)
        self.assertEqual([r['data']['operation'] for r in finish['records']], ['peak', 'resume'])
        self.assertEqual(finish['records'], [peak, follow])
        receipt = self.rig.ok('A', '/finish-receipt', session='matinee')
        self.assertEqual(receipt, finish)
