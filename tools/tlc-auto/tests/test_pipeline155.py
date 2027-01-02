"""Exercise the real queue/import/verification/landing with disposable offline adapters."""
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from test_paths import SKILLS
import test_runtime

SCRIPTS = SKILLS/'tlc-implement/scripts'
sys.path.insert(0, str(SCRIPTS))
import flow
import flow_pipeline as pipeline

HEADER = """from pathlib import Path
from os import environ as e
import subprocess, time, json
sha, role = e['TLC_REVISION'], e['TLC_STAGE']
folder = Path(__file__).parent
(folder/role).touch()
"""
PREPARE = """
if sha == e['TLC_BASE']:
    subprocess.check_call(['git','add','model.py','test_model.py','hooks.py'])
    subprocess.check_call(['git','commit','-qm','outputs'])
"""
REVIEW = """
other = folder/('technical' if role == 'visual' else 'visual')
limit = time.monotonic()+5
while not other.exists():
    if time.monotonic()>limit:
        raise RuntimeError('review workers did not overlap')
    time.sleep(.02)
template = (Path(e['TLC_SCRIPTS'])/'fixtures/verification.md').read_text(encoding='utf-8')
text = template.split('## Findings')[0].replace('e4f5a6b', sha).replace('FAIL','PASS')
text = text.replace('no - asserts the status changed, not the value','yes')
Path(e['TLC_REPORT']).write_text(text+'## Findings\\n\\nNone - offline fixture only.\\n', encoding='utf-8')
result = dict(revision=sha,source='subagent',instance='reviewer-'+role,verdict='PASS')
Path(e['TLC_RESULT']).write_text(json.dumps(result))
"""


