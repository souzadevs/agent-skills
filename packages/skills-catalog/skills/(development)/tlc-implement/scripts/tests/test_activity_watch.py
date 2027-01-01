"""Synthetic CLI processes: inactivity must never cancel a live author."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import tlc_session


CLI = r'''
import json, subprocess, sys, time
scenario = sys.stdin.read()
def event(kind, **data):
    print(json.dumps(dict(type=kind, **data)), flush=True)
event('thread.started', thread_id='synthetic-author')
if scenario == 'active':
    for _ in range(12):
        event('item.updated', item={'type': 'reasoning'})
        time.sleep(.04)
elif scenario == 'command':
    event('item.started', item={'type': 'command_execution', 'id': 'command'})
    subprocess.run([sys.executable, '-c', 'import time; time.sleep(.45)'], check=True)
    event('item.completed', item={'type': 'command_execution', 'id': 'command', 'exit_code': 0})
elif scenario == 'silent':
    time.sleep(.45)
elif scenario == 'renew':
    time.sleep(.45)
    event('item.updated', item={'type': 'reasoning'})
    time.sleep(.45)
elif scenario == 'cancel':
    event('item.started', item={'type': 'command_execution', 'id': 'command'})
    time.sleep(30)
elif scenario in ('failure', 'transport'):
    message = 'stream disconnected' if scenario == 'transport' else 'invalid request'
    event('turn.failed', error={'message': message})
    sys.exit(7)
event('item.completed', item={'type': 'agent_message', 'text': 'DELIVERED synthetic fixture checked'})
event('turn.completed', usage={'input_tokens': 1})
'''


class ActivityWatchTests(unittest.TestCase):
    def run_cli(self, scenario, cancel=False, windows_cancel=False):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            cli = root / 'cli.py'
            cli.write_text(CLI, encoding='utf-8')
            meta = root / 'meta'
            meta.mkdir()
            rows, processes = [], []
            popen = subprocess.Popen

            def start(*args, **kwargs):
                proc = popen([sys.executable, '-u', str(cli)], **kwargs)
                processes.append(proc)
                return proc

            def emit(kind, **data):
                rows.append(dict(kind=kind, **data))
                if cancel and kind == 'activity':
                    raise KeyboardInterrupt('explicit coordinator cancellation')
                return str(len(rows))

            environment = SimpleNamespace(name='nt' if windows_cancel else os.name,
                                          environ=os.environ, killpg=os.killpg if hasattr(os, 'killpg') else None)
            began = time.monotonic()
            with patch.object(tlc_session.subprocess, 'Popen', side_effect=start), \
                    patch.object(tlc_session, 'os', environment):
                try:
                    result = tlc_session.observe('fixture-cli', root, meta, scenario,
                                                 .2, emit, 'Fixture')
                    failure = None
                except (ValueError, tlc_session.TransientTurn, KeyboardInterrupt) as exc:
                    result, failure = None, exc
            self.assertTrue(processes)
            self.assertIsNotNone(processes[0].poll(), 'observer left the CLI running')
            notices = meta / 'silence.jsonl'
            warnings = [json.loads(line) for line in notices.read_text().splitlines()] if notices.exists() else []
            return result, failure, rows, warnings, time.monotonic() - began

    def assert_delivered(self, outcome):
        result, failure, rows, _, _ = outcome
        self.assertIsNone(failure)
        self.assertEqual(result['turn'], 'completed')
        self.assertEqual(rows[-1], dict(kind='process_exit', front='Fixture', code=0, transient=None))
        self.assertFalse(any(row['kind'] not in ('start', 'id', 'activity', 'process_exit') for row in rows))

    def test_activity_renews_deadline_beyond_original_limit(self):
        outcome = self.run_cli('active')
        self.assert_delivered(outcome)
        self.assertGreater(outcome[4], .4)
        self.assertEqual(outcome[3], [])

    def test_silent_long_command_is_not_cancelled(self):
        outcome = self.run_cli('command')
        self.assert_delivered(outcome)
        self.assertEqual(len(outcome[3]), 1)
        self.assertGreaterEqual(outcome[3][0]['silent_seconds'], .2)
        self.assertEqual([row.get('status') for row in outcome[2] if row['kind'] == 'activity'],
                         ['item.started', 'item.completed'])

    def test_silent_reasoning_is_not_cancelled(self):
        outcome = self.run_cli('silent')
        self.assert_delivered(outcome)
        self.assertEqual(len(outcome[3]), 1)

    def test_warning_rearms_only_after_new_activity(self):
        outcome = self.run_cli('renew')
        self.assert_delivered(outcome)
        self.assertEqual(len(outcome[3]), 2)

    def test_normal_exit(self):
        outcome = self.run_cli('normal')
        self.assert_delivered(outcome)
        self.assertEqual(outcome[3], [])

    def test_real_failure_stays_failed(self):
        result, failure, rows, warnings, _ = self.run_cli('failure')
        self.assertIsNone(result)
        self.assertIsInstance(failure, ValueError)
        self.assertNotIsInstance(failure, tlc_session.TransientTurn)
        self.assertEqual(rows[-1], dict(kind='process_exit', front='Fixture', code=7, transient=None))
        self.assertEqual(warnings, [])

    def test_real_transport_failure_stays_retryable(self):
        result, failure, rows, _, _ = self.run_cli('transport')
        self.assertIsNone(result)
        self.assertIsInstance(failure, tlc_session.TransientTurn)
        self.assertEqual(str(failure), 'transport')
        self.assertEqual(rows[-1]['code'], 7)

    def test_explicit_cancel_still_terminates_process(self):
        for windows in (False, True):
            with self.subTest(windows=windows):
                result, failure, _, _, elapsed = self.run_cli('cancel', cancel=True, windows_cancel=windows)
                self.assertIsNone(result)
                self.assertIsInstance(failure, KeyboardInterrupt)
                self.assertLess(elapsed, 5)


if __name__ == '__main__':
    unittest.main()
