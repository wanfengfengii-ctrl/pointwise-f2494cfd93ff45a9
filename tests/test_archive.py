from copy import deepcopy

from tests.support import RehearsalTest, reverse_draft, scenario


class TestArchive(RehearsalTest):
    def test_missing_then_reordered(self):
        _, _, receipts, _ = self.rig.opened()
        first = self.rig.listen('A', 'first', 70)
        second = self.rig.listen('A', 'second', 71)
        a, b = self.rig.finish('A'), self.rig.finish('B')
        missed = self.rig.ok('console', '/seal', session='show', finishes=[a['finish'], b['finish']], records=[second])
        expected = {'status': 'incomplete', 'missing_finishes': [], 'missing_sequences': {'A': [1]}}
        self.assertEqual(missed, expected)
        self.assertNotIn('volume_id', missed)
        self.rig.restart('console')
        ready = self.rig.ok('console', '/seal', session='show', records=[first])
        self.assertEqual(ready['status'], 'sealed')
        volume = self.rig.ok('console', '/volume', volume_id=ready['volume_id'])
        self.assertEqual(volume['desks'][0]['records'], [first, second])
        self.assertEqual(volume['desks'][1]['install'], receipts['B'])
        sequences = [receipt['data']['sequence'] for receipt in volume['desks'][0]['records']]
        scenario('v7', {'last_sequence': 2, 'first_delivery': [2], 'second_delivery': [1]},
                 expected, missed, [1, 2], sequences,
                 ['archive/intake.py', 'archive/coverage.py', 'archive/seal.py'],
                 'The range is exactly {1, 2}. Holding only 2 leaves 1 missing and arrival order never sets volume order.')

    def test_finish_boundary(self):
        _, _, _, _ = self.rig.opened()
        arrived = self.rig.listen('A', 'arrived', 69)
        late = self.rig.hold('A', '/listen', {'session': 'show', 'operation': 'late', 'channel': 'A1', 'db': 71})
        a = self.rig.finish('A')
        self.assertEqual(a['finish']['data']['last_sequence'], 1)
        self.assertEqual(a['records'], [arrived])
        self.assert_error(late(), 409, 'desk_finished')
        self.assert_error(self.rig.call('A', '/listen', session='show', operation='arrived', channel='A1', db=69), 409, 'desk_finished')
        self.assertEqual(self.rig.ok('A', '/listening-receipt', session='show', operation='arrived'), arrived)
        self.assert_error(self.rig.call('A', '/listening-receipt', session='show', operation='late'), 404, 'listening_receipt_not_found')
        self.rig.restart('A')
        self.assertEqual(self.rig.finish('A'), a)
        self.assertEqual(self.rig.ok('A', '/finish-receipt', session='show'), a)
        self.assert_error(self.rig.call('A', '/finish', session='show', operation='changed'), 409, 'finish_conflict')
        self.assert_error(self.rig.call('A', '/finish', session='other', operation='wrap'), 409, 'desk_not_open')

    def test_foreign_material(self):
        revision, _, _, _ = self.rig.opened()
        self.rig.opened('other', revision)
        first = self.rig.listen('A', 'first', 70)
        second = self.rig.listen('A', 'second', 71)
        foreign = self.rig.listen('A', 'first', 70, session='other')
        a, b = self.rig.finish('A'), self.rig.finish('B')
        foreign_finish = self.rig.finish('A', session='other')['finish']
        self.assert_error(self.rig.call('console', '/intake', session='show', finishes=[foreign_finish]), 409, 'material_origin_mismatch')
        self.rig.ok('console', '/intake', session='show', finishes=[a['finish'], b['finish']], records=[second])
        broken = deepcopy(first)
        broken['data']['path'] = ['A1', 'forged']
        self.assert_error(self.rig.call('console', '/seal', session='show', records=[broken]), 409, 'invalid_evidence')
        self.assert_error(self.rig.call('console', '/seal', session='show', records=[first, foreign]), 409, 'material_origin_mismatch')
        retained = self.rig.ok('console', '/seal', session='show')
        self.assertEqual(retained['missing_sequences'], {'A': [1]})
        done = self.rig.ok('console', '/seal', session='show', records=[first])
        volume = self.rig.ok('console', '/volume', volume_id=done['volume_id'])
        self.assertEqual(volume['desks'][0]['records'], [first, second])

    def test_empty_desk_and_reopen(self):
        _, _, receipts, _ = self.rig.opened()
        first = self.rig.listen('A', 'first', 67)
        a, b = self.rig.finish('A'), self.rig.finish('B')
        self.assertEqual(b['finish']['data']['last_sequence'], 0)
        self.assertEqual(b['records'], [])
        result = self.rig.ok('console', '/seal', session='show', finishes=[a['finish'], b['finish']], records=[first])
        volume_id = result['volume_id']
        original = self.rig.call('console', '/volume', volume_id=volume_id)
        self.assertEqual(original.status, 200)
        self.assertEqual([segment['desk'] for segment in original.data['desks']], ['A', 'B'])
        b_segment = original.data['desks'][1]
        self.assertEqual(b_segment['finish'], b['finish'])
        self.assertEqual(b_segment['install'], receipts['B'])
        self.assertEqual(b_segment['records'], [])
        self.rig.restart('console')
        self.rig.publish(reverse_draft())
        self.assertEqual(self.rig.call('console', '/volume', volume_id=volume_id).raw, original.raw)
        self.assertEqual(self.rig.ok('console', '/seal', session='show', finishes=[b['finish']], records=[first]), result)

    def test_missing_finish(self):
        self.rig.opened()
        a = self.rig.finish('A')
        b = self.rig.finish('B')
        pending = self.rig.ok('console', '/seal', session='show', finishes=[a['finish']])
        self.assertEqual(pending, {'status': 'incomplete', 'missing_finishes': ['B'], 'missing_sequences': {}})
        sealed = self.rig.ok('console', '/seal', session='show', finishes=[b['finish']])
        self.assertEqual(sealed['status'], 'sealed')
        self.assertEqual(self.rig.ok('console', '/volume', volume_id=sealed['volume_id'])['desks'][1]['finish'], b['finish'])

    def test_read_unknown(self):
        self.rig.opened()
        before = self.rig.ok('console', '/session', session='show')
        self.assert_error(self.rig.call('console', '/volume', volume_id='missing'), 404, 'volume_not_found')
        self.assertEqual(self.rig.ok('console', '/session', session='show'), before)
        self.assertEqual(self.rig.ok('console', '/seal', session='show')['missing_finishes'], ['A', 'B'])