class Pipeline(unittest.TestCase):
    def setUp(self):
        fixture = test_runtime.Runtime()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        self.work = fixture.root
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.private = Path(tmp.name).resolve()
        self.root = self.private/'integration'

        def git(*args):
            subprocess.check_call(['git', *args], cwd=self.work)
        git('init', '-q', '-b', 'develop-mix')
        for key, value in [('core.autocrlf','false'),('commit.gpgsign','false'),('user.name','Fixture'),
                           ('user.email','dev@example.invalid'),('core.hooksPath','.git/disabled')]:
            git('config', key, value)
        git('add', '.tlc.json')
        git('commit', '-qm', 'baseline')
        git('clone', '-q', '-c', 'core.autocrlf=false', str(self.work), str(self.root))
        self.base = flow.head(self.root)
        self.spec = dict(slots=2, repository='org/project', max_pending=3, open=False,
                         plans=dict(order=dict(checkout=str(self.work), needs=[])))
        flow.store(self.root/'.git/tlc-flow.json', self.spec)
        self.cfg = self.private/'profile.json'
        self.profile = dict(owner='integrator')
        for stage, code in [('prepare', PREPARE), ('tests',"print('integration ok')"),
                            ('technical',REVIEW),('visual',REVIEW)]:
            self.adapter(stage, code)
        self.d = fixture.d

    def adapter(self, role, code):
        dest = self.private/(role+'.py')
        dest.write_text(HEADER+code, encoding='utf-8')
        self.profile[role] = str(dest)
        flow.store(self.cfg, dict(plans=dict(order=self.profile)))

    def proof(self, *args):
        proof = (SCRIPTS/'fixtures/proofs.md').read_text(encoding='utf-8')
        (self.d/'proofs.md').write_text(proof.replace('e4f5a6b',flow.head(self.work)), encoding='utf-8')

    def coordinate(self, **kwargs):
        self.assertEqual(flow.coordinate(self.root, None, pipeline=self.cfg, code_first=False, **kwargs), 1)
        return flow.ledger(self.root,self.spec)[1]['order']

    def test_parallel_reviews_land_once(self):
        # Use the real check_proofs executable, including Git's abbreviated HEAD.
        checks = self.d/'checks.md'
        text = checks.read_text(encoding='utf-8')
        markers = re.findall(r'^Proof: run billing \| (.*)$', text, re.M)
        script = self.private/'exercise.py'
        script.write_text("from pathlib import Path\n"
                          "for name in ('model','test_model','hooks'):\n"
                          "    assert Path(name+'.py').read_text().strip()=='value = 7'\n"
                          "print("+repr('\n'.join(markers))+")\n", encoding='utf-8')
        command = f'"{Path(sys.executable).as_posix()}" -B "{script.as_posix()}"'
        text = re.sub(r'`bin/[^\n`]+`',lambda m: '`'+command+'`',text)
        checks.write_text(text, encoding='utf-8')
        policy = self.private/'groups.json'
        flow.store(policy, dict(workers=2,resources=dict(billing=['db-one'])))
        self.profile['parallel_runs'] = str(policy)
        flow.store(self.cfg, dict(plans=dict(order=self.profile)))
        row = self.coordinate(auto_land=True)
        self.assertEqual(row['phase'], 'landed', row)
        self.assertEqual(flow.head(self.work), flow.head(self.root))
        self.assertNotEqual(flow.head(self.root), self.base)
        events = [json.loads(line) for line in (self.root/'.git/tlc-timing.jsonl').read_text().splitlines()]
        self.assertTrue({'authorship','prepare','tests','proofs','technical','visual','review','land'}
                        <= {r['stage'] for r in events if r['event']=='passed'})

    def test_failed_proof_holds_reviews_until_explicit_retry(self):
        with patch.object(pipeline,'_prove',side_effect=ValueError('incomplete proof')):
            row = self.coordinate(auto_land=True)
        self.assertEqual(row['pipeline']['status'], 'failed', row)
        self.assertFalse((self.private/'technical').exists())
        self.assertEqual(flow.head(self.root), self.base)
        with patch.object(pipeline,'_prove',self.proof):
            row = self.coordinate(auto_land=True, retry_checks='order')
        self.assertEqual(row['phase'], 'landed', row)

    def test_invalid_retry_does_not_launch_an_author(self):
        with patch.object(flow, 'launch') as launch, self.assertRaises(ValueError):
            self.coordinate(retry_checks='order')
        launch.assert_not_called()
        self.assertFalse(flow.ledger(self.root,self.spec)[1])

    def test_queue_marks_other_configured_plans_before_landing(self):
        from unittest.mock import Mock
        queue = pipeline.Queue(self.root, self.cfg, self.spec['plans'], None)
        queue.configs['next'] = queue.configs['order']
        rows = dict(order=dict(phase='staged'), next=dict(phase='staged'))
        queue.tick(Mock(), self.private/'state.json', dict(order=Mock(), next=Mock()), rows, self.base)
        self.assertEqual(rows['next']['pipeline']['status'], 'queued')
        with patch.object(flow, 'finish') as finish:
            flow.follow(self.root, self.spec, {}, rows, self.base, True, False)
            finish.assert_not_called()

    def test_duplicate_reviewers_fail(self):
        self.adapter('visual',REVIEW.replace("'reviewer-'+role", "'reviewer-technical'"))
        with patch.object(pipeline,'_prove',self.proof):
            row = self.coordinate(auto_land=True)
        self.assertEqual(row['pipeline']['status'],'failed')
        self.assertEqual(flow.head(self.root),self.base)

    def test_clean_staged_candidate_fast_forwards_before_import(self):
        self.assertEqual(flow.coordinate(self.root, None), 1)
        (self.root/'independent').write_text('unchanged after refresh')
        flow.git(self.root, 'add', 'independent')
        flow.git(self.root, '-c','user.name=Fixture','-c','user.email=dev@example.invalid',
                 '-c','commit.gpgsign=false','-c','core.hooksPath=.git/disabled','commit','-qm','other')
        tip = flow.head(self.root)
        with patch.object(pipeline,'_prove',self.proof):
            row = self.coordinate(auto_land=True)
        self.assertEqual(row['phase'],'landed',row)
        self.assertEqual(row['pipeline']['base'], tip)
        self.assertEqual((self.work/'independent').read_text(), 'unchanged after refresh')

    def test_stale_visual_receipt_blocks_both_automatic_and_manual_landing(self):
        self.adapter('visual',REVIEW.replace('revision=sha', "revision=e['TLC_BASE']"))
        with patch.object(pipeline,'_prove',self.proof):
            row = self.coordinate(auto_land=True)
        self.assertEqual(row['pipeline']['status'],'failed',row)
        with self.assertRaisesRegex(ValueError,'pipeline'):
            flow.finish(self.root,flow.argparse.Namespace(land='order',confirm=None,replace_failed=None))
        self.assertEqual(flow.head(self.root),self.base)

    def test_changed_proof_after_verified_blocks_landing(self):
        with patch.object(pipeline,'_prove',self.proof):
            row = self.coordinate()
        self.assertEqual(row['pipeline']['status'],'verified',row)
        with (self.d/'proofs.md').open('a') as out:
            out.write('\n')
        with self.assertRaisesRegex(ValueError,'proof'):
            flow.finish(self.root,flow.argparse.Namespace(land='order',confirm=None,replace_failed=None))
        self.assertEqual(flow.head(self.root),self.base)
        # Only retry after the operator archived the previous review.
        (self.d/'verification.md').rename(self.private/'old-review.md')
        execution = flow.read_json(self.d/'execution.json')
        flow.store(self.private/'old-execution.json',execution)
        execution.pop('reviews')
        flow.store(self.d/'execution.json',execution)
        with patch.object(pipeline, '_prove', self.proof):
            row = self.coordinate(auto_land=True, retry_checks='order')
        self.assertEqual(row['phase'],'landed',row)
