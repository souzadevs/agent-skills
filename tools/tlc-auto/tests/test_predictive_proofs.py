"""Priorities may move independent proofs, never change the acceptance contract."""
import contextlib
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

from test_paths import SKILLS
sys.path.insert(0, str(SKILLS / "tlc-implement/scripts"))
import check_proofs
from parallel_selftest import seed


class PredictiveProofs(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        subprocess.run(["git", "init", "-q"], cwd=self.root, check=True)
        seed(self.root)
        self.feature = self.root / ".specs/features/billing"
        self.context = self.root / ".git/context.json"
        self.history = Mock()
        self.session = self.history.start.return_value
        self.session.priority = {"c"}
        self.commands = []

    def execute(self, text, resources=None, predictive=True, failures=()):
        (self.feature / "checks.md").write_text(text, encoding="utf-8", newline="\r\n")
        args = ["billing", "--root", str(self.root)]
        if resources:
            policy = self.root / ".git/resources.json"
            policy.write_text(json.dumps(dict(workers=1, resources=resources)), encoding="utf-8")
            args.extend(["--parallel-runs", str(policy)])
        if predictive:
            args.extend(["--predictive", str(self.context)])

        def command(root, cmd, bash):
            self.commands.append(cmd)
            return (1 if cmd in failures else 0), cmd

        self.err = io.StringIO()
        with patch.dict(sys.modules, predictive_history=self.history), \
                patch.object(check_proofs, "run", command), \
                contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(self.err):
            result = check_proofs.main(args)
        self.report = (self.feature / "proofs.md").read_text(encoding="utf-8")
        return result

    CHECKS = """Run a: A
Run b: B
Run c: C
Build: Z
C1: Check
Proof: run a | A
Proof: run b | B
Proof: run c | C
Proof: X
"""
    POLICY = {"a": ["DB"], "b": ["db"], "c": ["other"]}

    def test_priority_reorders_only_independent_runs_and_keeps_identical_report(self):
        self.assertEqual(self.execute(self.CHECKS, self.POLICY, predictive=False), 0)
        self.history.start.assert_not_called()
        self.assertEqual(self.commands, list("ABCXZ"))
        baseline = self.report
        self.commands.clear()
        self.assertEqual(self.execute(self.CHECKS, self.POLICY), 0)
        self.assertEqual(self.commands, list("CABXZ"))
        self.assertEqual(self.report, baseline)
        self.assertEqual(self.history.start.call_args.args[:2], (self.context, self.root))
        self.session.finish.assert_called_once_with({"a": True, "b": True, "c": True})

    def test_stream_priority_failure_before_the_remaining_jobs(self):
        stream = io.StringIO()
        def command(root, cmd, bash):
            if cmd == "A":
                self.assertIn('priority c: missing marker', stream.getvalue())
            return 0, "bad" if cmd == "C" else cmd
        (self.feature/"checks.md").write_text(self.CHECKS,encoding="utf-8")
        with patch.dict(sys.modules,predictive_history=self.history), \
                patch.object(check_proofs,"run",command), contextlib.redirect_stdout(stream), \
                patch.object(check_proofs,"parse_parallel",return_value=(1,{"a":{"a"},"b":{"b"},"c":{"c"}})):
            self.assertEqual(check_proofs.main(["billing","--root",str(self.root),"--parallel-runs","stub",
                                               "--predictive",str(self.context)]),1)

    def test_never_pass_a_conflict_or_undeclared_barrier(self):
        self.session.priority = {"b", "c"}
        for resources in (None, {"a": ["db"], "c": ["exclusive"]},
                          {"a": ["x"], "b": ["x", "y"], "c": ["y"]}):
            with self.subTest(resources=resources):
                self.commands.clear()
                self.assertEqual(self.execute(self.CHECKS, resources), 0)
                self.assertEqual(self.commands, list("ABCXZ"))

    def test_aliases_share_resources_and_execution_but_have_separate_labels(self):
        checks = self.CHECKS.replace("Run c: C", "Run c: B").replace("Proof: X", "Proof: run c | B")
        self.assertEqual(self.execute(checks, self.POLICY), 1)
        self.assertEqual(self.commands, list("ABZ"))
        self.assertIn("**no test ran**", self.report)
        self.session.finish.assert_called_once_with({"a": True, "b": True, "c": False})

    def test_failed_exit_is_not_a_pass_even_when_marker_matches_and_build_runs_last(self):
        checks = self.CHECKS.replace("Build: Z", "Build: C")
        self.assertEqual(self.execute(checks, self.POLICY, failures={"A", "C"}), 1)
        self.assertEqual(self.commands, list("ABXC"))
        self.session.finish.assert_called_once_with({"a": False, "b": True, "c": False})

    def test_no_learning_from_dirty_tree(self):
        (self.root / "uncommitted").touch()
        self.assertEqual(self.execute(self.CHECKS, self.POLICY), 1)
        self.session.finish.assert_not_called()

    def test_model_errors_cannot_suppress_proofs_or_mask_failures(self):
        self.history.start.side_effect = ValueError("bad context")
        self.assertEqual(self.execute(self.CHECKS, self.POLICY), 0)
        self.assertIn("predictive", self.err.getvalue())
        self.assertEqual(self.commands, list("ABCXZ"))
        self.history.start.side_effect = None
        self.session.finish.side_effect = OSError("disk full")
        self.commands.clear()
        self.assertEqual(self.execute(self.CHECKS, self.POLICY, failures={"B"}), 1)
        self.assertIn("predictive", self.err.getvalue())
        self.assertEqual(self.commands, list("CABXZ"))

    def test_parallel_priority_obeys_worker_limit_and_barrier(self):
        # A and X would fill both slots in source order. C must take one of them.
        runs = {name: name.upper() for name in "axbcde"}
        resources = {key: {key} for key in "axbce"}
        resources["b"].add("a")
        selected = threading.Event()
        done = []

        def command(root, cmd, bash):
            if cmd in ("A", "X"):
                self.assertTrue(selected.wait(3))
            done.append(cmd)
            if cmd == "C":
                selected.set()
            return 0, cmd

        with patch.object(check_proofs, "run", command):
            check_proofs.execute_proofs(".", None, runs, list(runs), [], [], 2, resources,
                                        priority={"b", "c", "e"})
        self.assertCountEqual(done, list("AXBCDE"))
        self.assertEqual(done[0], "C")
        self.assertLess(done.index("A"), done.index("B"))
        self.assertEqual(done[-2:], list("DE"))


if __name__ == "__main__":
    unittest.main()
