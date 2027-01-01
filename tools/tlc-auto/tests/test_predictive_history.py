"""Exercise the coordinator's predictive history against disposable ordinary Git checkouts."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from test_paths import SKILLS

sys.path.insert(0, str(SKILLS/'tlc-implement/scripts'))
import predictive_history as history


class History(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        directory = Path(temp.name).resolve()
        self.root, self.pivot = directory/'candidate', directory/'coordinator'
        for repo in [self.root, self.pivot]:
            subprocess.check_call(['git', 'init', '-q', str(repo)])
        self.context = self.root/'.git/predictive.json'
        self.summary = self.context.with_name('predictive-result.json')
        self.path = self.pivot/'.git/tlc-predictive.json'
        self.base, self.sha = self.commit('base'), self.commit('changed')
        self.config = dict(pivot=str(self.pivot), base=self.base, sha=self.sha, critical=['customer'])
        self.runs = dict(customer='run --flag secret-option', alias='run --flag secret-option',
                         ordinary='run other', final='compile')
        self.checks = [('C1', ['run customer | private-marker', 'run alias | other marker'])]
        self.passed = dict(customer=True, alias=False, ordinary=True, final=True)

    def commit(self, data):
        def git(*args):
            return subprocess.check_output(['git', '-c', 'core.hooksPath=.git/disabled',
                                            '-c', 'user.name=Example', '-c', 'user.email=a@example.invalid',
                                            '-c', 'commit.gpgsign=false', *args], cwd=self.root)
        (self.root/'private-file.txt').write_text(data, encoding='utf-8')
        git('add', 'private-file.txt')
        git('commit', '-qm', data)
        return git('rev-parse', 'HEAD').decode().strip()

    def begin(self):
        self.context.write_text(json.dumps(self.config) + '\r\n', encoding='utf-8')
        return history.start(self.context, self.root, self.runs, list(self.runs), self.checks, ['compile'])

    def test_complete_history_is_private_and_counts_a_failed_alias_only_once(self):
        self.assertEqual(history.report(self.pivot)['revisions'], 0)
        s = self.begin()
        self.assertTrue({'customer', 'ordinary', 'alias'} <= s.priority)
        self.assertFalse(self.path.exists())
        s.finish(self.passed)
        metrics = history.report(self.pivot)
        self.assertEqual((metrics['revisions'], metrics['tests'], metrics['failed_tests']), (1, 2, 1))
        self.assertEqual(metrics['change_recall'], 1)
        for path in [self.summary, self.path]:
            text = path.read_text(encoding='utf-8')
            for private in ['customer', 'ordinary', 'private-', 'secret-option', 'run other', 'compile']:
                self.assertNotIn(private, text)
        self.assertEqual(json.loads(self.summary.read_text(encoding='utf-8'))['failed'], 1)
        original = self.path.read_bytes()
        self.begin().finish(dict(self.passed, alias=True))
        self.assertEqual(self.path.read_bytes(), original)
        self.assertTrue(json.loads(self.summary.read_text(encoding='utf-8'))['duplicate'])

    def test_warm_history_prioritizes_critical_and_handles_aliases(self):
        for i in range(3):
            self.begin().finish(dict(self.passed, alias=True))
            self.config.update(base=self.config['sha'], sha=self.commit(str(i)))
        self.runs['additional'] = 'brand new command'
        s = self.begin()
        self.assertTrue({'customer', 'alias', 'additional'} <= s.priority)
        s.finish(dict(self.passed, additional=True))
        stats = json.loads(self.summary.read_text(encoding='utf-8'))
        self.assertFalse(stats['cold'])
        self.assertEqual(stats['tests'], 3)
        self.assertEqual(stats['missed'], 0)

    def test_incomplete_or_stale_outcome_is_never_learned(self):
        s = self.begin()
        for partial in [{}, dict(self.passed, customer=1), dict(self.passed, extra=False)]:
            with self.assertRaises(ValueError):
                s.finish(partial)
        self.commit('moved')
        with self.assertRaises(ValueError):
            s.finish(self.passed)
        with self.assertRaises(ValueError):
            self.begin()
        self.assertFalse(self.path.exists())

    def test_corrupt_or_linked_files_fail_without_overwriting_history(self):
        for raw in ['{', '["untrusted"]', '[{"revision":"bad","changed":[],"results":{}}]']:
            self.path.write_text(raw, encoding='utf-8')
            with self.assertRaises(ValueError):
                self.begin()
            self.assertEqual(self.path.read_text(encoding='utf-8'), raw)
        self.path.write_text('[]', encoding='utf-8')
        os.link(self.path, self.path.with_suffix('.bak'))
        with self.assertRaises(ValueError):
            self.begin()

    def test_invalid_context_does_not_launch_git_with_unknown_revision_or_command(self):
        for key, value in [('base', '--stat'), ('critical', 'customer'), ('critical', ['absent']),
                           ('sha', 4), ('pivot', 'relative')]:
            with self.subTest(key=key), patch.dict(self.config, {key: value}), self.assertRaises(ValueError):
                self.begin()

    def test_bounded_storage_and_an_aborted_write_leave_valid_json(self):
        with patch.object(history, 'LIMIT', 2):
            for i in range(3):
                self.begin().finish(dict(self.passed, alias=bool(i)))
                self.config.update(base=self.config['sha'], sha=self.commit(str(i)))
            self.assertEqual(history.report(self.pivot)['revisions'], 2)
            self.assertEqual(history.report(self.pivot)['failed_tests'], 0)
            original = self.path.read_bytes()
            s = self.begin()
            with patch('os.replace', side_effect=OSError('interrupted')), self.assertRaises(OSError):
                s.finish(self.passed)
            self.assertEqual(self.path.read_bytes(), original)
