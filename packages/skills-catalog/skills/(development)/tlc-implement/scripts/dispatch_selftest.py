#!/usr/bin/env python3
"""Portable deterministic dispatcher tests; no workers or external services."""
import copy
import importlib.util
from itertools import product
import json
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

SCRIPT = Path(__file__).resolve().with_name('dispatch.py')
SPEC = importlib.util.spec_from_file_location('tlc_dispatch', SCRIPT)
DISPATCH = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(DISPATCH)


def plan(edges, capacity=4):
    return {'capacity': capacity,
            'capacity_reason': 'Observed host worker allocation limits simultaneous isolated worker instances.',
            'fronts': [{'id': fid, 'depends_on': deps, 'module': 'catalog',
                        'deliverable': fid + ' verified artifact',
                        'contract': 'Stable versioned input and output fixture is available.',
                        'split': 'Separate artifact owners can author independently using stable fixtures.',
                        'why': 'Consumes the published fixture produced by its listed predecessor.',
                        'dependency_evidence': {dep: 'Published fixture supplies the exact schema consumed by this artifact.'
                                                for dep in deps},
                        'writes': ['artifacts/' + fid + '.txt']}
                       for fid, deps in edges]}


def state(capacity=2):
    return {'owner': 'queue-owner', 'shared_budget': capacity, 'fronts': {},
            'budget_reason': 'This fixture reserves a smaller worker allocation for the current run.',
            'pools': {'subagent': {'capacity': capacity, 'occupied': 0,
                                   'evidence': 'Host observed available native worker slots.'},
                      'codex-exec': {'capacity': 0, 'occupied': 0,
                                     'evidence': 'No CLI worker allocation is available.'}}}


