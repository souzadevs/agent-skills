"""Offline coordinator timing tests with real files and competing writers."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from test_paths import SKILLS
sys.path.insert(0, str(SKILLS/'tlc-implement/scripts'))
import flow_metrics as metrics


class FlowMetrics(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.log = self.root/'.git/tlc-timing.jsonl'
        self.log.parent.mkdir()

    def test_queue_and_run_are_separate_for_retries_and_revisions(self):
        for revision, event, stamp in [
            ('a', 'queued', '11:00:00-01:00'), ('a', 'started', '12:00:03Z'),
            ('b', 'started', '12:00:04Z'), ('a', 'failed', '12:00:04.250Z'),
            ('a', 'started', '12:00:06Z'), ('b', 'stale', '12:00:08Z'),
            ('a', 'passed', '12:00:16Z')
        ]:
            metrics.note(self.root, 'orders', 'review', event, revision*40, at='2026-12-01T'+stamp)
        metrics.note(self.root, 'labels', 'tests', 'started')
        report = metrics.summary(self.root, 'orders')
        self.assertEqual(list(report['plans']), ['orders'])
        self.assertEqual([(r['event'], r['wait_s'], r['run_s']) for r in report['plans']['orders']],
                         [('failed', 3, 1.25), ('stale', None, 4), ('passed', None, 10)])
        json.dumps(report, allow_nan=False)

    def test_incomplete_or_restarted_work_does_not_create_durations(self):
        self.assertEqual(metrics.summary(self.root)['plans'], {})
        self.assertFalse(self.log.exists())
        for event, second in [('passed', 1), ('queued', 2), ('failed', 3), ('started', 4),
                              ('started', 6), ('passed', 7), ('started', 9), ('passed', 8)]:
            metrics.note(self.root, 'A', 'correction', event, at=f'2026-12-01T00:00:0{second}Z')
        rows = metrics.summary(self.root)['plans']['A']
        self.assertEqual([r['run_s'] for r in rows], [None, None, None, 1, None])
        self.assertTrue(all(r['wait_s'] is None for r in rows))

    def test_damaged_lines_do_not_swallow_next_record_or_bridge_unknown_work(self):
        metrics.note(self.root, 'A', 'tests', 'started')
        self.log.write_bytes(self.log.read_bytes().replace(b'\n', b'\r\n') + b'{"at":"\xff')
        metrics.note(self.root, 'A', 'tests', 'passed')
        report = metrics.summary(self.root)
        self.assertEqual(report['ignored_lines'], 1)
        self.assertEqual([r['event'] for r in report['plans']['A']], ['started', 'passed'])
        self.assertIsNone(report['plans']['A'][-1]['run_s'])

    def test_invalid_fields_cannot_record_arbitrary_text(self):
        for field, value in [('plan', '../secret'), ('event', 'text'), ('stage', 'logs'),
                             ('revision', 'token'), ('at', '2026-01-01T10:00:00'),
                             ('at', '2026-01-01T10:00:00+01:90'), ('at', 'invalid')]:
            fields = dict(plan='A', stage='land', event='queued')
            fields[field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                metrics.note(self.root, **fields)
        self.assertFalse(self.log.exists())

    def test_linked_log_is_never_read_or_written(self):
        target = self.root/'outside'
        target.write_bytes(b'private')
        os.link(target, self.log)
        with self.assertRaises(ValueError):
            metrics.note(self.root, 'A', 'technical', 'queued')
        with self.assertRaises(ValueError):
            metrics.summary(self.root)
        self.assertEqual(target.read_bytes(), b'private')

    def test_dangling_symlink_cannot_redirect_timing_data(self):
        target = self.root/'missing'
        try:
            self.log.symlink_to(target)
        except OSError as exc:
            self.skipTest(str(exc))
        with self.assertRaises(ValueError):
            metrics.note(self.root, 'A', 'visual', 'queued')
        self.assertFalse(target.exists())

    def test_thread_and_process_writers_keep_every_record_intact(self):
        def write_group(group):
            subprocess.run([sys.executable, '-B', '-c',
                'from pathlib import Path; from flow_metrics import note; import sys\n'
                'for i in range(20): note(Path(sys.argv[1]), sys.argv[2]+str(i), "prepare", "started")',
                str(self.root), group], cwd=SKILLS/'tlc-implement/scripts', check=True)

        with ThreadPoolExecutor(max_workers=8) as pool:
            writers = [pool.submit(write_group, group) for group in ('A', 'B')]
            list(pool.map(lambda i: metrics.note(self.root, 'C'+str(i), 'land', 'queued'), range(50)))
            for writer in writers:
                writer.result()
        rows = [json.loads(line) for line in self.log.read_bytes().splitlines()]
        self.assertEqual(len(rows), 90)
        self.assertEqual(len({r['plan'] for r in rows}), 90)
        self.assertEqual(set(rows[0]), {'plan', 'stage', 'event', 'revision', 'at'})
