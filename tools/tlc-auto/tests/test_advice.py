"""Read-only capacity recommendations against local dispatch fixtures."""
import copy
import json
from pathlib import Path
import sys
import unittest

from test_paths import SKILLS
sys.path.insert(0, str(SKILLS / 'tlc-implement/scripts'))
from capacity_advice import advice
from dispatch import decide


class Advice(unittest.TestCase):
    def setUp(self):
        fixture = SKILLS / 'tlc-plan/scripts/fixtures/parallel.json'
        self.plan = json.loads(fixture.read_text(encoding='utf-8'))
        self.plan['capacity'] = 2
        self.plan['capacity_reason'] = 'Controlled fixture limits simultaneous sessions to two workers.'
        base = self.plan['fronts'][0]
        self.plan['fronts'] = []
        for i in range(5):
            front = copy.deepcopy(base)
            front.update(id='F'+str(i), writes=['tests/f'+str(i)+'/'],
                         route={'model': 'fixture-model'})
            self.plan['fronts'].append(front)
        self.state = {'owner': 'fixture', 'shared_budget': 2, 'fronts': {},
                      'pools': {'subagent': {'capacity': 0, 'occupied': 0, 'evidence': 'fixture'},
                                'codex-exec': {'capacity': 5, 'occupied': 0, 'evidence': 'fixture'}}}

    def result(self, remaining=10):
        return advice(self.plan, self.state, decide(self.plan, self.state), remaining)

    def test_useful_extras_and_models(self):
        before = copy.deepcopy((self.plan, self.state))
        result = self.result()
        self.assertEqual(3, result['suggested_extra_slots'])
        self.assertTrue(result['requires_ceiling_change'])
        self.assertEqual(['F2', 'F3', 'F4'], result['suggested_fronts'])
        self.assertEqual([{'model': 'fixture-model', 'count': 3}], result['extra_models'])
        self.assertEqual(before, (self.plan, self.state))
        self.assertEqual(result, self.result())
        json.dumps(result, ensure_ascii=False)

    def test_budget_includes_current_dispatch(self):
        self.assertEqual(1, self.result(3)['suggested_extra_slots'])
        self.assertEqual('session_budget_exhausted', self.result(2)['reason'])
        self.assertEqual(0, self.result(0)['suggested_extra_slots'])

    def test_running_consumes_pool_and_ceiling(self):
        self.state['fronts']['F0'] = {'status': 'running', 'pool': 'codex-exec', 'instance': 'one'}
        result = self.result()
        self.assertEqual(1, result['running'])
        self.assertEqual(3, result['known_free_slots_snapshot'])
        self.assertEqual(3, result['suggested_extra_slots'])

    def test_blocked_only_not_recommended(self):
        for front in self.plan['fronts'][1:]:
            front['depends_on'] = ['F0']
            front['why'] = 'Needs delivered source contract before implementation.'
        result = self.result()
        self.assertEqual(4, result['blocked']['count'])
        self.assertEqual('dependencies_only', result['reason'])
        self.assertEqual(0, result['suggested_extra_slots'])

    def test_physical_capacity_and_external_occupation(self):
        pool = self.state['pools']['codex-exec']
        pool['capacity'] = 2
        result = self.result()
        self.assertEqual('physical_slots_required', result['reason'])
        self.assertEqual(5, result['trial_ceiling'])
        self.assertEqual({'fixture-model': 3}, result['trial_models'])
        self.assertEqual(3, result['physical_extra_slots_needed'])
        self.assertEqual(0, result['suggested_extra_slots'])
        pool.update(capacity=5, occupied=1)
        self.assertEqual('external_capacity_occupied', self.result()['reason'])
        self.assertIsNone(self.result()['trial_ceiling'])
        self.assertEqual(0, self.result()['suggested_extra_slots'])
        pool.update(capacity=0, occupied=0)
        self.assertEqual('no_backend_capacity', self.result()['reason'])

    def test_unsupported_backend_and_unknown_model(self):
        for front in self.plan['fronts']:
            self.state['fronts'][front['id']] = {'status': 'pending', 'pool': 'subagent'}
        self.assertEqual('no_codex_exec_work', self.result()['reason'])
        self.state['fronts'] = {}
        del self.plan['fronts'][2]['route']
        self.assertIn({'model': 'unspecified', 'count': 1}, self.result()['extra_models'])

    def test_invalid_budget(self):
        for budget in (-1, True, 1.5, None):
            with self.subTest(budget=budget), self.assertRaises(ValueError):
                self.result(budget)