class DispatcherTests(unittest.TestCase):
    def test_maximum_against_exhaustive_assignment_search(self):
        ids = 'ABCD'
        graph = plan([(fid, []) for fid in ids])
        # Validate once. The graph never changes during this enumeration.
        self.assertEqual(DISPATCH._plan_errors(graph), [])
        cases = 0
        with patch.object(DISPATCH, '_plan_errors', return_value=[]):
            for allowed in product((None, *DISPATCH.POOLS), repeat=len(ids)):
                options = [(None, p) if p else (None, *DISPATCH.POOLS) for p in allowed]
                possibilities = {(a.count('subagent'), a.count('codex-exec')) for a in product(*options)}
                for native, cli, budget in product(range(3), range(3), range(1, 5)):
                    s = state(budget)
                    s['pools']['subagent']['capacity'] = native
                    s['pools']['codex-exec']['capacity'] = cli
                    s['fronts'] = {k: dict(status='pending', pool=p) for k, p in zip(ids, allowed)}
                    expected = max(x+y for x, y in possibilities if x <= native and y <= cli and x+y <= budget)
                    result = DISPATCH.decide(graph, s)
                    self.assertEqual(len(result['dispatch']), expected, (allowed, native, cli, budget))
                    self.assertEqual(result['allocation']['maximum'], expected)
                    cases += 1
        self.assertEqual(cases, 2916)

    def test_certificate_refuses_underfill_duplicate_wrong_pool_and_blocked_work(self):
        graph, s = plan([('A', []), ('B', []), ('C', ['A'])]), state()
        s['fronts']['B'] = dict(status='pending', pool='subagent')
        s['pools']['codex-exec']['capacity'] = 1
        a, b, c = [dict(front=k, pool='subagent') for k in 'ABC']
        for invalid in ([a], [a, a], [a, dict(b, pool='codex-exec')], [a, c]):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                DISPATCH.certify(graph, s, invalid)

    def test_same_graph_two_and_four_slots(self):
        graph = plan([(x, []) for x in ('A', 'B', 'C', 'D')])
        self.assertEqual(DISPATCH.decide(graph, state(2))['dispatch'], ['A', 'B'])
        self.assertEqual(DISPATCH.decide(graph, state(4))['dispatch'], ['A', 'B', 'C', 'D'])

    def test_reduced_budget_needs_its_own_evidence(self):
        graph = plan([(x, []) for x in ('A', 'B', 'C', 'D')])
        graph.pop('capacity_reason')
        snapshot = state(4)
        snapshot['shared_budget'] = 2
        snapshot.pop('budget_reason')
        with self.assertRaisesRegex(ValueError, 'budget_reason'):
            DISPATCH.decide(graph, snapshot)
        snapshot['budget_reason'] = ' '
        with self.assertRaisesRegex(ValueError, 'budget_reason'):
            DISPATCH.decide(graph, snapshot)
        snapshot['budget_reason'] = 'Two approved slots are reserved for the release validation.'
        self.assertEqual(DISPATCH.decide(graph, snapshot)['dispatch'], ['A', 'B'])
        snapshot.pop('budget_reason')
        snapshot['fronts'] = {fid: {'status': 'completed'} for fid in ('A', 'B')}
        self.assertEqual(DISPATCH.decide(graph, snapshot)['dispatch'], ['C', 'D'])

    def test_single_module_short_fanout(self):
        graph = plan([('Contract', []), ('Server_tests', ['Contract']),
                      ('Browser_tests', ['Contract'])])
        snapshot = state()
        self.assertEqual(DISPATCH.decide(graph, snapshot)['dispatch'], ['Contract'])
        snapshot['fronts']['Contract'] = {'status': 'completed'}
        self.assertEqual(DISPATCH.decide(graph, snapshot)['dispatch'],
                         ['Server_tests', 'Browser_tests'])

    def test_incremental_cross_module_refill(self):
        graph = plan([('A', []), ('B', []), ('C', ['A'])])
        graph['fronts'][2]['module'] = 'other-module'
        snapshot = state()
        snapshot['fronts'] = {'A': {'status': 'completed'},
                              'B': {'status': 'running', 'pool': 'subagent', 'instance': 'worker-b'}}
        self.assertEqual(DISPATCH.decide(graph, snapshot)['dispatch'], ['C'])

    def test_occupied_slots_and_shared_budget(self):
        graph = plan([(x, []) for x in ('A', 'B', 'C', 'D')])
        snapshot = state(4)
        snapshot['pools']['subagent']['occupied'] = 1
        snapshot['pools']['codex-exec']['capacity'] = 3
        self.assertEqual(DISPATCH.decide(graph, snapshot)['dispatch'], ['A', 'B', 'C', 'D'])
        snapshot['fronts']['A'] = {'status': 'running', 'pool': 'codex-exec', 'instance': 'cli-a'}
        self.assertEqual(DISPATCH.decide(graph, snapshot)['dispatch'], ['B', 'C', 'D'])

    def test_pool_limits_not_inferred(self):
        graph = plan([('A', []), ('B', [])])
        snapshot = state()
        snapshot['fronts']['A'] = {'status': 'pending', 'pool': 'codex-exec'}
        result = DISPATCH.decide(graph, snapshot)
        self.assertEqual(result['dispatch'], ['B'])
        snapshot['pools']['subagent']['capacity'] = 0
        self.assertEqual(DISPATCH.decide(graph, snapshot)['dispatch'], [])
        snapshot['pools']['codex-exec']['capacity'] = 2
        self.assertEqual(DISPATCH.decide(graph, snapshot)['dispatch'], ['A', 'B'])

    def test_flexible_front_does_not_starve_restricted_front(self):
        graph = plan([('Flexible', []), ('Native', [])])
        snapshot = state()
        snapshot['pools']['subagent']['capacity'] = 1
        snapshot['pools']['codex-exec']['capacity'] = 1
        snapshot['fronts']['Native'] = {'status': 'pending', 'pool': 'subagent'}
        result = DISPATCH.decide(graph, snapshot)
        self.assertEqual(result['assignments'], [
            {'front': 'Flexible', 'pool': 'codex-exec'},
            {'front': 'Native', 'pool': 'subagent'}])
        graph['fronts'].reverse()
        self.assertEqual(DISPATCH.decide(graph, snapshot)['assignments'], [
            {'front': 'Native', 'pool': 'subagent'},
            {'front': 'Flexible', 'pool': 'codex-exec'}])

    def test_failure_does_not_release_dependents(self):
        graph = plan([('A', []), ('B', ['A']), ('C', [])])
        snapshot = state()
        snapshot['fronts']['A'] = {'status': 'failed'}
        result = DISPATCH.decide(graph, snapshot)
        self.assertEqual(result['dispatch'], ['C'])
        self.assertEqual(result['blocked'], ['B'])

    def test_input_not_mutated_and_order_stable(self):
        graph = plan([('Z', []), ('A', [])])
        snapshot = state()
        before = copy.deepcopy((graph, snapshot))
        self.assertEqual(DISPATCH.decide(graph, snapshot)['dispatch'], ['Z', 'A'])
        self.assertEqual((graph, snapshot), before)

    def test_malformed_inputs_rejected(self):
        graph, snapshot = plan([('A', []), ('B', ['A'])]), state()
        bad_states = []
        for key, value in [('owner', ''), ('shared_budget', True), ('shared_budget', 5),
                           ('fronts', []), ('fronts', {'Unknown': {'status': 'pending'}}),
                           ('fronts', {'A': {'status': 'ready'}}),
                           ('fronts', {'B': {'status': 'completed'}}),
                           ('fronts', {'A': {'status': 'running', 'pool': 'subagent'}})]:
            bad = copy.deepcopy(snapshot)
            bad[key] = value
            bad_states.append(bad)
        bad = copy.deepcopy(snapshot)
        bad['pools']['subagent']['occupied'] = 3
        bad_states.append(bad)
        bad = copy.deepcopy(snapshot)
        bad['pools']['subagent']['evidence'] = ''
        bad_states.append(bad)
        bad = copy.deepcopy(snapshot)
        bad['fronts'] = {x: {'status': 'running', 'pool': 'subagent', 'instance': 'same'}
                         for x in ('A', 'B')}
        bad_states.append(bad)
        for bad in bad_states:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                DISPATCH.decide(graph, bad)
        cyclic = plan([('A', ['B']), ('B', ['A'])])
        with self.assertRaises(ValueError):
            DISPATCH.decide(cyclic, snapshot)

    def test_cli_crlf_unicode_read_only_and_errors(self):
        with tempfile.TemporaryDirectory(prefix='tlc-dispatch-') as directory:
            root = Path(directory)
            p, s = root / 'parallel.json', root / 'state.json'
            snapshot = state()
            snapshot['owner'] = 'queue-owner-\u2603'
            for target, value in ((p, plan([('A', [])])), (s, snapshot)):
                target.write_bytes((json.dumps(value, ensure_ascii=False, indent=2).replace('\n', '\r\n')).encode('utf-8'))
            before = (p.read_bytes(), s.read_bytes())
            command = [sys.executable, str(SCRIPT), '--plan', str(p), '--state', str(s)]
            result = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(result.stdout.decode('utf-8'))['dispatch'], ['A'])
            self.assertEqual((p.read_bytes(), s.read_bytes()), before)
            # A releases C while the independent B continues occupying one slot.
            p.write_text(json.dumps(plan([('A', []), ('B', []), ('C', ['A'])])), encoding='utf-8')
            snapshot['fronts'] = {'A': {'status': 'completed'}, 'B': {
                'status': 'running', 'pool': 'subagent', 'instance': 'worker-b'}}
            s.write_text(json.dumps(snapshot), encoding='utf-8')
            first = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            second = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            self.assertEqual(first.returncode, 0, first.stderr)
            self.assertEqual(first.stdout, second.stdout)
            self.assertEqual(json.loads(first.stdout.decode('utf-8'))['dispatch'], ['C'])
            s.write_text('{invalid', encoding='utf-8')
            result = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            self.assertEqual(result.returncode, 2)
            self.assertTrue(json.loads(result.stdout.decode('utf-8'))['errors'])


def main():
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(DispatcherTests)
    result = unittest.TextTestRunner(verbosity=1).run(suite)
    return 0 if result.wasSuccessful() else 1


if __name__ == '__main__':
    raise SystemExit(main())
