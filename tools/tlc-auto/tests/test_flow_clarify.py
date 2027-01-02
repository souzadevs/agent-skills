"""Offline recovery of an explicit contract question, preserving accepted work."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

import test_runtime
import autobuild
import flow
from compose import read_json, store
from measure import measure
from tlc_session import now


class Clarification(unittest.TestCase):
    def setUp(self):
        fixture = self.fixture = test_runtime.Runtime()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        self.note = fixture.root/'example.md'
        self.text = 'Example: retrying order café with the original delivery ID returns 200 and creates no records.'
        self.note.write_bytes(self.text.encode('utf-8'))

        def blocked(exe, folder, meta, task, timeout, emit, fid):
            if fid != 'F003':
                return fixture.double(exe, folder, meta, task, timeout, emit, fid)
            fixture.last.set()
            start = emit('start', front=fid, pid=771)
            emit('id', front=fid, instance='blocked-author')
            event = dict(type='item.completed', item=dict(type='agent_message',
                         text='BLOCKED missing contract example'))
            (meta/'events.jsonl').write_text(json.dumps(event)+'\n', encoding='utf-8')
            if start == now():
                time.sleep(0.02)
            emit('process_exit', front=fid, code=0, transient=None)
            raise ValueError('F003: no explicit delivery. See private events')

        with patch.object(autobuild, 'observe', blocked), self.assertRaisesRegex(ValueError, 'partial delivery'):
            fixture.host.launch()
        data = read_json(fixture.host.execution)
        self.assertEqual(set(data['failed']), {'F003'})
        self.assertEqual({r['front'] for r in data['runs']}, {'F001', 'F002'})
        fixture.started.clear()

    def test_only_the_blocked_author_receives_the_example_after_plain_retry_is_refused(self):
        fixture = self.fixture
        before = {p: p.read_bytes() for p in fixture.host.receipts.glob('*.json')}
        self.assertEqual(len(before), 2)
        frozen = read_json(fixture.host.execution)['frozen']
        with self.assertRaises(ValueError):
            autobuild.Delivery(fixture.root, 'order').launch(resume=True)
        self.assertFalse(fixture.started)
        prompts = {}

        def observe(exe, folder, meta, task, timeout, emit, fid):
            prompts[fid] = task
            return fixture.double(exe, folder, meta, task, timeout, emit, fid)

        host = autobuild.Delivery(fixture.root, 'order')
        host.clarification = ('F003', self.note)
        with patch.object(autobuild, 'observe', observe):
            host.launch(resume=True)
        self.assertEqual(fixture.started, ['F003'])
        self.assertIn(self.text, prompts['F003'])
        self.assertEqual(before, {p: p.read_bytes() for p in before})
        data = read_json(host.execution)
        self.assertEqual(data['frozen'], frozen)
        report = measure(fixture.d)
        self.assertEqual((report['attempts'], report['deliveries']), (4, 3))
        self.assertEqual(report['recoveries'], data['recoveries'])
        self.assertEqual(report['recoveries']['F003']['clarification_sha256'],
                         hashlib.sha256(self.note.read_bytes()).hexdigest())

    def test_clarification_cannot_reopen_an_accepted_front(self):
        fixture = self.fixture
        host = autobuild.Delivery(fixture.root, 'order')
        host.clarification = ('F001', self.note)
        before = host.execution.read_bytes()
        with self.assertRaises(ValueError):
            host.launch(resume=True)
        self.assertFalse(fixture.started)
        self.assertEqual(before, host.execution.read_bytes())

    def test_coordinator_preserves_ledger_and_retries_only_one_front(self):
        work = self.fixture.root
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        pivot = Path(tmp.name).resolve()/'pivot'
        def git(*args):
            subprocess.run(['git', '-c', 'user.name=Fixture', '-c', 'user.email=test@example.invalid',
                            '-c', 'commit.gpgsign=false', '-c', 'core.hooksPath=.git/disabled', *args],
                           cwd=work, check=True)
        git('init', '-q', '-b', 'develop-mix')
        git('add', '.tlc.json', 'example.md')
        git('commit', '-qm', 'fixture')
        git('clone', '-q', str(work), str(pivot))
        spec = dict(repository='org/project', slots=2, max_pending=3, open=False,
                    plans={'order':dict(checkout=str(work), needs=[])})
        store(pivot/'.git/tlc-flow.json', spec)
        path = pivot/'.git/tlc-flow-state.json'
        row = dict(contract=spec['plans']['order'], phase='partial', repository='org/project',
                   graph=read_json(self.fixture.host.execution)['frozen']['graph'], base=flow.head(work))
        store(path, {'order':row})
        with patch.object(Path, 'cwd', return_value=pivot):
            for fid, status in [('F001', 2), ('F003', 1)]:
                with patch.object(sys, 'argv', ['flow.py','--run','--retry','order','--clarify',fid,str(self.note)]):
                    self.assertEqual(flow.main(), status)
                if status == 2:
                    self.assertEqual(read_json(path), {'order':row})
        self.assertEqual(self.fixture.started, ['F003'])
        final = read_json(path)['order']
        self.assertEqual(final['phase'], 'staged')
        self.assertEqual(final['interruptions'], [row])
        self.assertEqual(final['clarification']['sha256'], hashlib.sha256(self.note.read_bytes()).hexdigest())
        self.assertEqual((self.fixture.host.private/'clarification.md').read_bytes(), self.note.read_bytes())
