"""Front-level reservations across disposable, offline author hosts."""
import concurrent.futures as cf
import json
from pathlib import Path
import shutil
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from test_paths import SKILLS

SCRIPTS = SKILLS/'tlc-implement/scripts'
sys.path.insert(0, str(SCRIPTS))
import autobuild
from compose import compile_dir, digest, read_json, store
from measure import measure
from parallel_run import validate
from tlc_slots import AuthorSlots


class SharedAuthors(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.hosts = {}
        self.lock = threading.Lock()
        self.live = set()
        self.peak = 0
        self.started = []
        self.retry = None
        self.block = lambda key: None
        for key, value in [('preflight', lambda: 'offline'), ('observe', self.observe)]:
            replacement = patch.object(autobuild, key, value)
            replacement.start()
            self.addCleanup(replacement.stop)

    def host(self, name, count):
        root = self.base/name
        folder = root/'.specs/features'/name
        folder.mkdir(parents=True)
        (root/'.git').mkdir()
        reason = 'Each project approves nine independent authors for order checks.'
        store(root/'.tlc.json', dict(slots=9, max_sessions=count+1, timeout=10, reason=reason))
        for doc in ('plan.md', 'checks.md'):
            shutil.copyfile(SCRIPTS/'fixtures'/doc, folder/doc)
        parts = [dict(module='order', file=f'order{i}.py', role='build' if i else 'test',
                      size='normal', job='Exercise the concrete order contract.', split=reason,
                      ac=list(range(1, 8))) for i in range(count)]
        store(folder/'work.json', dict(contract='Order state and retry truth table.', inputs=[], parts=parts))
        store(folder/'parallel.json', compile_dir(folder))
        host = self.hosts[name] = autobuild.Delivery(root, name)
        return host

    def observe(self, exe, folder, meta, task, timeout, emit, fid):
        name = folder.parent.name
        key = (name, fid)
        with self.lock:
            self.started.append(key)
            pid = len(self.started)
            self.live.add(key)
            self.peak = max(self.peak, len(self.live))
        try:
            start = emit('start', front=fid, pid=pid)
            instance = f'fixture-{pid}'
            emit('id', front=fid, instance=instance)
            self.block(key)
            # Windows can report the same clock tick for a whole fixture turn.
            if autobuild.now() == start:
                time.sleep(0.02)
            if self.retry == key:
                self.retry = None
                emit('process_exit', front=fid, code=1, transient='transport')
                raise autobuild.TransientTurn('transport')
            for path in self.hosts[name].fronts[fid]['writes']:
                (folder/path).write_text('value = 1\n', encoding='utf-8')
            return dict(instance=instance, pid=pid, source='codex-exec', delivery='fixture delivery',
                        start=start, process_end=emit('process_exit', front=fid, code=0),
                        exit_code=0, turn='completed', measurement='observer')
        finally:
            with self.lock:
                self.live.remove(key)

    def test_ninth_ready_front_refills_during_other_delivery(self):
        a, b = self.host('A', 2), self.host('B', 9)
        graph = (b.directory/'parallel.json').read_bytes()
        a.author_slots = b.author_slots = AuthorSlots(9)
        first, together, ninth, finish = [threading.Event() for _ in range(4)]
        done = a.finish

        def accepted(label, fid, **fields):
            done(label, fid, **fields)
            if fid == 'F001':
                first.set()

        a.finish = accepted

        def block(key):
            if key == ('A', 'F002'):
                self.assertTrue(together.wait(8))
            elif key[0] == 'B':
                with self.lock:
                    if sum(k[0] == 'B' for k in self.live) >= 8:
                        together.set()
                if key[1] == 'F009':
                    ninth.set()
                self.assertTrue(finish.wait(8))

        self.block = block
        self.retry = ('B', 'F009')
        with cf.ThreadPoolExecutor(2) as pool:
            one = pool.submit(a.launch)
            self.assertTrue(first.wait(8))
            two = pool.submit(b.launch)
            try:
                self.assertTrue(ninth.wait(8))
            finally:
                finish.set()
            one.result()
            two.result()
        self.assertEqual(self.peak, 9)
        self.assertEqual(b.author_slots.free(), 9)
        self.assertEqual((b.directory/'parallel.json').read_bytes(), graph)
        report = measure(b.directory)
        self.assertEqual(report['attempts'], 10)
        self.assertEqual(report['retries'], ['F009'])
        self.assertEqual(report['allocations'][0]['maximum'], 8)
        self.assertEqual(report['allocations'][1]['ids'], ['F009'])
        self.assertIsNotNone(report['slot_usage'])
        b.apply()
        proof = b.directory/'integration.txt'
        proof.write_text('offline integration', encoding='utf-8')
        b.integrate(proof, 'integrator')
        data = read_json(b.execution)
        self.assertEqual(validate(b.plan, data, b.root), ['missing independent review after integration'])
        rows = [json.loads(line) for line in b.log.read_text(encoding='utf-8').splitlines()]
        rows[0]['shared']['limit'] = 10
        b.log.write_text(''.join(json.dumps(row)+'\n' for row in rows), encoding='utf-8')
        with self.assertRaises(ValueError):
            measure(b.directory)
        data['shared_timeline'] = digest(b.log.read_text(encoding='utf-8').encode('utf-8'))
        store(b.execution, data)
        with self.assertRaises(ValueError):
            measure(b.directory)

    def test_one_global_slot_serializes_fronts_and_survives_prelaunch_failure(self):
        host = self.host('A', 3)
        host.author_slots = AuthorSlots(1)
        single = host.single

        def launch(fid, number):
            if fid == 'F001':
                raise ValueError('source moved before launch')
            return single(fid, number)

        with patch.object(host, 'single', launch), self.assertRaisesRegex(ValueError, 'partial delivery'):
            host.launch()
        report = measure(host.directory, partial=True)
        self.assertEqual(report['allocations'][0]['maximum'], 1)
        self.assertEqual(report['failed_before_start'], ['F001'])
        self.assertEqual(report['deliveries'], 2)
        self.assertEqual(host.author_slots.free(), 1)

    def test_lower_flow_ceiling_is_not_an_external_process(self):
        host = self.host('A', 3)
        host.author_slots = AuthorSlots(1)
        host.launch()
        rows = [json.loads(line) for line in host.log.read_text(encoding='utf-8').splitlines()]
        self.assertEqual(rows[0]['capacity']['external_occupied'], 0)
        self.assertEqual(rows[0]['capacity']['effective'], 1)
        host.apply()
        proof = host.directory/'integration.txt'
        proof.write_text('offline integration', encoding='utf-8')
        host.integrate(proof, 'integrator')
        self.assertEqual(validate(host.plan, read_json(host.execution), host.root, False), [])

    def test_fully_occupied_host_waits_without_starting_a_worker(self):
        a, b = self.host('A', 4), self.host('B', 2)
        a.author_slots = b.author_slots = AuthorSlots(1)
        first, waiting = threading.Event(), threading.Event()
        dispatch = b.dispatch

        def ready(*args):
            result = dispatch(*args)
            if not result[0]['dispatch'] and result[0]['ready']:
                waiting.set()
            return result

        def block(key):
            if key[0] == 'A' and not first.is_set():
                first.set()
                self.assertTrue(waiting.wait(8))

        b.dispatch, self.block = ready, block
        with cf.ThreadPoolExecutor(2) as pool:
            one = pool.submit(a.launch)
            self.assertTrue(first.wait(8))
            two = pool.submit(b.launch)
            one.result(timeout=12)
            two.result(timeout=12)
        self.assertEqual(self.peak, 1)
        self.assertEqual(measure(b.directory)['allocations'][0]['maximum'], 0)
        self.assertLess([key[0] for key in self.started].index('B'), 4)
        self.assertEqual(measure(a.directory)['deliveries'], 4)

    def test_resume_replays_the_original_limit_and_preserves_receipts(self):
        host = self.host('A', 3)
        host.author_slots = AuthorSlots(1)
        host.no_retry.add('F003')
        self.retry = 'A', 'F003'
        with self.assertRaisesRegex(ValueError, 'partial delivery'):
            host.launch()
        landed = {p: p.read_bytes() for p in host.receipts.glob('*.json')}
        self.assertEqual(len(landed), 2)
        fresh = autobuild.Delivery(host.root, 'A')
        fresh.author_slots = AuthorSlots(2)
        fresh.launch(resume=True)
        self.assertEqual(landed, {p: p.read_bytes() for p in landed})
        self.assertEqual(measure(fresh.directory)['attempts'], 4)
        fresh.apply()
        proof = fresh.directory/'integration.txt'
        proof.write_text('offline integration', encoding='utf-8')
        fresh.integrate(proof, 'integrator')
