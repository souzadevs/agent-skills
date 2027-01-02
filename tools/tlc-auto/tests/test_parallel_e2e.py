"""Two cumulative private Git revisions, offline adapters, one local integration pivot."""
import argparse
from pathlib import Path
import re
import sys
from threading import Barrier
import unittest
from unittest.mock import patch

import test_code_first
import test_flow_window
import test_pipeline155 as sample
import test_runtime

flow, pipeline = sample.flow, sample.pipeline


class ParallelFinal(unittest.TestCase):
    def setUp(self):
        coding = test_code_first.CodeFirst()
        self.addCleanup(coding.doCleanups)
        coding.setUp()
        f = self.f = coding.f
        checks = (f.d/'checks.md').read_text(encoding='utf-8')
        markers = re.findall(r'^Proof: run billing \| (.*)$', checks, re.M)
        script = f.private/'exercise.py'
        script.write_text("from pathlib import Path\n"
                          "assert Path('model.py').read_text().strip() == 'value = 7'\n"
                          "print("+repr('\n'.join(markers))+")\n", encoding='utf-8')
        command = f'"{Path(sys.executable).as_posix()}" -B "{script.as_posix()}"'
        checks = re.sub(r'`bin/[^\n`]+`', lambda m: '`'+command+
                        (' build' if 'rubocop' in m[0] else '')+'`', checks)
        (f.d/'checks.md').write_text(checks, encoding='utf-8')
        self.first = coding.run_stage()['program']['sha']
        window = test_flow_window.FlowWindow()
        window.root = f.root
        work = window.checkout('second', inputs=['model.py'])
        (work/'.specs/features/second/checks.md').write_text(checks, encoding='utf-8')
        for key, value in [('core.autocrlf', 'false'), ('user.name', 'Fixture'),
                           ('user.email', 'dev@example.invalid'), ('commit.gpgsign', 'false'),
                           ('core.hooksPath', '.git/disabled')]:
            flow.git(work, 'config', key, value)
        flow.enqueue(f.root, 'second', work, needs=['order'])
        f.spec = flow.inventory(f.root)
        runtime = test_runtime.Runtime()
        self.addCleanup(runtime.doCleanups)
        runtime.setUp()
        runtime.host = flow.Delivery(work, 'second')
        runtime.last.set()  # This plan has two fronts. No third author to release the fixture.
        self.directory = runtime.host.directory
        self.private = runtime.host.private
        f.adapter('prepare', """
subprocess.check_call(['git', 'add', 'second.py', 'test_second.py'])
subprocess.check_call(['git', 'commit', '-qm', 'dependent outputs'])
""")
        f.adapter('regression', """
assert Path('second.py').exists() and Path('model.py').exists()
with (folder/'suite').open('a') as out:
    print(sha, file=out)
print('cumulative regression and E2E')
""")
        flow.store(f.cfg, dict(plans=dict(order=f.profile, second=f.profile)))
        coding.run_stage()
        rows = self.rows()
        self.assertEqual(rows['second']['pipeline']['status'], 'programmed', rows['second'])
        self.assertEqual(rows['second']['program']['base'], self.first)
        self.second = rows['second']['program']['sha']
        flow.store(f.cfg, dict(plans=dict(order=dict(f.profile, validation_resources=['db-a']),
                                          second=dict(f.profile, validation_resources=['db-b']))))

    def rows(self):
        return flow.ledger(self.f.root, self.f.spec)[1]

    def land(self, key, defer=None):
        flow.finish(self.f.root, argparse.Namespace(land=key, confirm=None, replace_failed=None,
                                                    defer_preview=defer))

    def validate(self, fail=False, **options):
        f = self.f
        together = Barrier(2, timeout=15)
        run_proofs = pipeline._prove

        def prove(host, cfg, folder):
            together.wait()
            self.assertEqual(flow.head(f.root), f.base)
            if fail and host.directory.name == 'order':
                raise ValueError('first proof rejected')
            run_proofs(host, cfg, folder)

        with patch.object(pipeline, '_prove', side_effect=prove) as proofs:
            self.assertEqual(flow.coordinate(f.root, None, pipeline=f.cfg, final_checks=True, **options), 1)
        self.assertEqual(proofs.call_count, 2)
        self.assertFalse(together.broken)
        self.assertEqual(flow.head(f.root), f.base)
        return self.rows()

    def test_parallel_proofs_and_reviews_then_exact_order_landing(self):
        f = self.f
        rows = self.validate()
        self.assertEqual(rows['order']['pipeline']['status'], 'verified', rows['order'])
        self.assertEqual(rows['second']['pipeline']['status'], 'checked', rows['second'])
        self.assertNotIn('regression', rows['order']['pipeline'])
        self.assertIn('regression', rows['second']['pipeline'])
        self.assertEqual((f.private/'suite').read_text().splitlines(), [self.second])
        history = flow.read_json(f.root/'.git/tlc-predictive.json')
        self.assertCountEqual([item['revision'] for item in history], [self.first, self.second])
        for key in ('order', 'second'):
            self.assertTrue({'proofs', 'technical', 'visual'} <= rows[key]['pipeline'].keys())
        self.assertFalse(flow.read_json(self.directory/'execution.json').get('reviews'))
        with self.assertRaises(ValueError):
            self.land('second')
        self.assertEqual(flow.head(f.root), f.base)
        self.land('order')
        self.assertEqual(flow.head(f.root), self.first)
        with self.assertRaises(ValueError):
            self.land('second')
        self.land('second', defer=self.first)
        self.assertEqual(flow.head(f.root), self.second)
        review = flow.read_json(self.directory/'execution.json')['reviews'][0]
        self.assertEqual(flow.git(f.root, 'rev-parse', '--verify', review['revision']+'^{commit}'),
                         self.second)
        self.assertEqual((f.private/'suite').read_text().splitlines(), [self.second])

    def test_failed_predecessor_discards_speculative_success_and_retries_both(self):
        rows = self.validate(fail=True, auto_land=True)
        self.assertEqual(rows['order']['pipeline']['status'], 'failed')
        self.assertIn('first proof rejected', rows['order']['pipeline']['error'])
        self.assertEqual(rows['second']['pipeline']['status'], 'programmed')
        self.assertEqual(rows['second']['discarded_checks'][0]['status'], 'checked')
        self.assertFalse(flow.read_json(self.directory/'execution.json').get('reviews'))
        self.assertFalse((self.directory/'verification.md').exists())
        rows = self.validate(retry_checks='order')
        self.assertEqual(rows['order']['pipeline']['status'], 'verified', rows['order'])
        self.assertEqual(rows['second']['pipeline']['status'], 'checked', rows['second'])
        # An unrelated pivot advance invalidates both results, including the approved head.
        root = self.f.root
        flow.git(root, '-c', 'user.name=Fixture', '-c', 'user.email=dev@example.invalid',
                 '-c', 'commit.gpgsign=false', '-c', 'core.hooksPath=.git/disabled',
                 'commit', '--allow-empty', '-qm', 'external change')
        moved = flow.head(root)
        with self.assertRaisesRegex(ValueError, 'diverged'):
            self.land('order')
        self.assertEqual(flow.head(root), moved)

    def test_corrupt_cumulative_evidence_blocks_promotion(self):
        rows = self.validate()
        self.land('order')
        log = self.private/rows['second']['pipeline']['attempt']/'regression.log'
        log.write_text('altered\n', encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'regression'):
            self.land('second', defer=self.first)
        self.assertEqual(flow.head(self.f.root), self.first)
        self.assertFalse(flow.read_json(self.directory/'execution.json').get('reviews'))
