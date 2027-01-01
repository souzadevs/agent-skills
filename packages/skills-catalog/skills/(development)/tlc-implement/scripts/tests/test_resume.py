"""Exercise the real scheduler with a disposable transport. No account or network."""
from pathlib import Path
import shutil
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SCRIPTS))
import autobuild
from compose import compile_dir, read_json, store
from measure import measure
from tlc_session import TransientTurn


class Resume(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        (self.root/'.git').mkdir()
        self.d = self.root/'.specs/features/order'
        self.d.mkdir(parents=True)
        reason = 'This controlled fixture permits only two simultaneous isolated workers.'
        store(self.root/'.tlc.json', dict(slots=2, reason=reason, timeout=1, max_sessions=5))
        for doc in ('plan.md','checks.md'):
            shutil.copyfile(SCRIPTS/'fixtures'/doc, self.d/doc)
        parts = [dict(module='order', file=name+'.py', role=role, size='normal',
                      job='Exercise the concrete order contract.', split=reason, ac=list(range(1,8)))
                 for name, role in [('model','build'), ('test_model','test'), ('hooks','build')]]
        store(self.d/'work.json', dict(contract='Order state and retry truth table.', inputs=[], parts=parts))
        store(self.d/'parallel.json', compile_dir(self.d))
        self.host = autobuild.Delivery(self.root, 'order')
        self.calls = []
        self.lock = threading.Lock()
        self.failures = 2
        self.fid = None
        self.drafts = []
        for name, func in [('preflight',lambda:'offline'), ('observe',self.transport)]:
            handle = patch.object(autobuild, name, func)
            handle.start()
            self.addCleanup(handle.stop)

    def transport(self, exe, folder, meta, task, timeout, emit, fid):
        with self.lock:
            self.calls.append(fid)
            self.fid = self.fid or fid
        n = meta.name
        start = emit('start', front=fid, pid=n)
        emit('id', front=fid, instance=str(n))
        file = folder/self.host.fronts[fid]['writes'][0]
        if fid == self.fid:
            self.drafts.append(file.read_text() if file.exists() else '')
            if self.calls.count(fid) <= self.failures:
                file.write_text(f'x = {self.calls.count(fid)}')
                emit('process_exit', front=fid, code=1, transient='transport')
                raise TransientTurn('transport')
        if not file.exists():
            file.write_text('x = 0')
        return dict(instance=str(n), pid=n, source='codex-exec', delivery='DELIVERED checked',
                    start=start, process_end=emit('process_exit', front=fid, code=0),
                    exit_code=0, turn='completed', measurement='observer')

    def test_three_attempts_reuse_only_owned_drafts_and_keep_the_original_diff(self):
        self.host.launch()
        self.assertEqual(self.drafts, ['', 'x = 1', 'x = 2'])
        self.assertEqual(measure(self.d)['attempts'], 5)
        self.assertEqual(read_json(self.host.receipts/(self.fid+'.json'))['attempts'], 3)
        self.host.apply()
        self.assertEqual((self.root/self.host.fronts[self.fid]['writes'][0]).read_text(), 'x = 2')

    def test_reserves_first_attempts_and_stops_at_budget(self):
        self.failures = 9
        with self.assertRaisesRegex(ValueError, 'partial delivery'):
            self.host.launch()
        self.assertEqual((len(self.calls), len(set(self.calls))), (5, 3))
        with self.assertRaisesRegex(ValueError, 'session budget'):
            self.host.launch(resume=True)
        self.assertEqual(len(self.calls), 5)

    def stop_after_two(self):
        # Emulate an old host that stopped after its single retry.
        original = self.host.isolated
        def interrupted(fid, number, folder):
            if self.calls.count(fid) == 1:
                self.host.no_retry.add(fid)
            return original(fid, number, folder)
        with patch.object(self.host, 'isolated', interrupted), self.assertRaisesRegex(ValueError, 'partial delivery'):
            self.host.launch()
        self.saved = {p:p.read_bytes() for p in self.host.receipts.glob('*.json')}
        self.assertEqual(len(self.saved), 2)
        self.host = autobuild.Delivery(self.root, 'order')

    def test_resume_after_prior_retry_keeps_receipts_and_accounts_for_both_attempts(self):
        self.stop_after_two()
        self.host.launch(resume=True)
        self.assertEqual(self.drafts, ['', 'x = 1', 'x = 2'])
        self.assertEqual(measure(self.d)['attempts'], 5)
        self.assertTrue(all(p.read_bytes() == data for p,data in self.saved.items()))
        self.host.apply()

    def test_reject_changed_draft_before_resume(self):
        self.stop_after_two()
        drafts = list(self.host.private.glob('*/draft/*.py'))
        self.assertEqual(len(drafts), 2)
        for draft in drafts:
            draft.write_text('changed')
        with self.assertRaisesRegex(ValueError, 'draft'):
            self.host.launch(resume=True)
        self.assertEqual(len(self.calls), 4)

    def test_two_manual_resumptions_use_distinct_private_evidence_and_full_budget(self):
        for _ in range(2):
            self.host.no_retry.update(self.host.fronts)
            with self.assertRaisesRegex(ValueError, 'partial delivery'):
                self.host.launch(resume=bool(self.calls))
            self.host = autobuild.Delivery(self.root, 'order')
        self.host.launch(resume=True)
        report = measure(self.d)
        self.assertEqual(report['attempts'], 5)
        self.assertEqual(len(report['recoveries'][self.fid]['history']), 1)
        self.assertEqual(self.drafts, ['', 'x = 1', 'x = 2'])
        self.assertEqual(len(list(self.host.private.glob('before-resume*.json'))), 2)
        self.host.apply()

    def test_no_unowned_file_is_carried_over(self):
        # Three failures and three reserved launches must fit before testing the scope gate.
        store(self.root/'.tlc.json', dict(self.host.profile, max_sessions=6))
        store(self.d/"parallel.json", compile_dir(self.d))
        self.host = autobuild.Delivery(self.root, 'order')
        def outside(exe, folder, meta, task, timeout, emit, fid):
            self.calls.append(fid)
            emit('start', front=fid, pid=1)
            (folder/'extra.py').write_text('x = 4')
            emit('process_exit', front=fid, code=1, transient='transport')
            raise TransientTurn('transport')
        with patch.object(autobuild, 'observe', outside), self.assertRaisesRegex(ValueError, 'out-of-scope'):
            self.host.launch()
        self.assertEqual(len(self.calls), 3)
        self.assertEqual(list(self.host.private.rglob('extra.py')), [])
        with self.assertRaisesRegex(ValueError, 'failed validation'):
            self.host.launch(resume=True)

    def test_reverted_draft_does_not_return_in_next_workspace(self):
        original = self.transport
        def revert(exe, folder, meta, task, timeout, emit, fid):
            if fid != self.fid or self.calls.count(fid) != 1:
                return original(exe, folder, meta, task, timeout, emit, fid)
            self.calls.append(fid)
            emit('start', front=fid, pid=2)
            (folder/self.host.fronts[fid]['writes'][0]).unlink()
            emit('process_exit', front=fid, code=1, transient='transport')
            raise TransientTurn('transport')
        with patch.object(autobuild, 'observe', revert):
            self.host.launch()
        self.assertEqual(self.drafts, ['', ''])
        self.assertNotIn(self.fid, measure(self.d)['drafts'])
        self.host.apply()

    def test_permanent_refusal_is_not_retried(self):
        def deny(exe, folder, meta, task, timeout, emit, fid):
            self.calls.append(fid)
            emit('start', front=fid, pid=123)
            emit('process_exit', front=fid, code=1, transient=None)
            raise ValueError('denied')
        with patch.object(autobuild, 'observe', deny), self.assertRaisesRegex(ValueError,'partial delivery'):
            self.host.launch()
        self.assertEqual(len(self.calls), 3)


if __name__ == '__main__':
    unittest.main()
