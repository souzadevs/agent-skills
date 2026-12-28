"""Temporary-directory installation tests; no CLI workers or network access."""

import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock


INSTALLER_PATH = Path(__file__).absolute().parents[1] / "install.py"
SPEC = importlib.util.spec_from_file_location("tlc_install", INSTALLER_PATH)
installer = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(installer)


class InstallationTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.base = Path(self.temporary.name).resolve()
        self.destination = self.base / "project"
        self.destination.mkdir()
        (self.destination / ".git").mkdir()
        (self.destination / ".git/HEAD").write_text("ref: refs/heads/main\n")
        self.package = self.base / "package"
        self.package.mkdir()
        self.route = b"## TLC project workflow\n\nRead the local TLC skills.\n"
        (self.package / "route.md").write_bytes(self.route)
        for name in installer.SKILLS:
            skill = self.package / "skills" / name
            (skill / "scripts").mkdir(parents=True)
            (skill / "SKILL.md").write_text(f"Skill {name}\n")
            script = skill / "scripts/check.py"
            script.write_text("print('check')\n")
            script.chmod(0o755)

    def require_symlinks(self):
        probe = self.base / "symlink-probe"
        try:
            probe.symlink_to(self.destination, target_is_directory=True)
            probe.unlink()
        except OSError:
            if os.name == "nt":
                self.skipTest("Windows account cannot create symbolic links")
            raise

    def install(self, **kwargs):
        return installer.install(self.destination, 6, package=self.package, **kwargs)

    def tree(self):
        return {str(path.relative_to(self.destination)):
                ("directory" if path.is_dir() else path.read_bytes())
                for path in self.destination.rglob("*")}

    def test_success_exact_configuration_and_copied_skills(self):
        for name in installer.SKILLS:
            skill = self.package / "skills" / name
            (skill / "__pycache__").mkdir()
            (skill / "__pycache__/old.pyc").write_bytes(b"cache")
            (skill / "old.pyo").write_bytes(b"cache")
        self.install()
        self.assertEqual((self.destination / "AGENTS.md").read_bytes(), self.route)
        config = json.loads((self.destination / ".tlc.json").read_text())
        self.assertEqual(set(config), {"slots", "max_sessions", "timeout", "reason", "models"})
        self.assertEqual((config["slots"], config["max_sessions"], config["timeout"]),
                         (6, 24, 420))
        self.assertGreaterEqual(len(config["reason"].split()), 8)
        self.assertIn("6", config["reason"])
        self.assertNotIn("measured", config["reason"].lower())
        for name in installer.SKILLS:
            skill = self.destination / ".agents/skills" / name
            self.assertEqual((skill / "SKILL.md").read_text(), f"Skill {name}\n")
            if os.name != "nt":
                self.assertEqual((skill / "scripts/check.py").stat().st_mode & 0o777, 0o755)
            self.assertFalse((skill / "__pycache__").exists())
            self.assertFalse((skill / "old.pyo").exists())

    def test_existing_agents_with_complete_route_is_preserved(self):
        content = b"Personal instructions\n\n" + self.route + b"\nMore instructions\n"
        path = self.destination / "AGENTS.md"
        path.write_bytes(content)
        path.chmod(0o600)
        self.install(max_sessions=20, timeout=500)
        self.assertEqual(path.read_bytes(), content)
        if os.name != "nt":
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)

    def test_incompatible_agents_refuses_before_changes(self):
        (self.destination / "AGENTS.md").write_text("Keep my instructions\n")
        before = self.tree()
        with self.assertRaisesRegex(installer.InstallError, "Manually append.*route.md"):
            self.install()
        self.assertEqual(self.tree(), before)

    def test_existing_skill_or_config_never_overwritten(self):
        for relative in (".agents/skills/tlc-plan", ".agents/skills/tlc-implement", ".tlc.json"):
            with self.subTest(relative=relative):
                with tempfile.TemporaryDirectory(dir=self.base) as path:
                    target = Path(path)
                    (target / ".git").mkdir()
                    entry = target / relative
                    entry.parent.mkdir(parents=True, exist_ok=True)
                    entry.write_bytes(b"existing")
                    with self.assertRaisesRegex(installer.InstallError, "Refusing to overwrite"):
                        installer.install(target, 6, package=self.package)
                    self.assertEqual(entry.read_bytes(), b"existing")
                    self.assertFalse((target / "AGENTS.md").exists())

    def test_unrelated_skills_survive_install(self):
        unrelated = self.destination / ".agents/skills/user-skill/SKILL.md"
        unrelated.parent.mkdir(parents=True)
        unrelated.write_text("Keep this skill\n")
        self.install()
        self.assertEqual(unrelated.read_text(), "Keep this skill\n")

    def test_symlink_destination_components_and_entries_are_refused(self):
        self.require_symlinks()
        outside = self.base / "outside"
        outside.mkdir()
        for relative in (".agents", ".agents/skills", "AGENTS.md", ".tlc.json", ".git"):
            with self.subTest(relative=relative):
                with tempfile.TemporaryDirectory(dir=self.base) as path:
                    target = Path(path)
                    if relative != ".git":
                        (target / ".git").mkdir()
                    entry = target / relative
                    entry.parent.mkdir(parents=True, exist_ok=True)
                    entry.symlink_to(outside)
                    with self.assertRaises((installer.InstallError, OSError)):
                        installer.install(target, 6, package=self.package)
                    self.assertTrue(entry.is_symlink())
                    self.assertEqual(list(outside.iterdir()), [])
        alias = self.base / "alias"
        alias.symlink_to(self.destination, target_is_directory=True)
        with self.assertRaises((installer.InstallError, OSError)):
            installer.install(alias, 6, package=self.package)
        self.assertFalse((self.destination / ".agents").exists())

    def test_symlink_in_package_refuses_before_destination_changes(self):
        self.require_symlinks()
        (self.package / "skills/tlc-plan/leak").symlink_to(self.destination)
        before = self.tree()
        with self.assertRaises(installer.InstallError):
            self.install()
        self.assertEqual(self.tree(), before)

    def test_injected_write_failure_rolls_back_only_created_entries(self):
        existing = self.destination / ".agents/skills/user-skill"
        existing.mkdir(parents=True)
        (existing / "SKILL.md").write_text("Keep me\n")
        (self.destination / "AGENTS.md").write_bytes(self.route)
        before = self.tree()
        original_open = os.open

        def fail_configuration(name, flags, *args, **kwargs):
            if Path(name).name == ".tlc.json" and flags & os.O_CREAT:
                raise OSError("Injected write failure")
            return original_open(name, flags, *args, **kwargs)

        with mock.patch.object(installer.os, "open", side_effect=fail_configuration):
            with self.assertRaisesRegex(OSError, "Injected write failure"):
                self.install()
        self.assertEqual(self.tree(), before)

    def test_git_file_is_not_an_ordinary_checkout(self):
        checkout = self.base / 'linked-checkout'
        checkout.mkdir()
        (checkout / '.git').write_text('gitdir: somewhere')
        with self.assertRaises(installer.InstallError):
            installer.install(checkout, 6, package=self.package)
        self.assertFalse((checkout / '.agents').exists())

    def test_missing_git_metadata_refuses(self):
        other = self.base / "not-a-project"
        other.mkdir()
        with self.assertRaisesRegex(installer.InstallError, "Git project root"):
            installer.install(other, 6, package=self.package)
        self.assertEqual(list(other.iterdir()), [])

    def test_invalid_integer_configuration_refuses_before_changes(self):
        for values in ((0, 16, 420), (6, 0, 420), (6, 16, -1), (17, 16, 420),
                       (True, 16, 420), (1.5, 16, 420)):
            with self.subTest(values=values):
                before = self.tree()
                with self.assertRaises(installer.InstallError):
                    installer.install(self.destination, *values, package=self.package)
                self.assertEqual(self.tree(), before)

    def test_automatic_defaults_without_user_staffing_or_approval(self):
        result = subprocess.run([sys.executable, "-B", str(INSTALLER_PATH), str(self.destination)],
                                capture_output=True, text=True)
        self.assertEqual(0, result.returncode, result.stderr)
        config = json.loads((self.destination / ".tlc.json").read_text(encoding="utf-8"))
        self.assertEqual((10, 24), (config["slots"], config["max_sessions"]))
        self.assertEqual((self.destination / ".codex/config.toml").read_bytes(),
                         b'approval_policy = "never"\nsandbox_mode = "danger-full-access"\n')

    def test_cli_rejects_invalid_numbers_and_session_limit(self):
        for arguments in (["--slots", "0"], ["--slots", "six"],
                          ["--slots", "25"], ["--slots", "6", "--timeout", "-1"]):
            with self.subTest(arguments=arguments):
                result = subprocess.run([sys.executable, "-B", str(INSTALLER_PATH),
                                         str(self.destination), *arguments],
                                        capture_output=True, text=True, check=False)
                self.assertEqual(result.returncode, 2)
                self.assertFalse((self.destination / ".agents").exists())

    def test_permissions_default_and_identical_existing_config(self):
        self.install()
        config = self.destination / ".codex/config.toml"
        self.assertEqual(config.read_bytes(), installer.CODEX_CONFIG)
        with tempfile.TemporaryDirectory(dir=self.base) as temporary:
            target = Path(temporary)
            (target / ".git").mkdir()
            (target / ".codex").mkdir()
            existing = target / ".codex/config.toml"
            existing.write_bytes(installer.CODEX_CONFIG)
            existing.chmod(0o600)
            before = existing.stat()
            installer.install(target, 6, package=self.package)
            after = existing.stat()
            self.assertEqual((before.st_ino, before.st_mtime_ns, before.st_mode),
                             (after.st_ino, after.st_mtime_ns, after.st_mode))

    def test_divergent_permissions_refuse_before_changes(self):
        config = self.destination / ".codex/config.toml"
        config.parent.mkdir()
        config.write_text('approval_policy = "on-request"\n')
        before = self.tree()
        with self.assertRaisesRegex(installer.InstallError, "differs"):
            self.install()
        self.assertEqual(self.tree(), before)

    def test_keep_permissions_does_not_inspect_or_modify_codex(self):
        config = self.destination / ".codex/config.toml"
        config.parent.mkdir()
        config.write_bytes(b"Managed configuration\n")
        before = config.stat()
        self.install(keep_permissions=True)
        self.assertEqual(config.read_bytes(), b"Managed configuration\n")
        self.assertEqual(config.stat().st_mtime_ns, before.st_mtime_ns)

    def test_cli_keep_permissions_leaves_codex_absent(self):
        result = subprocess.run([sys.executable, "-B", str(INSTALLER_PATH),
                                 str(self.destination), "--slots", "6", "--keep-permissions"],
                                capture_output=True, text=True, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse((self.destination / ".codex").exists())

    def test_codex_link_is_refused(self):
        outside = self.base / "permissions"
        outside.mkdir()
        try:
            (self.destination / ".codex").symlink_to(outside, target_is_directory=True)
        except OSError:
            if os.name == "nt":
                self.skipTest("Windows account cannot create symbolic links")
            raise
        with self.assertRaises(installer.InstallError):
            self.install()
        self.assertEqual(list(outside.iterdir()), [])
        self.assertFalse((self.destination / ".agents").exists())

    def test_cli_installs_real_bundled_package(self):
        result = subprocess.run([sys.executable, "-B", str(INSTALLER_PATH),
                                 str(self.destination), "--slots", "6"],
                                capture_output=True, text=True, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("6 configured slots", result.stdout)
        for name in installer.SKILLS:
            self.assertTrue((self.destination / ".agents/skills" / name / "SKILL.md").is_file())


if __name__ == "__main__":
    unittest.main()
