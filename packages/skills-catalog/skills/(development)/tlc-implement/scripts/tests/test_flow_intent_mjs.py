"""Offline coverage of the API node:test convention and its existing Intent gates."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import flow
from autogate import digest


SUITE = "import test from 'node:test'\nimport assert from 'node:assert/strict'\n" \
        "test('persisted status', () => { assert.equal(1, 1) })\n"


class ApiTestConvention(unittest.TestCase):
    def test_existing_dot_test_convention_remains_valid(self):
        self.assertTrue(flow._test_input(Path('/repo/app/tests/order.test.mjs'), Path('/repo')))
        self.assertTrue(flow._test_input(Path('/repo/api/tests/order.test.ts'), Path('/repo')))

    def test_direct_api_suites_accept_both_observed_node_test_imports(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            path = root/'api/tests/status-os-integridade.mjs'
            path.parent.mkdir(parents=True)
            for text in (SUITE, SUITE.replace("test from", "test, { before } from"),
                         SUITE.replace("'node:test'", '"node:test";')):
                with self.subTest(text=text):
                    path.write_text(text, encoding='utf-8')
                    self.assertTrue(flow._test_input(path, root))

    def test_helpers_scripts_product_nested_paths_and_non_suites_are_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            for name in ('api/tests/apoio/aprovacao.mjs', 'api/tests/fixtures/example.mjs',
                         'api/scripts/status-os.mjs', 'api/src/status-os.mjs',
                         'app/tests/status-os.mjs', 'api/tests/status-os.js',
                         'api/tests/status_os.mjs'):
                with self.subTest(name=name):
                    path = root/name
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_text(SUITE, encoding='utf-8')
                    self.assertFalse(flow._test_input(path, root))
            path = root/'api/tests/helper.mjs'
            for text in ('/*\n' + SUITE + '*/', 'const sample = \x60\n' + SUITE + '\x60',
                         "import test from 'node:test'\n/*\ntest('disabled', () => {})\n*/",
                         "export const helper = () => true\n", "import test from 'node:test'\n",
                         "// import test from 'node:test'\ntest('fake', () => {})\n",
                         "const test = () => {}\ntest('fake', () => {})\n", SUITE + '\0'):
                with self.subTest(text=text):
                    path.write_text(text, encoding='utf-8')
                    self.assertFalse(flow._test_input(path, root))
            path.write_bytes(b'\xff' + SUITE.encode())
            self.assertFalse(flow._test_input(path, root))


class ApiTestIntent(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        home = Path(self.temporary.name).resolve()
        self.root, self.ticket, self.source = (home/name for name in ('pivot', 'intent', 'candidate'))
        self.root.mkdir()
        self.git(self.root, 'init', '-q', '--initial-branch=develop-mix')
        self.name = 'api/tests/status-os-integridade.mjs'
        original = self.root/self.name
        original.parent.mkdir(parents=True)
        original.write_bytes(SUITE.encode('utf-8'))
        self.git(self.root, 'add', '.')
        self.git(self.root, 'commit', '-qm', 'existing regression')
        self.tip = flow.head(self.root)
        self.git(home, 'clone', '-q', str(self.root), str(self.ticket))
        self.content = SUITE.replace('assert.equal(1, 1)', 'assert.equal(2, 2)')
        (self.ticket/self.name).write_bytes(self.content.encode('utf-8'))
        self.git(self.ticket, 'commit', '-qam', 'independent correction')
        self.revision = flow.head(self.ticket)
        self.git(home, 'clone', '-q', str(self.ticket), str(self.source))
        self.directory = self.ticket/'.specs/features/eixo-integridadecatalogo'
        self.directory.mkdir(parents=True)
        self.store('parallel.json', {'fronts': [{'writes': [self.name]}]})
        for name in ('checks.md', 'proofs.md', 'verification.md'):
            (self.directory/name).write_text('proof', encoding='utf-8')
        self.store('execution.json', {'reviews': [{
            'revision': self.revision, 'sha256': digest(b'proof'),
            'evidence': '.specs/features/eixo-integridadecatalogo/verification.md',
        }]})
        directory = self.source/'.specs/features/eixo-statusmov'
        directory.mkdir(parents=True)
        self.report = directory/'verification.md'
        self.report.write_text(f'**Test-Intent**: eixo-integridadecatalogo {self.revision}\n', encoding='utf-8')
        self.host = SimpleNamespace(root=self.source, directory=directory, plan={'inputs': [self.name]})
        self.jobs = {'status': {'writes': {'api/src/status.rs'}, 'inputs': {self.name}},
                     'other': {'writes': {'app/other.ts'}, 'inputs': set()}}
        self.data = {}
        # The pre-existing artifact validators have their own suites. These tests
        # exercise the actual Git and composition gates with explicit gate verdicts.
        for target in ('validate_checks.check_file', 'validate_verification._check_feature'):
            patcher = patch(target, return_value=([], []))
            mock = patcher.start()
            self.addCleanup(patcher.stop)
            if target.endswith('_check_feature'):
                self.verification = mock

    def git(self, root, *args):
        result = subprocess.run(['git', '-c', 'user.name=TLC Test', '-c',
                                 'user.email=tlc-test@example.invalid', *args], cwd=root,
                                capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout

    def store(self, name, value):
        (self.directory/name).write_text(json.dumps(value), encoding='utf-8')

    def check(self, tip=None):
        return flow.test_intent(self.directory, tip or self.tip, self.revision, 'status', self.jobs,
                                self.data, {'status': self.host}, self.root)

    def test_reviewed_existing_api_suite_is_composed_without_modifying_checkouts(self):
        approved = self.check()
        self.assertEqual(approved['path'], self.name)
        self.assertEqual(approved['sha'], self.revision)
        # Compare the actual candidate bytes even if Git checked them out with CRLF.
        self.assertEqual((self.source/self.name).read_text(encoding='utf-8'), self.content)
        self.assertEqual(approved['digest'], digest((self.source/self.name).read_bytes()))
        self.assertEqual(flow.head(self.root), self.tip)
        self.assertEqual((self.root/self.name).read_text(), SUITE)

    def test_declared_input_and_exclusive_test_ownership_are_still_required(self):
        self.host.plan['inputs'].clear()
        with self.assertRaisesRegex(ValueError, 'declared test input'):
            self.check()
        self.host.plan['inputs'].append(self.name)
        self.jobs['status']['writes'].add(self.name)
        with self.assertRaisesRegex(ValueError, 'declared test input'):
            self.check()
        self.jobs['status']['writes'].remove(self.name)
        self.jobs['other']['inputs'].add(self.name)
        with self.assertRaisesRegex(ValueError, 'overlaps another plan'):
            self.check()

    def test_exact_pivot_review_and_clean_proof_remain_mandatory(self):
        with self.assertRaisesRegex(ValueError, 'current pivot'):
            self.check(tip=self.revision)
        report = self.report.read_text()
        self.report.write_text('```\n' + report + '```\n', encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'review must identify'):
            self.check()
        self.report.write_text(report + report, encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'review must identify'):
            self.check()
        self.report.write_text(report, encoding='utf-8')
        self.verification.return_value = ([], ['proof warning'])
        with self.assertRaisesRegex(ValueError, 'proof warning'):
            self.check()
        self.verification.return_value = ([], [])
        (self.directory/'verification.md').write_text('changed', encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'modified test review'):
            self.check()

    def test_multiple_outputs_or_changed_candidate_blob_are_rejected(self):
        self.store('parallel.json', {'fronts': [{'writes': [self.name, 'api/tests/other.mjs']}]})
        with self.assertRaisesRegex(ValueError, 'one test Intent output'):
            self.check()
        self.store('parallel.json', {'fronts': [{'writes': [self.name]}]})
        (self.source/self.name).write_text(SUITE, encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'test contents differ'):
            self.check()


if __name__ == '__main__':
    unittest.main()
