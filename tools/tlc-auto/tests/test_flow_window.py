"""Exercise the shared delivery window in disposable local Git clones."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

from test_paths import SKILLS
sys.path.insert(0, str(SKILLS/'tlc-implement/scripts'))
import flow
from compose import compile_dir, read_json, store


class FlowWindow(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()/'pivot'
        self.root.mkdir()
        self.git('init', '-q', '-b', 'develop-mix')
        store(self.root/'.tlc.json', dict(slots=6, max_sessions=6, timeout=12,
              reason='Six author slots for three isolated pairs of build and test owners.'))
        (self.root/'shared.py').write_text('version = 1\n', encoding='utf-8')
        self.git('add', '.tlc.json', 'shared.py')
        self.git('commit', '-qm', 'offline baseline')
        self.inventory = self.root/'.git/tlc-flow.json'
        store(self.inventory, dict(repository='org/project', slots=6, plans={}, open=True))

    def git(self, *args):
        subprocess.run([shutil.which('git'), '-c', 'user.name=Fixture', '-c',
                        'user.email=dev@example.invalid', '-c', 'commit.gpgsign=false',
                        '-c', 'core.hooksPath=.git/disabled', *args], cwd=self.root, check=True)

    def checkout(self, key, output=None, inputs=()):
        path = self.root.parent/key
        self.git('clone', '-q', '--no-hardlinks', str(self.root), str(path))
        directory = path/'.specs/features'/key
        directory.mkdir(parents=True)
        for doc in ('plan.md', 'checks.md'):
            shutil.copyfile(SKILLS/'tlc-implement/scripts/fixtures'/doc, directory/doc)
        parts = [dict(module='order', file=file, role=role, size='normal', ac=list(range(1, 8)),
                      job='Implement the concrete order contract.',
                      split='Separate files allow concurrent work against the frozen order examples.')
                 for role, file in [('build', output or key+'.py'), ('test', 'test_'+key+'.py')]]
        store(directory/'work.json', dict(contract='Order state and retry truth table.',
                                          inputs=list(inputs), parts=parts))
        store(directory/'parallel.json', compile_dir(directory))
        return path

    def close_inventory(self):
        spec = read_json(self.inventory)
        spec['open'] = False
        store(self.inventory, spec)
        return flow.inventory(self.root)

    def test_default_window_overlaps_three_keeps_failure_local_and_holds_fourth(self):
        # Existing hand-written inventories also benefit from the default window.
        plans = {key: dict(checkout=str(self.checkout(key)), needs=[]) for key in 'ABCD'}
        store(self.inventory, dict(repository='org/project', slots=6, plans=plans, open=False))
        try:
            spec = flow.inventory(self.root)
        except ValueError as exc:
            self.fail(f'valid inventory without max_pending rejected: {exc}')
        jobs, _ = flow.contracts(self.root, spec, {})
        self.assertEqual(flow.select(jobs, {}, 4, spec['max_pending'])[0], ['A', 'B'])
        together = threading.Barrier(3, timeout=15)
        seen = []

        def launch(host, hook):
            key = host.directory.name
            seen.append(key)
            if key == 'D':
                raise AssertionError('staging alone must not release a pending slot')
            together.wait()
            if key == 'A':
                raise ValueError('isolated author failure')

        with patch.object(flow.Delivery, 'launch', launch):
            self.assertEqual(flow.coordinate(self.root, None), 1)
            self.assertEqual(flow.coordinate(self.root, None), 1)
        self.assertCountEqual(seen, 'ABC')
        _, rows = flow.ledger(self.root, spec)
        self.assertEqual({k: r['phase'] for k, r in rows.items()},
                         {'A': 'partial', 'B': 'staged', 'C': 'staged'})
        self.assertEqual(rows['A']['error'], 'isolated author failure')
        self.assertEqual({r['base'] for r in rows.values()}, {flow.pivot(self.root)})

    def test_shared_writers_and_reader_wait_for_their_predecessors(self):
        flow.enqueue(self.root, 'A', self.checkout('A', output='shared.py'))
        flow.enqueue(self.root, 'B', self.checkout('B', inputs=['shared.py']))
        flow.enqueue(self.root, 'C', self.checkout('C', output='shared.py'))
        flow.enqueue(self.root, 'D', self.checkout('D', output='shared.py'))
        spec = self.close_inventory()
        self.assertIn('A', spec['plans']['B']['needs'])
        self.assertIn('B', spec['plans']['C']['needs'])
        self.assertIn('C', spec['plans']['D']['needs'])
        with patch.object(flow.Delivery, 'launch', lambda host, hook: None):
            self.assertEqual(flow.coordinate(self.root, None), 1)
        _, rows = flow.ledger(self.root, spec)
        self.assertEqual({k: r['phase'] for k, r in rows.items()}, {'A': 'staged'})

    def test_concurrent_enqueues_preserve_both_independent_plans(self):
        paths = {key: self.checkout(key) for key in 'AB'}
        start = threading.Barrier(2, timeout=15)

        def register(key):
            start.wait()
            flow.enqueue(self.root, key, paths[key])

        with ThreadPoolExecutor(max_workers=2) as pool:
            list(pool.map(register, paths))
        spec = self.close_inventory()
        self.assertEqual(spec['plans'], {key: dict(checkout=str(path), needs=[])
                                         for key, path in paths.items()})

    def test_enqueue_rejects_used_checkout_before_modifying_window(self):
        work = self.checkout('dirty')
        (work/'.specs/features/dirty/execution.json').write_text('{}', encoding='utf-8')
        original = self.inventory.read_bytes()
        with self.assertRaisesRegex(ValueError, 'existing run'):
            flow.enqueue(self.root, 'dirty', work)
        self.assertEqual(self.inventory.read_bytes(), original)

    def test_pending_producer_can_supply_a_new_input_but_typos_are_rejected(self):
        flow.enqueue(self.root, 'A', self.checkout('A'))
        result = flow.enqueue(self.root, 'B', self.checkout('B', inputs=['A.py']))
        self.assertEqual(result['needs'], ['A'])
        with self.assertRaisesRegex(ValueError, 'unknown input'):
            flow.enqueue(self.root, 'C', self.checkout('C', inputs=['missing.py']))
        self.assertEqual(list(read_json(self.inventory)['plans']), ['A', 'B'])

    def test_no_circular_or_stalled_repair_registration(self):
        a = self.checkout('A', output='shared.py')
        b = self.checkout('B', output='shared.py')
        repair = self.checkout('R', output='shared.py')
        flow.enqueue(self.root, 'A', a)
        flow.enqueue(self.root, 'B', b)
        original = read_json(self.inventory)
        jobs, _ = flow.contracts(self.root, original, {})
        store(self.root/'.git/tlc-flow-state.json', {
            'A':dict(repository=original['repository'], contract=original['plans']['A'],
                     graph=jobs['A']['graph'], phase='landed', sha=flow.head(self.root))})
        with self.assertRaisesRegex(ValueError, 'repair'):
            flow.enqueue(self.root, 'R', repair, repair_of='A')
        self.assertEqual(read_json(self.inventory), original)
        original['plans']['B']['needs'].append('R')
        store(self.inventory, original)
        with self.assertRaisesRegex(ValueError, 'cyclic'):
            flow.enqueue(self.root, 'R', repair)
        self.assertEqual(read_json(self.inventory), original)
