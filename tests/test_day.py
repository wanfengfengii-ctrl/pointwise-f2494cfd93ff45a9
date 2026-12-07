import unittest

from tests.support import RehearsalTest, sample, scenario


class TestDay(RehearsalTest):
    def test_loopback_day(self):
        day = sample()
        draft = {name: day[name] for name in ('draft', 'layout', 'presets')}
        saved = self.rig.ok('console', '/draft/save', **draft)
        self.assertEqual(saved, draft)
        revision = self.rig.ok('console', '/publish', draft=day['draft'])
        self.assertEqual(revision['paths']['B1'], ['B1', 'A1', 'S'])
        self.rig.create('matinee')
        orders = self.rig.issue('matinee', revision)
        installed = {}
        for desk in ('A', 'B'):
            installed[desk] = self.rig.install(desk, orders[desk], revision)
            self.rig.ok('console', '/install-receipt', session='matinee', receipt=installed[desk])
        basis = self.rig.open('matinee', installed)
        self.assertEqual(basis['receipts'], installed)
        b_path = self.rig.ok('B', '/listen-path', session='matinee', channel='B1')['path']
        self.assertEqual(b_path, ['B1', 'A1', 'S'])
        records = [self.rig.ok('A', '/listen', session='matinee', **row) for row in day['readings']]
        flags = [row['data']['over_limit'] for row in records]
        self.assertEqual(flags, [False, True])
        a = self.rig.finish('A', 'matinee')
        b = self.rig.finish('B', 'matinee')
        self.assertEqual(a['records'], records)
        self.assertEqual(b['records'], [])
        self.assertEqual(b['finish']['data']['last_sequence'], 0)
        finishes = [a['finish'], b['finish']]
        pending = self.rig.ok('console', '/seal', session='matinee', finishes=finishes, records=records[1:])
        self.assertEqual(pending, {'status': 'incomplete', 'missing_finishes': [], 'missing_sequences': {'A': [1]}})
        result = self.rig.ok('console', '/seal', session='matinee', records=records[:1])
        self.assertEqual(result['status'], 'sealed')
        first = self.rig.call('console', '/volume', volume_id=result['volume_id'])
        self.rig.restart('console')
        original = self.rig.call('console', '/volume', volume_id=result['volume_id'])
        self.assertEqual((first.status, original.status), (200, 200))
        self.assertEqual(original.raw, first.raw)
        self.assertEqual(original.data['revision'], revision)
        a_segment, b_segment = original.data['desks']
        self.assertEqual((a_segment['desk'], b_segment['desk']), ('A', 'B'))
        self.assertEqual(a_segment['records'], records)
        self.assertEqual(b_segment['records'], [])
        self.assertEqual(b_segment['install'], installed['B'])
        self.assertEqual(b_segment['finish'], b['finish'])
        actual = {'b_path': b_path, 'flags': flags, 'missing': pending['missing_sequences']}
        downstream = {
            'a_sequence': [row['data']['sequence'] for row in a_segment['records']],
            'b_last': b_segment['finish']['data']['last_sequence'],
            'b_has_install': b_segment['install'] == installed['B'],
            'reopened_bytes_equal': original.raw == first.raw,
        }
        expected = {'b_path': ['B1', 'A1', 'S'], 'flags': [False, True], 'missing': {'A': [1]}}
        expected_archive = {'a_sequence': [1, 2], 'b_last': 0, 'b_has_install': True, 'reopened_bytes_equal': True}
        self.assertEqual(actual, expected)
        self.assertEqual(downstream, expected_archive)
        scenario('v8.loopback_day', day, expected, actual, expected_archive, downstream,
                 ['wiring/check.py', 'issue/admission.py', 'desk/listen.py', 'monitor/journal.py',
                  'monitor/finish.py', 'archive/coverage.py', 'archive/seal.py', 'archive/retrieve.py'],
                 'Hand trace B1 via A1 to S. Compare 70 and 71 to 70. Deliver sequence 2 before 1 and preserve the formal zero finish.')


if __name__ == '__main__':
    unittest.main()
