"""Temporary offline fixtures for recoverable worker imports."""
from pathlib import Path
from test_paths import SKILLS
import os
import sys
import types
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(SKILLS / 'tlc-implement/scripts'))
import tlc_import as importer
from autogate import digest


class ImportFiles(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()/'project'  # Expand Windows short paths before testing drift.
        self.root.mkdir()
        self.private = self.root/'.git/tlc/test'
        (self.root/'old.py').write_bytes(b'original')
        (self.root/'input.txt').write_bytes(b'contract')
        self.base = {'old.py': digest(b'original'), 'new.txt': None,
                     'input.txt': digest(b'contract')}
        self.blobs = {'old.py': b'updated', 'new.txt': b'new'}

    def run_import(self):
        importer.import_files(self.root, self.private, self.base, self.blobs)

    def test_import_backup_mode_and_idempotence(self):
        (self.root/'old.py').chmod(0o755)
        self.run_import()
        self.run_import()
        self.assertEqual((self.root/'old.py').read_bytes(), b'updated')
        self.assertEqual((self.private/'import-backup/old.py').read_bytes(), b'original')
        if os.name != 'nt':
            self.assertEqual((self.root/'old.py').stat().st_mode & 0o777, 0o755)
        self.assertEqual((self.root/'new.txt').read_bytes(), b'new')

    def test_full_preflight_inputs_and_outputs(self):
        for name in ('input.txt', 'old.py', 'new.txt'):
            with self.subTest(name=name):
                path = self.root/name
                old = path.read_bytes() if path.exists() else None
                path.write_bytes(b'concurrent')
                with self.assertRaisesRegex(ValueError, 'moved'):
                    self.run_import()
                self.assertFalse((self.private/'import-journal.json').exists())
                self.assertEqual((self.root/'old.py').read_bytes(), b'concurrent' if name == 'old.py' else b'original')
                if old is None:
                    path.unlink()
                else:
                    path.write_bytes(old)

    def test_already_correct_files(self):
        for name, blob in self.blobs.items():
            (self.root/name).write_bytes(blob)
        self.run_import()
        self.assertFalse((self.private/'import-backup/old.py').exists())

    def test_links_rejected(self):
        try:
            (self.root/'new.txt').symlink_to(self.root/'input.txt')
        except OSError:
            if os.name != 'nt':
                raise
        else:
            with self.assertRaisesRegex(ValueError, 'moved'):
                self.run_import()
            (self.root/'new.txt').unlink()
        os.link(self.root/'input.txt', self.root/'new.txt')
        with self.assertRaisesRegex(ValueError, 'moved'):
            self.run_import()

    def test_resume_at_each_publish_boundary(self):
        real = importer._publish
        # Journal, backup, new output, existing replacement: fail after each publication.
        for boundary in range(1, 5):
            with self.subTest(boundary=boundary), tempfile.TemporaryDirectory() as temp:
                root = Path(temp).resolve()
                private = root/'.git/private'
                (root/'old.py').write_bytes(b'original')
                (root/'input.txt').write_bytes(b'contract')
                calls = 0
                def interrupted(*args, **kwargs):
                    nonlocal calls
                    real(*args, **kwargs)
                    calls += 1
                    if calls == boundary:
                        raise OSError('injected interruption')
                with patch.object(importer, '_publish', interrupted):
                    with self.assertRaisesRegex(OSError, 'injected'):
                        importer.import_files(root, private, self.base, self.blobs)
                importer.import_files(root, private, self.base, self.blobs)
                self.assertEqual((root/'old.py').read_bytes(), b'updated')
                self.assertEqual((private/'import-backup/old.py').read_bytes(), b'original')

    def test_resume_preserves_concurrent_edit_and_transaction_identity(self):
        real = importer._publish
        def interrupted(path, *args, **kwargs):
            real(path, *args, **kwargs)
            if path.name == 'new.txt':
                raise OSError('injected')
        with patch.object(importer, '_publish', interrupted):
            with self.assertRaises(OSError):
                self.run_import()
        (self.root/'input.txt').write_bytes(b'changed input')
        with self.assertRaisesRegex(ValueError, 'moved'):
            self.run_import()
        self.assertEqual((self.root/'old.py').read_bytes(), b'original')
        (self.root/'input.txt').write_bytes(b'contract')
        self.blobs['old.py'] = b'different transaction'
        with self.assertRaisesRegex(ValueError, 'moved'):
            self.run_import()

    def test_interrupted_link_cleanup_for_every_destination(self):
        real = importer._publish
        for destination in ('import-journal.json', 'backup', 'new.txt', 'old.py'):
            with self.subTest(destination=destination), tempfile.TemporaryDirectory() as temp:
                root = Path(temp).resolve()
                private = root/'.git/private'
                (root/'old.py').write_bytes(b'original')
                (root/'input.txt').write_bytes(b'contract')
                def interrupted(path, blob, *args, **kwargs):
                    matches = path.name == destination or destination == 'backup' and 'import-backup' in path.parts
                    if destination == 'old.py' and 'import-backup' in path.parts:
                        matches = False
                    if not matches:
                        return real(path, blob, *args, **kwargs)
                    # Emulate abrupt process death: no Python finally executes.
                    path.parent.mkdir(parents=True, exist_ok=True)
                    staging = importer._temporary(path, kwargs['token'])
                    staging.write_bytes(blob)
                    if kwargs.get('replace'):
                        os.replace(staging, path)
                    else:
                        os.link(staging, path)
                    raise OSError('abrupt interruption')
                with patch.object(importer, '_publish', interrupted):
                    with self.assertRaisesRegex(OSError, 'abrupt'):
                        importer.import_files(root, private, self.base, self.blobs)
                importer.import_files(root, private, self.base, self.blobs)
                self.assertEqual((root/'old.py').read_bytes(), b'updated')
                self.assertEqual((root/'new.txt').stat().st_nlink, 1)
                self.assertEqual((private/'import-backup/old.py').read_bytes(), b'original')
                self.assertFalse(list(root.rglob('.tlc-import-*')))

    def test_interrupted_prepared_file_cleanup(self):
        real = importer._publish
        def interrupted(path, blob, *args, **kwargs):
            if path == self.root/'new.txt':
                importer._temporary(path, kwargs['token']).write_bytes(b'partial')
                raise OSError('interrupted preparation')
            return real(path, blob, *args, **kwargs)
        with patch.object(importer, '_publish', interrupted):
            with self.assertRaises(OSError):
                self.run_import()
        self.run_import()
        self.assertEqual((self.root/'new.txt').read_bytes(), b'new')

    def test_windows_lock_branch_with_stdlib_double(self):
        calls = []
        windows_os = types.SimpleNamespace(**{name: getattr(os, name) for name in dir(os)})
        windows_os.name = 'nt'
        fake = types.SimpleNamespace(LK_LOCK=1, LK_UNLCK=2,
                                     locking=lambda fd, mode, count: calls.append((mode, count)))
        with patch.object(importer, 'os', windows_os), patch.dict(sys.modules, {'msvcrt': fake}):
            self.run_import()
        self.assertEqual(calls, [(1, 1), (2, 1)])

    def test_edit_during_preparation_preserved(self):
        real = importer._publish
        def race(path, *args, **kwargs):
            if path == self.root/'old.py':
                path.write_bytes(b'editor')
            return real(path, *args, **kwargs)
        with patch.object(importer, '_publish', race):
            with self.assertRaisesRegex(ValueError, 'moved'):
                self.run_import()
        self.assertEqual((self.root/'old.py').read_bytes(), b'editor')
        with self.assertRaisesRegex(ValueError, 'moved'):
            self.run_import()

    def test_tampered_backup_refused(self):
        self.run_import()
        (self.private/'import-backup/old.py').write_bytes(b'tampered')
        with self.assertRaisesRegex(ValueError, 'moved'):
            self.run_import()

    def test_interruption_before_each_publish(self):
        real = importer._publish
        for boundary in range(1, 5):
            with self.subTest(boundary=boundary), tempfile.TemporaryDirectory() as temp:
                root = Path(temp).resolve()
                private = root/'.git/private'
                (root/'old.py').write_bytes(b'original')
                (root/'input.txt').write_bytes(b'contract')
                calls = 0
                def interrupted(*args, **kwargs):
                    nonlocal calls
                    calls += 1
                    if calls == boundary:
                        raise OSError('injected before publication')
                    real(*args, **kwargs)
                with patch.object(importer, '_publish', interrupted):
                    with self.assertRaises(OSError):
                        importer.import_files(root, private, self.base, self.blobs)
                importer.import_files(root, private, self.base, self.blobs)
                self.assertEqual((root/'old.py').read_bytes(), b'updated')
                self.assertEqual((private/'import-backup/old.py').read_bytes(), b'original')

    def test_new_file_race_is_exclusive(self):
        real = importer._publish
        def race(path, *args, **kwargs):
            if path == self.root/'new.txt':
                path.write_bytes(b'editor')
            return real(path, *args, **kwargs)
        with patch.object(importer, '_publish', race):
            with self.assertRaisesRegex(ValueError, 'moved'):
                self.run_import()
        self.assertEqual((self.root/'new.txt').read_bytes(), b'editor')
        self.assertEqual((self.root/'old.py').read_bytes(), b'original')


if __name__ == '__main__':
    unittest.main()
