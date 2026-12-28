"""Disposable CLI transport doubles. No Codex calls, user shell, or live project."""
import json
from pathlib import Path
import shutil
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

from test_paths import SKILLS
SCRIPTS = SKILLS / 'tlc-implement/scripts'
sys.path.insert(0, str(SCRIPTS))
import autobuild
import autogate
from compose import store, read_json, compile_dir, checked_path
from measure import measure, peak
from tlc_session import inspect_files, now, snapshot


class Runtime(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        (self.root/'.git').mkdir()
        self.d = self.root/'.specs/features/order'
        self.d.mkdir(parents=True)
        self.reason = 'This controlled fixture permits only two simultaneous isolated workers.'
        store(self.root/'.tlc.json', dict(slots=2, reason=self.reason, timeout=12, max_sessions=5))
        for doc in ('plan.md','checks.md'):
            shutil.copyfile(SCRIPTS/'fixtures'/doc, self.d/doc)
        self.parts = [dict(module='order', file=name+'.py', role=role, size='normal',
                           job='Exercise the concrete order contract.', split=self.reason, ac=list(range(1,8)))
                      for name, role in [('model','build'), ('test_model','test'), ('hooks','build')]]
        self.inv = dict(contract='Order state and retry truth table.', inputs=[], parts=self.parts)
        self.compose()
        self.started = []
        self.observed = {}
        self.first = threading.Barrier(2, timeout=4)
        self.last = threading.Event()
        self.addCleanup(self.last.set)
        for key, value in [('preflight',lambda:'offline'),('observe',self.double)]:
            substitute = patch.object(autobuild, key, value)
            substitute.start()
            self.addCleanup(substitute.stop)

    def compose(self):
        store(self.d/'work.json', self.inv)
        self.mapping = compile_dir(self.d)
        store(self.d/'parallel.json', self.mapping)
        self.host = autobuild.Delivery(self.root,'order')

    def double(self, exe, folder, meta, task, timeout, emit, fid):
        # Block B until C actually starts. A batch barrier would time out.
        self.started.append(fid)
        self.observed[fid] = snapshot(folder)
        pid = int(fid[1:])
        t = emit('start', front=fid, pid=pid)
        emit('id', front=fid, instance='fixture-'+fid)
        if fid in ['F001','F002']:
            self.first.wait()
        if fid == 'F002':
            self.assertTrue(self.last.wait(5))
        if fid == 'F003':
            self.last.set()
        emit('activity', front=fid)
        for name in self.host.fronts[fid]['writes']:
            (folder/name).write_text('value = 7\n')
        emit('activity', front=fid)
        return dict(instance='fixture-'+fid, pid=pid, source='codex-exec', delivery='controlled fixture',
                    start=t, process_end=emit('process_exit', front=fid, code=0),
                    exit_code=0, turn='completed', measurement='observer')

    def handoff(self, failing=False):
        self.parts[2]['needs'] = {'model.py':'Generated model members are unknown before the model is built.'}
        self.compose()
        check = self.root/'local_gate.py'
        check.write_text("import sys\nprint('fixture acceptance')\n" +
                         ("sys.exit(sys.argv[1] == 'F001')\n" if failing else ''))
        return check

    def integrated(self):
        self.host.launch()
        self.host.apply()
        proof = self.d/'fixture.txt'
        proof.write_text('simulated integration test')
        self.host.integrate(proof, 'integrator')
        return read_json(self.host.execution)

    def test_refill_and_receive_real_file(self):
        check = self.handoff()
        self.host.launch(check)
        self.assertEqual({'model.py'},set(self.observed['F003']))
        self.assertEqual({},self.observed['F002'])
        self.assertEqual(2, measure(self.d)['metrics']['all']['sessions']['count'])
        self.assertFalse((self.root/'model.py').exists())
        self.host.apply()
        self.assertEqual((self.root/'model.py').read_text(), 'value = 7\n')

    def test_ambiguous_release_refused(self):
        self.handoff()
        with self.assertRaisesRegex(ValueError,'contract check'):
            self.host.launch()
        self.assertFalse(self.started)

    def test_gate_failure_blocks_consumer(self):
        hook = self.handoff(True)
        self.last.set()
        with self.assertRaisesRegex(ValueError,'partial delivery'):
            self.host.launch(hook)
        self.assertNotIn('F003', self.started)
        self.assertEqual(['F003'], read_json(self.host.execution)['blocked'])
        with self.assertRaisesRegex(ValueError,'incomplete queue'):
            self.host.apply()

    def test_missing_request_blocks_dispatch(self):
        f = self.d/'plan.md'
        f.write_text(f.read_text().replace('**Approved**','**Draft**'))
        with self.assertRaisesRegex(ValueError,'Approved'):
            self.host.launch()
        self.assertFalse(self.started)

    def test_request_runs_directly_with_crlf_and_project_local_paths(self):
        f = self.d/'plan.md'
        lines = f.read_text(encoding='utf-8').splitlines()
        lines[2] = '**Request**: Implementar os testes locais da integração de cobrança.'
        f.write_bytes(('\r\n'.join(lines) + '\r\n').encode('utf-8'))
        paths = []
        def observe(exe, folder, *args):
            paths.append(folder)
            return self.double(exe, folder, *args)
        with patch.object(autobuild, 'observe', observe):
            data = self.integrated()
        self.assertEqual(3, len(data['runs']))
        self.assertTrue(all(p.parent == self.root and not p.exists() for p in paths))
        tip = json.loads(self.host.log.read_text(encoding='utf-8').splitlines()[0])['advice']
        self.assertEqual((2, 3), (tip['current_ceiling'], tip['trial_ceiling']))

    def interrupt(self, fid='F003', reason='transport'):
        hits = []
        def first(exe, folder, meta, task, timeout, emit, job):
            if job != fid or hits:
                return self.double(exe, folder, meta, task, timeout, emit, job)
            hits.append(job)
            if job == 'F003':
                self.last.set()
            emit('start', front=job, pid=771)
            emit('id', front=job, instance='interrupted')
            emit('process_exit', front=job, code=1, transient=reason)
            raise autobuild.TransientTurn(reason)
        return patch.object(autobuild, 'observe', first)

    def test_retry_consumes_one_session_and_keeps_dependents(self):
        hook = self.handoff()
        with self.interrupt('F001'):
            self.host.launch(hook)
        result = measure(self.d)
        self.assertEqual(['F001'], result['retries'])
        self.assertEqual(4, result['attempts'])
        self.assertEqual({'model.py'},set(self.observed['F003']))
        self.host.apply()

    def test_no_retry_without_spare_budget(self):
        policy = read_json(self.root/'.tlc.json')
        store(self.root/'.tlc.json', dict(policy, max_sessions=3))
        self.compose()
        with self.interrupt(), self.assertRaisesRegex(ValueError,'partial delivery'):
            self.host.launch()
        self.assertEqual(3, measure(self.d, partial=True)['attempts'])
        with self.assertRaisesRegex(ValueError,'session budget'):
            self.host.launch(resume=True)

    def test_resume_threshold_preserves_siblings_and_binds_evidence(self):
        # Replay a stopped run from the host before automatic retry was enabled.
        self.host.no_retry.add('F003')
        with self.interrupt(reason='local_io'), self.assertRaisesRegex(ValueError,'partial delivery'):
            self.host.launch()
        before = {p: p.read_bytes() for p in self.host.receipts.glob('*.json')}
        self.assertEqual(2, len(before))
        self.started.clear()
        self.host = autobuild.Delivery(self.root, 'order')
        self.host.launch(resume=True)
        self.assertEqual(['F003'], self.started)
        self.assertEqual(before, {p: p.read_bytes() for p in before})
        self.assertEqual(4, measure(self.d)['attempts'])
        self.host.apply()
        path = self.d/'integration.txt'
        path.write_text('confirmed recovery', encoding='utf-8')
        self.host.integrate(path, 'fixture-owner')
        data = read_json(self.host.execution)
        self.assertEqual(['F003'], list(data['recoveries']))
        data['recoveries'] = {}
        self.assertTrue(autogate.verify_receipts(self.d,self.root,self.mapping,data))

    def test_recovery_rejects_changed_staged_files(self):
        self.host.no_retry.add('F003')
        with self.interrupt(), self.assertRaisesRegex(ValueError,'partial delivery'):
            self.host.launch()
        (self.host.private/'staged'/'model.py').write_text('changed=1')
        with self.assertRaisesRegex(ValueError, 'changed staged'):
            self.host.launch(resume=True)

    def test_transport_recovery_never_retries_quota_or_auth(self):
        from tlc_session import retry_reason, local_io_failure
        for message in ['quota unavailable 503', '429 rate limit', 'denied 502', 'auth failed 503', 'bad output']:
            self.assertIsNone(retry_reason(message))
        self.assertTrue(local_io_failure('BLOCKED: Failed to create stream fd: Operation not permitted'))
        self.assertFalse(local_io_failure('BLOCKED: permission denied'))
        self.assertEqual('transport',retry_reason('service temporarily unavailable'))

    def test_missing_ac_in_checks(self):
        f = self.d/'checks.md'
        f.write_text(f.read_text().replace('AC 7','AC 6'))
        with self.assertRaisesRegex(ValueError,'missing check'):
            self.host.launch()

    def test_refuse_changed_scope_before_dispatch(self):
        p = self.d/'work.json'
        p.write_text(p.read_text().replace('hooks.py','other.py'))
        with self.assertRaisesRegex(ValueError,'Recompose'):
            self.host.launch()

    def test_drift_protects_existing_sources(self):
        (self.root/'hooks.py').write_text('x = 1\n')
        self.host.launch()
        (self.root/'hooks.py').write_text('x = 2\n')
        with self.assertRaisesRegex(ValueError,'moved'):
            self.host.apply()
        self.assertFalse((self.root/'model.py').is_file())
        self.assertEqual('x = 2\n',(self.root/'hooks.py').read_text())

    def test_staging_hash_and_double_start(self):
        self.host.launch()
        with self.assertRaisesRegex(ValueError,'already has a run'):
            self.host.launch()
        (self.host.private/'staged'/'hooks.py').write_text('x=90')
        with self.assertRaisesRegex(ValueError,'staged'):
            self.host.apply()
        self.assertFalse((self.root/'model.py').is_file())

    def test_integration_binds_receipts(self):
        data = self.integrated()
        self.assertEqual([],autogate.verify_receipts(self.d,self.root,self.mapping,data))
        data['runs'][0]['files'] = {}
        self.assertTrue(autogate.verify_receipts(self.d,self.root,self.mapping,data))

    def test_edited_timeline_rejected(self):
        data = self.integrated()
        p = self.host.log
        p.write_text(p.read_text().replace('"ids": ["F003"]','"ids": []'))
        self.assertTrue(autogate.verify_receipts(self.d,self.root,self.mapping,data))

    def test_edited_integrated_source_rejected(self):
        data = self.integrated()
        (self.root/'model.py').write_text('value = 10')
        self.assertTrue(autogate.verify_receipts(self.d,self.root,self.mapping,data))

    def test_proof_and_claim_frozen(self):
        data = self.integrated()
        p = self.d/'checks.md'
        p.write_text(p.read_text().replace('suspended_to_active','fake_test'))
        self.assertTrue(autogate.verify_receipts(self.d,self.root,self.mapping,data))

    def test_unrelated_outputs_and_syntax(self):
        private = self.root/'worker'
        private.mkdir()
        f = {'writes':['demo.py']}
        (private/'demo.py').write_text('broken(')
        with self.assertRaises(SyntaxError):
            inspect_files(private,{},f)
        (private/'other').write_text('out of scope')
        with self.assertRaisesRegex(ValueError,'wrong output'):
            inspect_files(private,{},f)
        (private/'link').symlink_to(self.d/'checks.md')
        with self.assertRaisesRegex(ValueError,'link'):
            snapshot(private)

    def test_restricted_paths(self):
        for n in ['.git/config','a/.env','../b','a/../b','/etc/passwd','x\\y','x/','x/key.pem','x/AGENTS.md','c:/a']:
            with self.subTest(name=n), self.assertRaises(ValueError):
                checked_path(n)

    def test_peak_does_not_double_count_touching_runs(self):
        spans = [('A','2026-01-01T00:00:01Z','2026-01-01T00:00:03Z'),
                 ('B','2026-01-01T00:00:03Z','2026-01-01T00:00:07Z')]
        self.assertEqual(1,peak(spans)['count'])
        self.assertEqual(6.0,peak(spans)['seconds'])
