from copy import deepcopy

from store import artifact_id
from tests.support import RehearsalTest, reverse_draft, scenario


class TestMonitoring(RehearsalTest):
    def only_a(self):
        revision = self.rig.publish()
        self.rig.create('show')
        orders = self.rig.issue('show', revision)
        receipt = self.rig.install('A', orders['A'], revision)
        self.rig.ok('console', '/install-receipt', session='show', receipt=receipt)
        return revision, orders, receipt

    def assert_unopened(self):
        self.assertFalse(self.rig.ok('console', '/session', session='show')['opened'])
        self.assert_error(self.rig.call('console', '/opening', session='show'), 404, 'opening_not_found')
        self.assert_error(self.rig.call('A', '/listen', session='show', operation='first', channel='A1', db=70), 409, 'desk_not_open')

    def test_open_requires_two_receipts(self):
        _, _, receipt = self.only_a()
        refused = self.rig.call('console', '/open', session='show', receipts=[receipt])
        self.assert_error(refused, 409, 'opening_incomplete')
        self.assertEqual(refused.data['missing_desks'], ['B'])
        self.assert_unopened()

    def test_duplicate_receipt(self):
        revision, orders, receipt = self.only_a()
        self.assert_error(self.rig.call('console', '/open', session='show', receipts=[receipt, receipt]), 409, 'duplicate_opening_desk')
        self.assert_unopened()
        other = self.rig.install('B', orders['B'], revision)
        self.rig.open('show', {'A': receipt, 'B': other})
        self.assertEqual(self.rig.listen('A', 'first', 70)['data']['sequence'], 1)

    def test_mixed_round(self):
        _, _, receipt = self.only_a()
        revision = self.rig.publish(reverse_draft())
        orders = self.rig.issue('show', revision)
        new_b = self.rig.install('B', orders['B'], revision)
        self.assert_error(self.rig.call('console', '/open', session='show', receipts=[receipt, new_b]), 409, 'not_current_receipt')
        self.assert_unopened()
        self.assertEqual(self.rig.ok('console', '/install-receipts', session='show'), {'receipts': []})

    def test_open_retry(self):
        revision, _, receipts = self.rig.prepare()
        response = self.rig.deliver_then_drop('console', '/open', session='show', receipts=list(receipts.values()))
        self.assertEqual(response.status, 200)
        self.assert_error(self.rig.call('A', '/listen', session='show', operation='first', channel='A1', db=70), 409, 'desk_not_open')
        self.rig.restart('console')
        basis = self.rig.ok('console', '/opening', session='show')
        self.assertEqual(response.data, basis)
        self.assertEqual(self.rig.ok('console', '/open', session='show', receipts=list(reversed(list(receipts.values())))), basis)
        refused = self.rig.call('console', '/issue', session='show', revision_id=revision['revision_id'])
        self.assert_error(refused, 409, 'session_open')
        bad = deepcopy(basis['passes']['A'])
        bad['data']['order_id'] = 'different'
        self.assert_error(self.rig.call('A', '/apply-opening', basis=bad), 409, 'invalid_evidence')
        patch = self.rig.ok('A', '/apply-opening', basis=basis['passes']['A'])
        self.assertEqual(self.rig.ok('A', '/apply-opening', basis=basis['passes']['A']), patch)
        self.assertEqual(patch['opening_id'], artifact_id(basis['passes']['A']))
        self.assertEqual(self.rig.listen('A', 'first', 70)['data']['sequence'], 1)

    def test_level_and_replay(self):
        self.rig.opened()
        at = self.rig.listen('A', 'at', 70)
        request = {'session': 'show', 'operation': 'above', 'channel': 'A1', 'db': 71}
        lost = self.rig.deliver_then_drop('A', '/listen', **request)
        self.assertEqual(lost.status, 200)
        self.rig.restart('A')
        self.assertEqual(self.rig.ok('A', '/listening-receipt', session='show', operation='above'), lost.data)
        replay = self.rig.ok('A', '/listen', **request)
        self.assertEqual(replay, lost.data)
        self.assert_error(self.rig.call('A', '/listen', **{**request, 'db': 72}), 409, 'operation_conflict')
        self.assertEqual([at['data']['sequence'], replay['data']['sequence']], [1, 2])
        self.assertEqual(replay['data']['path'], ['A1', 'S'])
        flags = [at['data']['over_limit'], replay['data']['over_limit']]
        self.assertEqual(flags, [False, True])
        finish = self.rig.finish('A')
        self.assertEqual(finish['records'], [at, replay])
        self.assertEqual(finish['finish']['data']['last_sequence'], 2)
        scenario('v5', {'limit_db': 70, 'readings': [70, 71]}, [False, True], flags,
                 2, finish['finish']['data']['last_sequence'],
                 ['desk/listen.py', 'monitor/journal.py', 'monitor/levels.py', 'monitor/finish.py'],
                 '70 equals the line and 71 is one above it. Two distinct operations create two records.')

    def test_invalid_reading(self):
        self.rig.opened()
        for value in (None, True, 70.5, '70'):
            with self.subTest(value=value):
                refused = self.rig.call('A', '/listen', session='show', operation='sample', channel='A1', db=value)
                self.assert_error(refused, 400, 'invalid_decibels')
        refused = self.rig.call('A', '/listen', session='show', operation='sample', channel='B1', db=70)
        self.assert_error(refused, 404, 'channel_not_installed')
        self.assertEqual(self.rig.listen('A', 'sample', 70)['data']['sequence'], 1)
        refused = self.rig.call('A', '/listen', session='show', operation='sample', channel='B1', db=70)
        self.assert_error(refused, 409, 'operation_conflict')

    def test_late_install_preserves_open_patch(self):
        old = self.rig.publish()
        self.rig.create('show')
        old_orders = self.rig.issue('show', old)
        delayed = self.rig.hold('A', '/install', {'order': old_orders['A'], 'revision': old})
        current = self.rig.publish(reverse_draft())
        _, _, _, basis = self.rig.opened(revision=current)
        self.rig.stop('console')
        self.rig.restart('A')
        self.assert_error(delayed(), 409, 'locked_patch')
        self.assert_error(self.rig.call('A', '/install-receipt', order_id=artifact_id(old_orders['A'])), 404, 'install_receipt_not_found')
        patch = self.rig.ok('A', '/patch', session='show')
        self.assertEqual(patch['opening_id'], artifact_id(basis['passes']['A']))
        self.assertEqual(patch['upstream'], {'A1': 'B1'})
        heard = self.rig.listen('A', 'after-restart', 71)['data']
        self.assertEqual(heard['revision_id'], current['revision_id'])
        self.assertEqual(heard['path'], ['A1', 'B1', 'S'])

    def test_install_replay(self):
        first = self.rig.publish()
        _, old_orders, old_receipts = self.rig.prepare(revision=first)
        current = self.rig.publish(reverse_draft())
        _, _, _, _ = self.rig.opened(revision=current)
        before = self.rig.ok('A', '/patch', session='show')
        self.assertEqual(self.rig.install('A', old_orders['A'], first), old_receipts['A'])
        self.assertEqual(self.rig.ok('A', '/patch', session='show'), before)
        self.assertEqual(before['revision_id'], current['revision_id'])
