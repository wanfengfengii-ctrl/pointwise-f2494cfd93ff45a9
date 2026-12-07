from copy import deepcopy

from store import artifact_id
from tests.support import RehearsalTest, draft_sample, reverse_draft, scenario


class TestPreparation(RehearsalTest):
    def test_routes_and_installs(self):
        revision, orders, receipts = self.rig.prepare()
        expected = {'A1': ['A1', 'S'], 'B1': ['B1', 'A1', 'S']}
        self.assertEqual(revision['paths'], expected)
        for desk in ('A', 'B'):
            data = receipts[desk]['data']
            self.assertEqual(data['order_id'], artifact_id(orders[desk]))
            self.assertEqual(data['revision_id'], revision['revision_id'])
            self.assertEqual(data['preset']['channels'], [desk + '1'])
            self.rig.ok('console', '/install-receipt', session='show', receipt=receipts[desk])
        returned = self.rig.ok('console', '/install-receipts', session='show')['receipts']
        self.assertEqual(returned, [receipts['A'], receipts['B']])
        desks = [receipt['data']['desk'] for receipt in returned]
        scenario('v1', draft_sample(), expected, revision['paths'], ['A', 'B'], desks,
                 ['wiring/check.py', 'wiring/revisions.py', 'desk/install.py', 'issue/receipts.py'],
                 'Trace A1 directly to S and B1 through A1. Each desk returns its own order once.')

    def test_draft_restart(self):
        draft = draft_sample()
        self.rig.ok('console', '/draft/save', **draft)
        edited = reverse_draft()
        self.rig.ok('console', '/draft/save', **edited)
        self.rig.restart('console')
        self.assertEqual(self.rig.ok('console', '/draft', draft='matinee'), edited)
        invalid = deepcopy(edited)
        invalid['presets'][0]['channels'] = ['B1']
        self.assert_error(self.rig.call('console', '/draft/save', **invalid), 400, 'invalid_preset_members')
        self.assertEqual(self.rig.ok('console', '/draft', draft='matinee'), edited)

    def test_freeze_edit(self):
        original = self.rig.publish()
        replacement = self.rig.publish(reverse_draft())
        self.assertNotEqual(original['revision_id'], replacement['revision_id'])
        self.rig.restart('console')
        self.assertEqual(self.rig.ok('console', '/revision', revision_id=original['revision_id']), original)
        diff = self.rig.ok('console', '/compare', before=original['revision_id'], after=replacement['revision_id'])
        self.assertEqual(diff['channels'], [
            {'channel': 'A1', 'before': {'desk': 'A', 'upstream': 'S', 'path': ['A1', 'S']},
             'after': {'desk': 'A', 'upstream': 'B1', 'path': ['A1', 'B1', 'S']}},
            {'channel': 'B1', 'before': {'desk': 'B', 'upstream': 'A1', 'path': ['B1', 'A1', 'S']},
             'after': {'desk': 'B', 'upstream': 'S', 'path': ['B1', 'S']}},
        ])
        self.rig.opened(revision=original)
        self.assertEqual(self.rig.ok('B', '/listen-path', session='show', channel='B1')['path'], ['B1', 'A1', 'S'])

    def test_reissue_round(self):
        first = self.rig.publish()
        second = self.rig.publish(reverse_draft())
        self.rig.create('show')
        round_one = self.rig.issue('show', first)
        old = self.rig.install('A', round_one['A'], first)
        self.rig.ok('console', '/install-receipt', session='show', receipt=old)
        round_two = self.rig.issue('show', second)
        round_three = self.rig.issue('show', first)
        self.assertEqual(self.rig.issue('show', first), round_three)
        self.assertEqual(round_three['A']['data']['round'], 3)
        self.assertNotEqual(artifact_id(round_three['A']), artifact_id(round_one['A']))
        self.rig.ok('console', '/install-receipt', session='show', receipt=old)
        self.assertEqual(self.rig.ok('console', '/install-receipts', session='show'), {'receipts': []})
        self.assertEqual(self.rig.ok('console', '/install-receipts', session='show', round=1), {'receipts': [old]})
        self.assertEqual(self.rig.ok('console', '/orders', session='show', round=2)['orders'], list(round_two.values()))
        fresh = self.rig.install('A', round_three['A'], first)
        self.rig.ok('console', '/install-receipt', session='show', receipt=fresh)
        self.assertEqual(self.rig.ok('console', '/install-receipts', session='show'), {'receipts': [fresh]})
        self.assert_error(self.rig.call('A', '/install', order=round_two['A'], revision=second), 409, 'stale_order')
        self.assertEqual(self.rig.install('A', round_one['A'], first), old)
        self.assertEqual(self.rig.ok('A', '/patch', session='show')['round'], 3)

    def test_group_install(self):
        revision = self.rig.publish(draft_sample('two_channels'))
        self.rig.create('show')
        order = self.rig.issue('show', revision)['A']
        result = self.rig.install('A', order, revision)
        self.assertEqual(result['data']['preset']['channels'], ['A2', 'A1'])
        self.assertEqual(self.rig.ok('A', '/patch', session='show')['upstream'], {'A1': 'S', 'A2': 'B2'})
        self.rig.restart('A')
        self.assertEqual(self.rig.install('A', order, revision), result)
        self.assertEqual(self.rig.ok('A', '/install-receipt', order_id=artifact_id(order)), result)
        self.assert_error(self.rig.call('A', '/install', order=order, revision={}), 409, 'operation_conflict')

    def test_cycle_rejected(self):
        draft = draft_sample()
        draft['layout']['routes'][0]['upstream'] = 'B1'
        self.rig.ok('console', '/draft/save', **draft)
        failed = self.rig.call('console', '/publish', draft='matinee')
        self.assert_error(failed, 422, 'invalid_routes')
        self.assertNotIn('revision_id', failed.data)
        expected = [
            {'channel': channel, 'reason': 'cycle', 'members': ['A1', 'B1']}
            for channel in ('A1', 'B1')
        ]
        self.assertEqual(failed.data['diagnostics'], expected)
        self.rig.create('show')
        denied = self.rig.call('console', '/issue', session='show', revision_id='matinee')
        self.assert_error(denied, 404, 'revision_not_found')
        state = self.rig.ok('console', '/session', session='show')
        self.assertEqual((state['round'], state['revision_id']), (0, None))
        scenario('v2', draft, expected, failed.data['diagnostics'], 0, state['round'],
                 ['wiring/check.py', 'wiring/revisions.py', 'issue/orders.py'],
                 'Following either channel revisits its starting node before reaching S. The issue round stays zero.')

    def test_route_errors(self):
        draft = draft_sample()
        draft['layout']['routes'][0]['upstream'] = 'absent'
        self.rig.ok('console', '/draft/save', **draft)
        failure = self.rig.call('console', '/publish', draft='matinee')
        self.assert_error(failure, 422, 'invalid_routes')
        self.assertEqual(failure.data['diagnostics'], [
            {'channel': channel, 'reason': 'unknown_upstream', 'at': 'A1', 'upstream': 'absent'}
            for channel in ('A1', 'B1')
        ])
        draft['layout']['routes'][0]['upstream'] = None
        self.rig.ok('console', '/draft/save', **draft)
        failure = self.rig.call('console', '/publish', draft='matinee')
        self.assert_error(failure, 422, 'invalid_routes')
        self.assertEqual([row['reason'] for row in failure.data['diagnostics']], ['empty_upstream', 'empty_upstream'])
        draft['layout']['host'] = None
        self.rig.ok('console', '/draft/save', **draft)
        failure = self.rig.call('console', '/publish', draft='matinee')
        self.assert_error(failure, 422, 'invalid_routes')
        self.assertEqual(failure.data['diagnostics'], [
            {'channel': 'A1', 'reason': 'missing_host'}, {'channel': 'B1', 'reason': 'missing_host'},
        ])

    def test_wrong_desk_order(self):
        revision, orders, receipts = self.rig.prepare()
        before = self.rig.ok('A', '/patch', session='show')
        self.assert_error(self.rig.call('A', '/install', order=orders['B'], revision=revision), 409, 'wrong_desk')
        self.assertEqual(self.rig.ok('A', '/patch', session='show'), before)
        self.assertEqual(self.rig.ok('A', '/install-receipt', order_id=artifact_id(orders['A'])), receipts['A'])
        self.assert_error(self.rig.call('A', '/install-receipt', order_id=artifact_id(orders['B'])), 404, 'install_receipt_not_found')

    def test_wrong_revision(self):
        original, _, _ = self.rig.prepare()
        before = self.rig.ok('A', '/patch', session='show')
        revision = self.rig.publish(reverse_draft())
        order = self.rig.issue('show', revision)['A']
        self.assert_error(self.rig.call('A', '/install', order=order, revision=original), 409, 'wrong_revision')
        self.assertEqual(self.rig.ok('A', '/patch', session='show'), before)
        self.assert_error(self.rig.call('A', '/install-receipt', order_id=artifact_id(order)), 404, 'install_receipt_not_found')
