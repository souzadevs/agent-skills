"""Exercise the proof coordinator against TLC's execution evidence fixture."""
import contextlib
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

from test_paths import SKILLS
sys.path.insert(0, str(SKILLS / "tlc-implement/scripts"))
import check_proofs
from parallel_selftest import seed


class ParallelProofs(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        subprocess.run(["git", "init", "-q"], cwd=self.root, check=True)
        seed(self.root)
        self.feature = self.root / ".specs/features/billing"
        self.policy = self.root / ".git/resources.json"

    def execute(self, checks, resources=None, workers=2):
        (self.feature / "checks.md").write_text(checks, encoding="utf-8")
        args = ["billing", "--root", str(self.root)]
        if resources is not None:
            self.policy.write_text(json.dumps(dict(workers=workers, resources=resources)), encoding="utf-8")
            args.extend(["--parallel-runs", str(self.policy)])
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            return check_proofs.main(args)

    def report(self):
        return (self.feature / "proofs.md").read_text(encoding="utf-8")

    def test_refills_on_completion_respects_conflicts_and_preserves_report_order(self):
        checks = """Run slow: A
Run blocked: B
Run fast: C
Run next: D
Run private: E
Build: G
C1: Proofs
Proof: run slow | A
Proof: run blocked | B
Proof: run fast | C
Proof: run next | D
Proof: run private | E
Proof: F
"""
        resources = {"slow": ["db-1", "PORT-1"], "blocked": ["port-1"],
                     "fast": ["db-2"], "next": ["db-2"]}
        released = threading.Event()
        finished = []

        def command(root, cmd, bash):
            if cmd == "A":
                self.assertTrue(released.wait(5), "D must start while A is running")
            finished.append(cmd)
            if cmd == "D":
                released.set()
            return 0, cmd

        with patch.object(check_proofs, "run", command):
            self.assertEqual(self.execute(checks, resources), 0)
        self.assertEqual(finished, list("CDABEFG"))
        parallel = self.report()
        finished.clear()
        with patch.object(check_proofs, "run", command):
            self.assertEqual(self.execute(checks), 0)
        self.assertEqual(finished, list("ABCDEFG"))
        self.assertEqual(self.report(), parallel)

    def test_real_commands_preserve_each_failure_and_build(self):
        checks = """Run first: echo PASS one
Run second: echo PASS two && exit 7
Build: exit 3
C1: Test
Proof: run first | PASS missing
Proof: run second | PASS two
"""
        self.assertEqual(self.execute(checks, {"first": ["x"], "second": ["y"]}), 1)
        self.assertIn("**no test ran**", self.report())
        self.assertIn("**fail** - exit 7", self.report())
        self.assertIn("| Build | `exit 3` | **fail**", self.report())

    def test_same_command_across_proofs_runs_once_but_checks_every_marker(self):
        checks = """Run a: echo PASS >> .specs/count
Run b: echo PASS >> .specs/count
C1: Test
Proof: run a | missing
Proof: run b | missing
Proof: echo PASS >> .specs/count
"""
        self.assertEqual(self.execute(checks), 1)
        self.assertEqual(self.report().count("**no test ran**"), 2)
        self.assertEqual((self.root / ".specs/count").read_text().splitlines(), ["PASS"])

    def test_shared_build_command_runs_last_once_and_reports_both_failures(self):
        checks = """Run a: echo build >> .specs/log && exit 2
Run b: echo unit >> .specs/log && echo PASS
Build: echo build >> .specs/log && exit 2
C1: Test
Proof: run a | PASS
Proof: run b | PASS
Proof: echo lone >> .specs/log
"""
        self.assertEqual(self.execute(checks, {"a": ["build"], "b": ["unit"]}), 1)
        self.assertEqual((self.root / ".specs/log").read_text().splitlines(), ["unit", "lone", "build"])
        self.assertIn("**fail** - exit 2", self.report())
        self.assertIn("| Build | `echo build >> .specs/log && exit 2` | **fail**", self.report())

    def test_bad_policy_stops_before_any_command(self):
        checks = "Run a: echo PASS > .specs/ran\nC1: Test\nProof: run a | PASS\n"
        for resources, workers in (({"missing": ["db"]}, 2), ({"a": []}, 2),
                                   ({"a": ["../db"]}, 2), ({"a": "db"}, 2),
                                   ({"a": ["db"]}, True), ({"a": ["db"]}, 5), ({}, 2)):
            with self.subTest(resources=resources, workers=workers):
                self.assertEqual(self.execute(checks, resources, workers), 2)
                self.assertFalse((self.root / ".specs/ran").exists())

    def test_build_cannot_supply_missing_screen_evidence(self):
        (self.feature / "screens.md").write_text("| cart.running.png | x | matches |", encoding="utf-8")
        checks = """Run a: echo PASS
Build: echo late > .specs/features/billing/cart.running.png
C1: Test
Proof: run a | PASS
Proof: browser cart.running.png
"""
        self.assertEqual(self.execute(checks, {"a": ["db"]}), 1)
        self.assertIn("**no picture**", self.report())

    def test_preflight_rejects_ambiguous_json_and_untrusted_paths(self):
        for data in ('{"workers":2,"workers":3,"resources":{"a":["db"]}}',
                     '{"workers":2,"resources":{"a":["db"],"a":["port"]}}',
                     '{"workers":2,"resources":{"a":["db"]},"skip":true}'):
            self.policy.write_text(data, encoding="utf-8")
            with self.assertRaises(ValueError):
                check_proofs.parse_parallel(self.policy)
        tracked = self.root / "tracked.json"
        tracked.write_text('{"workers":2,"resources":{"a":["db"]}}', encoding="utf-8")
        subprocess.run(["git", "add", "tracked.json"], cwd=self.root, check=True)
        for path in (tracked, Path("relative.json"), self.root):
            with self.assertRaises(ValueError):
                check_proofs.parse_parallel(path)


if __name__ == "__main__":
    unittest.main()
