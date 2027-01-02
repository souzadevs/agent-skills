"""Disposable CLI transport doubles. No Codex calls, user shell, or live project."""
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
SCRIPTS = SKILLS / 'tlc-implement/scripts'
sys.path.insert(0, str(SCRIPTS))
import autobuild
import autogate
from compose import store, read_json, compile_dir, checked_path
from measure import measure, peak, recorded_delay, slot_usage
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
        # Windows may timestamp A's exit and B's start at the same clock tick.
        # Measure a real interval after both arrived, even when A started earlier.
        overlap_start = now() if fid == 'F001' else t
        if fid == 'F002':
            self.assertTrue(self.last.wait(5))
        if fid == 'F003':
            self.last.set()
        emit('activity', front=fid)
        for name in self.host.fronts[fid]['writes']:
            (folder/name).write_text('value = 7\n')
        emit('activity', front=fid)
        if overlap_start == now():
            time.sleep(0.02)  # Let the real clock advance before recording a fixture exit.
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

    def test_slot_seconds_include_failed_work_and_exclude_interruption(self):
        def event(second, label, **fields):
            return dict(at=f'2026-01-01T00:00:{second:02d}+00:00', label=label, **fields)
        dispatch = dict(ids=['A'], capacity=dict(shared_budget=3, effective=2))
        rows = [event(0, 'dispatch', **dispatch), event(1, 'start', front='A'),
                event(4, 'process_exit', front='A'), event(5, 'failed', front='A'),
                event(30, 'resume', ids=['A']), event(31, 'dispatch', **dispatch),
                event(32, 'start', front='A'), event(34, 'process_exit', front='A'),
                event(35, 'accepted', front='A')]
        self.assertEqual(slot_usage(rows), dict(effective_slot_s=18, reserved_slot_s=9,
                                                process_s=5, unreserved_slot_s=9))
        self.assertIsNone(slot_usage(rows[:-2] + rows[-1:]))
        self.assertIsNone(slot_usage([event(0, 'dispatch', ids=[], capacity=dict(shared_budget=1))]))

    def test_refill_and_receive_real_file(self):
        check = self.handoff()
        self.host.launch(check)
        self.assertEqual({'model.py'},set(self.observed['F003']))
        self.assertEqual({},self.observed['F002'])
        replay = measure(self.d)
        self.assertEqual(2, replay['metrics']['all']['sessions']['count'])
        self.assertEqual(replay['decisions'], len(replay['allocations']))
        self.assertEqual(sum(row['maximum'] for row in replay['allocations']), 3)
        refill, = [row for row in replay['allocations'] if 'F003' in row['ids']]
        self.assertEqual(refill['running'], 1)
        self.assertGreaterEqual(refill['release_to_decision_s']['F001'], 0)
        self.assertFalse((self.root/'model.py').exists())
        self.host.apply()
        self.assertEqual((self.root/'model.py').read_text(), 'value = 7\n')

    def test_stopped_before_launch_keeps_reservations_without_inventing_process_time(self):
        with patch.object(self.host, 'single', side_effect=ValueError('changed input')):
            with self.assertRaisesRegex(ValueError, 'partial delivery'):
                self.host.launch()
        report = measure(self.d, partial=True)
        self.assertEqual(sorted(report['failed_before_start']), sorted(self.host.fronts))
        self.assertEqual(report['attempts'], 0)
        self.assertIsNone(report['elapsed'])
        self.assertIsNone(recorded_delay(self.d, report))
        with self.assertRaisesRegex(ValueError, 'incomplete'):
            measure(self.d)

    def test_mixed_prelaunch_failure_keeps_successful_receipts(self):
        launch = self.host.single
        def start(fid, number):
            if fid == 'F003':
                self.last.set()
                raise ValueError('changed input')
            return launch(fid, number)
        with patch.object(self.host, 'single', start), self.assertRaisesRegex(ValueError, 'partial delivery'):
            self.host.launch()
        report = measure(self.d, partial=True)
        self.assertEqual(report['failed_before_start'], ['F003'])
        self.assertEqual(report['deliveries'], 2)
        self.assertIsNone(recorded_delay(self.d, report))

    def test_recorded_delay_requires_matching_accepted_receipts(self):
        data = self.integrated()
        report = measure(self.d)
        self.assertGreaterEqual(recorded_delay(self.d, report), 0)
        data['runs'][0]['instance'] = 'another run'
        store(self.host.execution, data)
        self.assertIsNone(recorded_delay(self.d, report))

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
            started = emit('start', front=job, pid=771)
            emit('id', front=job, instance='interrupted')
            if started == now():
                time.sleep(0.02)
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

    def test_worker_symlink_rejected(self):
        private = self.root/'worker'
        private.mkdir()
        try:
            (private/'link').symlink_to(self.d/'checks.md')
        except OSError as exc:
            if getattr(exc, 'winerror', None) == 1314:
                self.skipTest('Windows user lacks the privilege to create a symbolic link')
            raise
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
