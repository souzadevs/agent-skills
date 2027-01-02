"""Acceptance tests against temporary private checkouts, never a live queue."""
import argparse
from contextlib import redirect_stderr
import io
import os
from pathlib import Path
import re
import sys
import unittest
from unittest.mock import patch

import test_pipeline155 as sample
import test_flow_window
from compose import read_json

flow, pipeline = sample.flow, sample.pipeline


class CodeFirst(unittest.TestCase):
    def setUp(self):
        f = self.f = sample.Pipeline()
        self.addCleanup(f.doCleanups)
        f.setUp()
        f.adapter('regression', "print('cumulative regression and E2E')")
        f.adapter('unit', """
assert Path('model.py').read_text().strip() == 'value = 7'
print('focused check ok')
""")

    def run_stage(self, **kw):
        f = self.f
        self.assertEqual(flow.coordinate(f.root, None, pipeline=f.cfg, **kw), 1)
        return flow.ledger(f.root, f.spec)[1]['order']

    def cli(self, *args, expected=1):
        previous = Path.cwd()
        errors = io.StringIO()
        try:
            os.chdir(self.f.root)
            with patch.object(sys, 'argv', ['flow.py', *args]), redirect_stderr(errors):
                try:
                    code = flow.main()
                except SystemExit as exc:
                    code = exc.code
        finally:
            os.chdir(previous)
        self.assertEqual(code, expected, errors.getvalue())
        return errors.getvalue()

    def test_default_cli_preserves_private_work_until_final_checks(self):
        f = self.f
        args = ('--run', '--pipeline', str(f.cfg))
        with patch.object(pipeline, '_prove', side_effect=AssertionError('premature proof')):
            self.cli(*args)
        row = flow.ledger(f.root, f.spec)[1]['order']
        self.assertEqual(row['pipeline']['status'], 'programmed')
        self.assertTrue((f.private/'unit').exists())
        self.assertFalse((f.private/'tests').exists())
        self.assertEqual(flow.head(f.root), f.base)
        self.cli(*args, '--code-first')
        self.assertIn('parked work', self.cli(*args, '--incremental', expected=2))
        self.assertEqual(flow.ledger(f.root, f.spec)[1]['order'], row)
        with patch.object(pipeline, '_prove', side_effect=f.proof):
            self.cli(*args, '--final-checks', '--auto-land')
        self.assertEqual(flow.head(f.root), row['program']['sha'])
        self.assertTrue((f.private/'regression').exists())

    def test_default_api_uses_units_without_auto_landing(self):
        self.assertEqual(self.run_stage()['pipeline']['status'], 'programmed')

    def test_default_keeps_prior_incremental_review_intact(self):
        f = self.f
        with patch.object(pipeline, '_prove', side_effect=f.proof):
            previous = self.run_stage(code_first=False)
        self.assertEqual(previous['pipeline']['status'], 'verified')
        ledger = f.root/'.git/tlc-flow-state.json'
        original = ledger.read_bytes()
        self.assertIn('--incremental', self.cli('--run', '--pipeline', str(f.cfg), expected=2))
        self.assertEqual(ledger.read_bytes(), original)
        self.cli('--run', '--incremental', '--pipeline', str(f.cfg), '--auto-land')
        self.assertEqual(flow.ledger(f.root, f.spec)[1]['order']['phase'], 'landed')

    def test_default_never_falls_back_to_incremental(self):
        f = self.f
        args = ('--run', '--pipeline', str(f.cfg))
        self.cli(*args, '--auto-land', expected=2)
        del f.profile['unit']
        flow.store(f.cfg, dict(plans=dict(order=f.profile)))
        self.assertIn('unit', self.cli(*args, expected=2))
        self.assertFalse((f.private/'prepare').exists())
        with patch.object(pipeline, '_prove', side_effect=f.proof):
            self.cli(*args, '--incremental', '--auto-land')
        self.assertTrue((f.private/'tests').exists())
        self.assertTrue((f.private/'technical').exists())
        self.assertFalse((f.private/'unit').exists())
        self.assertEqual(flow.ledger(f.root, f.spec)[1]['order']['phase'], 'landed')

    def test_incremental_requires_a_pipeline_and_excludes_other_phases(self):
        self.assertIn('--pipeline', self.cli('--run', '--incremental', expected=2))
        for phase in ('--code-first', '--final-checks'):
            error = self.cli('--run', '--pipeline', str(self.f.cfg), phase, '--incremental', expected=2)
            self.assertIn('not allowed', error)

    def test_program_first_no_integration_and_final_only_on_exact_sha(self):
        f = self.f
        with patch.object(pipeline, '_prove', side_effect=AssertionError('heavy before final')):
            row = self.run_stage(code_first=True)
            self.assertEqual(row['pipeline']['status'], 'programmed', row)
            self.assertEqual(row['phase'], 'staged')
            self.assertEqual(row['program']['sha'], flow.head(f.work))
            self.assertEqual(flow.head(f.root), f.base)
            self.assertTrue((f.private/'unit').exists())
            self.assertFalse((f.private/'tests').exists())
            self.assertFalse((f.private/'technical').exists())
            self.assertFalse((f.private/'regression').exists())
            self.assertFalse((f.d/'proofs.md').exists())
            self.assertEqual(row, self.run_stage(code_first=True))
            with self.assertRaises(ValueError):
                flow.finish(f.root, argparse.Namespace(land='order', confirm=None, replace_failed=None))
        with patch.object(pipeline, '_prove', side_effect=f.proof) as prove:
            validated = self.run_stage(final_checks=True, auto_land=True)
            self.assertEqual(validated['phase'], 'landed', validated)
            self.assertEqual(validated['sha'], row['program']['sha'])
            self.assertTrue((f.private/'tests').exists())
            self.assertTrue((f.private/'technical').exists())
            self.assertTrue((f.private/'visual').exists())
            self.assertTrue((f.private/'regression').exists())
            prove.assert_called_once()

    def test_unit_failure_holds_and_can_retry_without_authorship(self):
        f = self.f
        f.adapter('unit', "raise SystemExit(1)")
        row = self.run_stage(code_first=True)
        self.assertEqual(row['pipeline']['status'], 'failed')
        self.assertNotIn('program', row)
        self.assertFalse((f.private/'tests').exists())
        with self.assertRaises(ValueError):
            self.run_stage(final_checks=True)
        f.adapter('unit', "print('passed')")
        with patch.object(flow, 'launch', side_effect=AssertionError('extra author')):
            row = self.run_stage(code_first=True, retry_checks='order')
        self.assertEqual(row['pipeline']['status'], 'programmed', row)

    def test_programmed_does_not_block_a_relevant_successor_or_masquerade_as_landed(self):
        def job(needs):
            return dict(needs=set(needs), writes={'shared.py'}, inputs=set(), cost=1)
        jobs = dict(a=job([]), b=job(['a']))
        state = {'a':dict(phase='staged', pipeline=dict(status='programmed'),program=dict(sha='x'))}
        self.assertEqual(flow.select(jobs,state,1,1)[0], [])
        self.assertEqual(flow.select(jobs,state,1,1,code_first=True)[0], ['b'])
        state['a']['pipeline']['status']='failed'
        self.assertEqual(flow.select(jobs,state,1,1,code_first=True)[0], [])

    def test_final_requires_closed_complete_scope_and_blocks_revision_drift(self):
        f = self.f
        row = self.run_stage(code_first=True)
        flow.store(f.root/'.git/tlc-flow.json', dict(f.spec, open=True))
        with self.assertRaises(ValueError):
            self.run_stage(final_checks=True)
        flow.store(f.root/'.git/tlc-flow.json', f.spec)
        (f.work/'model.py').write_text('unreviewed\n', encoding='utf-8')
        with self.assertRaises(ValueError):
            self.run_stage(final_checks=True)
        self.assertFalse((f.private/'tests').exists())
        self.assertEqual(flow.head(f.root), f.base)

    def test_programming_rejects_landing_and_no_quick_profile(self):
        with self.assertRaises(ValueError):
            self.run_stage(code_first=True, auto_land=True)
        del self.f.profile['unit']
        flow.store(self.f.cfg,dict(plans=dict(order=self.f.profile)))
        with self.assertRaises(ValueError):
            self.run_stage(code_first=True)

    def test_early_profile_needs_no_expensive_adapter_or_test_infrastructure(self):
        f = self.f
        early = {k:f.profile[k] for k in ('prepare', 'unit', 'owner')}
        flow.store(f.cfg,dict(plans=dict(order=early)))
        self.assertEqual(self.run_stage(code_first=True)['pipeline']['status'], 'programmed')
        with self.assertRaises(ValueError):
            self.run_stage(final_checks=True)

    def test_full_proof_runner_records_prediction_only_in_final_phase(self):
        f = self.f
        checks = f.d/'checks.md'
        raw = checks.read_text(encoding='utf-8')
        script = f.private/'exercise.py'
        markers = re.findall(r'^Proof: run billing \| (.*)$',raw,re.M)
        script.write_text('print('+repr('\n'.join(markers))+')\n', encoding='utf-8')
        command = f'"{Path(sys.executable).as_posix()}" -B "{script.as_posix()}"'
        checks.write_text(re.sub(r'`bin/[^\n`]+`',lambda m: '`'+command+
                                 (' build' if 'rubocop' in m[0] else '')+'`',raw),encoding='utf-8')
        f.profile['critical'] = ['billing']
        flow.store(f.cfg, dict(plans=dict(order=f.profile)))
        self.run_stage(code_first=True)
        history = f.root/'.git/tlc-predictive.json'
        self.assertFalse(history.exists())
        row = self.run_stage(final_checks=True)
        self.assertEqual(row['pipeline']['status'],'verified',row)
        self.assertEqual(read_json(history)[0]['revision'],row['program']['sha'])
        self.assertTrue(all(read_json(history)[0]['results'].values()))
        self.assertEqual(flow.head(f.root), f.base)
        self.assertTrue((f.d/'verification.md').exists())

    def test_private_tip_reaches_next_checkout_without_publishing(self):
        f = self.f
        a = self.run_stage(code_first=True)
        w = test_flow_window.FlowWindow()
        w.root = f.root
        destination = w.checkout('dependent', inputs=['model.py'])
        flow.enqueue(f.root,'dependent',destination,needs=['order'])
        cfg = dict(f.profile)
        flow.store(f.cfg,dict(plans=dict(order=cfg, dependent=cfg)))
        captured = []
        def record(host, hook, sha, required, graph, resume):
            captured.append((sha,required,flow.head(host.root)))
            raise RuntimeError('stop before a real author')
        with patch.object(flow, 'launch', side_effect=record):
            flow.coordinate(f.root,None,pipeline=f.cfg,code_first=True)
        self.assertEqual(len(captured),1)
        sha, required, checkout = captured[0]
        self.assertEqual(sha, a['program']['sha'])
        self.assertEqual(checkout, sha)
        self.assertEqual(required['model.py'], a['program']['outputs']['model.py'])
        self.assertEqual(flow.head(f.root),f.base)
        self.assertEqual((destination/'model.py').read_text().strip(),'value = 7')

    def test_final_failure_never_certifies_candidate(self):
        f = self.f
        self.run_stage(code_first=True)
        with patch.object(pipeline, '_prove', side_effect=ValueError('required proof failed')):
            row = self.run_stage(final_checks=True, auto_land=True)
        self.assertEqual(row['pipeline']['status'], 'failed',row)
        self.assertEqual(flow.head(f.root), f.base)
        self.assertFalse((f.private/'technical').exists())

    def test_repair_after_final_red_preserves_original_and_requires_new_proofs(self):
        f = self.f
        first = self.run_stage(code_first=True)['program']
        f.adapter('regression', "raise SystemExit(7)")
        with patch.object(pipeline,'_prove',side_effect=f.proof):
            row = self.run_stage(final_checks=True,auto_land=True)
        self.assertEqual(row['pipeline']['status'],'failed')
        self.assertEqual(flow.head(f.root),f.base)
        self.assertFalse((f.private/'technical').exists())
        (f.work/'hooks.py').write_text('value = 8\n',encoding='utf-8')
        flow.git(f.work,'commit','-qam','repair existing owner output')
        f.adapter('regression', "assert Path('hooks.py').read_text().strip() == 'value = 8';print('passed')")
        row = self.run_stage(code_first=True,reprogram='order')
        self.assertEqual(row['program_history'][0]['snapshot'],first)
        self.assertNotEqual(row['program']['sha'],first['sha'])
        self.assertEqual(row['pipeline']['status'],'programmed')
        with patch.object(pipeline,'_prove',side_effect=f.proof) as prove:
            row = self.run_stage(final_checks=True,auto_land=True)
        self.assertEqual(row['phase'],'landed',row)
        prove.assert_called_once()
