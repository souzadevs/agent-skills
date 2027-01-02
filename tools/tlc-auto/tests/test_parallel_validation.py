"""Bounded final validation and exact, ordered acceptance across private plans."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from test_pipeline155 import flow, pipeline
import predictive_history as history
import test_parallel_e2e


class Recovery(unittest.TestCase):
    def test_frozen_inventory_and_rejected_review_can_be_retried(self):
        pair = test_parallel_e2e.ParallelFinal()
        self.addCleanup(pair.doCleanups)
        pair.setUp()
        pair.validate()
        f = pair.f
        with self.assertRaisesRegex(ValueError, 'final validation'):
            flow.enqueue(f.root, 'extra', f.work)
        pair.land('order')
        with patch.object(pipeline, 'attach', side_effect=ValueError('invalid report')), \
                self.assertRaisesRegex(ValueError, 'invalid report'):
            pair.land('second', defer=pair.first)
        self.assertFalse((pair.directory/'verification.md').exists())
        receipt = pair.rows()['second']['pipeline']
        self.assertEqual(receipt['status'], 'failed')
        self.assertTrue((pair.private/receipt['attempt']/'technical.md').is_file())
        self.assertEqual(flow.head(f.root), pair.first)
        flow.coordinate(f.root, None, pipeline=f.cfg, final_checks=True, retry_checks='second')
        self.assertEqual(pair.rows()['second']['pipeline']['status'], 'verified')
        pair.land('second', defer=pair.first)
        self.assertEqual(flow.head(f.root), pair.second)


class Window(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name).resolve()
        self.file = self.folder/'pipeline.json'
        self.adapter = self.folder/'adapter.py'
        self.adapter.write_text('', encoding='utf-8')
        self.plans = {k: dict(checkout=str(self.folder/k)) for k in 'abcdef'}
        self.rows = [(k, dict(phase='staged', pipeline=dict(status='programmed'),
                              program=dict(order=i, base=str(i), sha=str(i+1))))
                     for i, k in enumerate(self.plans)]
        cfg = dict.fromkeys(('prepare','technical','tests','regression'), str(self.adapter))
        self.cfg = {k: dict(cfg, owner='owner', validation_resources=['db-'+k]) for k in self.plans}

    def window(self, limit=4, retry=None):
        flow.store(self.file, dict(plans=self.cfg))
        configs = pipeline.profiles(self.file, self.folder/'pivot', self.plans)
        return pipeline.validation_window(self.rows, configs, limit, retry)

    def test_bounded_contiguous_prefix_and_legacy_fallback(self):
        self.assertEqual(self.window(), ['a','b','c','d'])
        self.assertEqual(self.window(2), ['a','b'])
        self.cfg['c']['validation_resources'] = ['DB-A']
        self.assertEqual(self.window(), ['a','b'])
        del self.cfg['b']['validation_resources']
        self.assertEqual(self.window(), ['a'])
        del self.cfg['a']['validation_resources']
        self.assertEqual(self.window(), ['a'])

    def test_private_run_groups_reserve_resources_and_capacity(self):
        policy = self.folder/'groups.json'
        flow.store(policy, dict(workers=2, resources=dict(first=['shared'], second=['worker'])))
        self.cfg['a']['parallel_runs'] = str(policy)
        self.assertEqual(self.window(3), ['a','b'])
        self.cfg['b']['validation_resources'] = ['SHARED']
        self.assertEqual(self.window(), ['a'])

    def test_invalid_declarations_fail_before_start(self):
        for bad in ('db', [], [''], ['db', 'DB'], ['../other'], [False]):
            self.cfg['a']['validation_resources'] = bad
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, 'validation resources'):
                self.window()

    def test_no_bypassing_failed_or_unconfigured_predecessor(self):
        self.rows[0][1]['pipeline']['status'] = 'failed'
        self.assertEqual(self.window(), [])
        self.assertEqual(self.window(retry='a'), ['a','b','c','d'])
        del self.cfg['b']
        self.assertEqual(self.window(retry='a'), ['a'])

    def test_cumulative_regression_required_even_when_last_is_speculative(self):
        self.rows = self.rows[:2]
        del self.cfg['b']['regression']
        with self.assertRaisesRegex(ValueError, 'regression'):
            self.window()

    def test_history_read_modify_write_is_serialized(self):
        pivot = self.folder/'pivot'
        (pivot/'.git').mkdir(parents=True)
        sessions = []
        for k in 'abcd':
            folder = self.folder/k
            folder.mkdir()
            sessions.append(history._Session(folder/'ctx', folder, pivot, k*40, [], {'one'},
                                             {'one':'e'*64}, dict(cold=True, selected=[])))
        original = history._load
        ready = threading.Barrier(4, timeout=5)

        def slow_load(root):
            values = original(root)
            time.sleep(.05)
            return values

        def write(session):
            ready.wait()
            session.finish({'one':True})

        with patch.object(history, '_current'), patch.object(history, '_load', slow_load), \
                ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(write, sessions))
        self.assertEqual({r['revision'] for r in original(pivot)}, {s.sha for s in sessions})
