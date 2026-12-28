"""Black-box contract tests for TLC composition and read-only dispatch.

All commands run against disposable local fixtures; no workers are launched.
"""
import copy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


from test_paths import SKILLS
COMPOSE = SKILLS / "tlc-plan/scripts/compose.py"
DISPATCH = SKILLS / "tlc-implement/scripts/dispatch.py"
SPLIT = "The public interface fixes examples while this artifact owns its internal rules."
REASON = "The generated variants contain runtime values absent from the agreed schema."
BIND = "The declaration and inline proof form one independently verifiable language unit."


def part(file, role="both", ac=(1,), module="orders", size="normal", **extra):
    return dict(file=file, role=role, ac=list(ac), module=module, size=size,
                job="Implement or prove the agreed observable contract with literal examples.",
                split=SPLIT, **extra)


class CompositionContractTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="tlc-composition-")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.feature = self.root / ".specs/features/example"
        self.feature.mkdir(parents=True)

    def write(self, path, value):
        path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")

    def prepare(self, parts, numbers=(1,), slots=4, text=None):
        self.write(self.root / ".tlc.json", {
            "slots": slots,
            "reason": "The host reserves measured local slots for this isolated scheduling experiment."})
        self.write(self.feature / "work.json", {
            "contract": "create(order) returns an ID; list reads committed orders; failures roll back.",
            "inputs": [], "parts": parts})
        if text is None:
            text = "# Orders\n\n## Criteria\n" + "\n".join(
                f"{n}. The service SHALL return observable value {n}." for n in numbers)
        (self.feature / "plan.md").write_text(text, encoding="utf-8")

    def command(self, script, *args):
        return subprocess.run([sys.executable, "-B", str(script), *map(str, args)],
                              cwd=self.root, capture_output=True, text=True, timeout=15)

    def compose(self):
        result = self.command(COMPOSE, self.feature)
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        return json.loads((self.feature / "parallel.json").read_text(encoding="utf-8"))

    def state(self, plan, native=None, cli=0):
        return {"owner": "test-coordinator", "shared_budget": plan["capacity"],
                "pools": {
                    "subagent": {"capacity": plan["capacity"] if native is None else native,
                                 "occupied": 0, "evidence": "Disposable fixture allocation."},
                    "codex-exec": {"capacity": cli, "occupied": 0,
                                   "evidence": "Synthetic pool; no CLI worker is launched."}},
                "fronts": {}}

    def dispatch(self, plan, state, valid=True):
        plan_path, state_path = self.feature / "parallel.json", self.feature / "state.json"
        self.write(plan_path, plan)
        self.write(state_path, state)
        before = (plan_path.read_bytes(), state_path.read_bytes())
        result = self.command(DISPATCH, "--plan", plan_path, "--state", state_path)
        self.assertEqual((plan_path.read_bytes(), state_path.read_bytes()), before)
        self.assertEqual(result.returncode, 0 if valid else 2, result.stderr + result.stdout)
        decision = json.loads(result.stdout)
        if not valid:
            self.assertTrue(decision["errors"])
        return decision

    def owner(self, plan, file):
        owners = [f for f in plan["fronts"] if file in f["writes"]]
        self.assertEqual(len(owners), 1, file)
        return owners[0]["id"]

    def assert_ownership(self, plan, parts):
        writes = [file for front in plan["fronts"] for file in front["writes"]]
        self.assertCountEqual(writes, [p["file"] for p in parts])
        self.assertEqual(len(writes), len(set(writes)))

    def test_genuinely_indivisible_inline_proof_stays_one_owner(self):
        self.prepare([part("src/rule.rs")])
        plan = self.compose()
        self.assertEqual(len(plan["fronts"]), 1)
        self.assertEqual(plan["fronts"][0]["writes"], ["src/rule.rs"])
        decision = self.dispatch(plan, self.state(plan))
        self.assertEqual(decision["dispatch"], [plan["fronts"][0]["id"]])

    def test_explicit_inseparability_preserves_all_files_and_criteria(self):
        parts = [part("src/declaration.rs", "build", bind=BIND),
                 part("src/inline_proof.rs", "test", bind=BIND)]
        self.prepare(parts)
        plan = self.compose()
        self.assertEqual(len(plan["fronts"]), 1)
        self.assert_ownership(plan, parts)
        self.assertEqual(plan["fronts"][0]["roles"], ["build", "test"])

    def test_tiny_siblings_are_bounded_without_absorbing_other_modules_or_roles(self):
        parts = [part(f"src/tiny_{i}.py", "build", size="tiny") for i in range(8)]
        parts += [part("tests/test_tiny.py", "test", size="tiny"),
                  part("other/rule.py", "both", module="billing", size="tiny")]
        self.prepare(parts, slots=2)
        plan = self.compose()
        self.assert_ownership(plan, parts)
        self.assertLess(len(plan["fronts"]), len(parts))
        for front in plan["fronts"]:
            self.assertLessEqual(len(front["writes"]), 3)
            members = [p for p in parts if p["file"] in front["writes"]]
            self.assertEqual(len({(p["module"], p["role"]) for p in members}), 1)

    def test_tiny_parts_with_different_real_prerequisites_do_not_merge(self):
        parts = [part("generated/alpha.py"), part("generated/beta.py"),
                 part("src/a.py", size="tiny", needs={"generated/alpha.py": REASON}),
                 part("src/b.py", size="tiny", needs={"generated/beta.py": REASON})]
        self.prepare(parts, slots=2)
        plan = self.compose()
        self.assertNotEqual(self.owner(plan, "src/a.py"), self.owner(plan, "src/b.py"))
        for file, dep in (("src/a.py", "generated/alpha.py"),
                          ("src/b.py", "generated/beta.py")):
            front = next(f for f in plan["fronts"] if f["id"] == self.owner(plan, file))
            self.assertEqual(front["depends_on"], [self.owner(plan, dep)])

    def test_crud_contract_allows_implementation_and_two_test_authors_together(self):
        parts = [part(f"src/{operation}.py", "build", range(1, 5))
                 for operation in ("create", "read", "update", "delete")]
        parts += [part("tests/server.py", "test", range(1, 5)),
                  part("tests/browser.py", "test", range(1, 5))]
        self.prepare(parts, numbers=range(1, 5), slots=4)
        plan = self.compose()
        self.assert_ownership(plan, parts)
        self.assertTrue(all(not f["depends_on"] for f in plan["fronts"]))
        state = self.state(plan, native=2, cli=2)
        decision = self.dispatch(plan, state)
        self.assertEqual(len(decision["dispatch"]), 4)
        self.assertTrue({self.owner(plan, "tests/server.py"),
                         self.owner(plan, "tests/browser.py")} <= set(decision["dispatch"]))
        selected = [f for f in plan["fronts"] if f["id"] in decision["dispatch"]]
        self.assertTrue(any("build" in f["roles"] for f in selected))

    def dependency_fixture(self):
        parts = [part("generated/types.py"), part("generated/values.py"),
                 part("other/slow.py", module="shipping"),
                 part("src/join.py", needs={"generated/types.py": REASON,
                                           "generated/values.py": REASON}),
                 part("src/after_types.py", needs={"generated/types.py": REASON}),
                 part("src/final.py", needs={"src/join.py": REASON})]
        self.prepare(parts, slots=4)
        return self.compose()

    def test_each_real_dependency_releases_only_its_own_incremental_work(self):
        plan = self.dependency_fixture()
        ids = {file: self.owner(plan, file) for file in (
            "generated/types.py", "generated/values.py", "other/slow.py",
            "src/join.py", "src/after_types.py", "src/final.py")}
        state = self.state(plan)
        first = self.dispatch(plan, state)
        self.assertEqual(set(first["dispatch"]), {ids[file] for file in (
            "generated/types.py", "generated/values.py", "other/slow.py")})
        for fid in first["dispatch"]:
            state["fronts"][fid] = {"status": "running", "pool": "subagent", "instance": fid}
        state["fronts"][ids["generated/types.py"]] = {"status": "completed"}
        refill = self.dispatch(plan, state)
        self.assertEqual(refill["dispatch"], [ids["src/after_types.py"]])
        self.assertIn(ids["src/join.py"], refill["blocked"])
        state["fronts"][ids["generated/values.py"]] = {"status": "completed"}
        refill = self.dispatch(plan, state)
        self.assertIn(ids["src/join.py"], refill["dispatch"])
        self.assertIn(ids["src/final.py"], refill["blocked"])
        join = next(f for f in plan["fronts"] if f["id"] == ids["src/join.py"])
        self.assertEqual(set(join["dependency_evidence"]), set(join["depends_on"]))

    def test_failed_delivery_blocks_descendants_but_not_independent_work_or_retry(self):
        plan = self.dependency_fixture()
        types = self.owner(plan, "generated/types.py")
        values = self.owner(plan, "generated/values.py")
        state = self.state(plan)
        state["fronts"] = {types: {"status": "failed"}, values: {"status": "completed"}}
        result = self.dispatch(plan, state)
        self.assertIn(self.owner(plan, "other/slow.py"), result["dispatch"])
        for file in ("src/join.py", "src/after_types.py", "src/final.py"):
            self.assertIn(self.owner(plan, file), result["blocked"])
        state["fronts"][types] = {"status": "pending"}
        self.assertIn(types, self.dispatch(plan, state)["dispatch"])

    def test_dozens_of_deliveries_drain_without_loss_overbooking_or_false_barriers(self):
        parts = []
        for n in range(1, 31):
            build = part(f"src/m{n}/rule.py", "build", (n,), module=f"m{n}")
            if n > 1:
                build["needs"] = {f"src/m{n - 1}/rule.py": REASON}
            parts.extend([build, part(f"tests/test_m{n}.py", "test", (n,), module=f"m{n}")])
        self.prepare(parts, numbers=range(1, 31), slots=6)
        plan = self.compose()
        self.assert_ownership(plan, parts)
        state = self.state(plan, native=3, cli=3)
        delivered = set()
        for _ in range(len(parts) + 1):
            result = self.dispatch(plan, state)
            pending = {f["id"] for f in plan["fronts"]} - delivered
            expected_ready = {f["id"] for f in plan["fronts"] if f["id"] in pending
                              and set(f["depends_on"]) <= delivered}
            self.assertEqual(set(result["ready"]), expected_ready)
            self.assertEqual(len(result["dispatch"]), min(len(expected_ready), 6))
            self.assertEqual(len(result["dispatch"]), len(set(result["dispatch"])))
            if not pending:
                self.assertEqual(result["dispatch"], [])
                break
            self.assertTrue(result["dispatch"], "A valid DAG must continue making progress")
            for fid in result["dispatch"]:
                self.assertNotIn(fid, delivered)
                delivered.add(fid)
                state["fronts"][fid] = {"status": "completed"}
        self.assertEqual(delivered, {f["id"] for f in plan["fronts"]})

    def test_external_occupancy_and_restricted_pool_matching_use_both_backends(self):
        self.prepare([part("src/a.py"), part("src/b.py")], slots=2)
        plan = self.compose()
        flexible, restricted = [f["id"] for f in plan["fronts"]]
        state = self.state(plan, native=2, cli=1)
        state["pools"]["subagent"]["occupied"] = 1
        state["fronts"][restricted] = {"status": "pending", "pool": "subagent"}
        result = self.dispatch(plan, state)
        self.assertEqual({a["front"]: a["pool"] for a in result["assignments"]},
                         {flexible: "codex-exec", restricted: "subagent"})
        self.assertEqual(result["capacity"]["external_occupied"], 1)

    def test_check_detects_inventory_policy_and_plan_drift_without_rewriting(self):
        self.prepare([part("src/rule.py")])
        original = self.compose()
        self.assertEqual(self.command(COMPOSE, self.feature, "--check").returncode, 0)
        changes = [self.feature / "work.json", self.root / ".tlc.json", self.feature / "plan.md"]
        for path in changes:
            with self.subTest(source=path.name):
                before = path.read_bytes()
                if path.suffix == ".json":
                    value = json.loads(before)
                    if path.name == "work.json":
                        value["contract"] += " Changes require an explicit approval."
                    else:
                        value["slots"] += 1
                    self.write(path, value)
                else:
                    path.write_text(before.decode().replace("value 1", "value 100"), encoding="utf-8")
                target_before = (self.feature / "parallel.json").read_bytes()
                result = self.command(COMPOSE, self.feature, "--check")
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual((self.feature / "parallel.json").read_bytes(), target_before)
                path.write_bytes(before)
        self.assertEqual(json.loads((self.feature / "parallel.json").read_text()), original)

    def test_failed_composition_preserves_existing_target_and_execution_lock(self):
        self.prepare([part("src/rule.py")])
        self.compose()
        target = self.feature / "parallel.json"
        before = target.read_bytes()
        self.write(self.feature / "execution.json", {"runs": []})
        self.assertNotEqual(self.command(COMPOSE, self.feature).returncode, 0)
        self.assertEqual(target.read_bytes(), before)
        (self.feature / "execution.json").unlink()
        self.write(self.feature / "work.json", {"parts": []})
        self.assertNotEqual(self.command(COMPOSE, self.feature).returncode, 0)
        self.assertEqual(target.read_bytes(), before)

    def test_invalid_inventories_are_rejected_without_creating_a_plan(self):
        baseline = [part("src/rule.py")]
        cases = {
            "missing test coverage": [part("src/rule.py", "build")],
            "missing build coverage": [part("tests/rule.py", "test")],
            "unknown criterion": [part("src/rule.py", ac=(2,))],
            "duplicate criterion": [part("src/rule.py", ac=(1, 1))],
            "boolean criterion": [part("src/rule.py", ac=(True,))],
            "duplicate owner": baseline + copy.deepcopy(baseline),
            "case collision": baseline + [part("SRC/RULE.PY")],
            "ancestor overlap": [part("src/rule"), part("src/rule/child.py")],
            "unknown producer": [part("src/rule.py", needs={"src/missing.py": REASON})],
            "self dependency": [part("src/rule.py", needs={"src/rule.py": REASON})],
            "cycle": [part("src/a.py", needs={"src/b.py": REASON}),
                      part("src/b.py", needs={"src/a.py": REASON})],
            "vague split": [dict(part("src/rule.py"), split="same module")],
            "invalid size": [dict(part("src/rule.py"), size="huge")],
            "invalid role": [dict(part("src/rule.py"), role="review")],
            "unknown field": [dict(part("src/rule.py"), command="never execute")],
        }
        for name in ("../escape.py", "/tmp/escape.py", "src/../escape.py", ".env",
                     "src/secret.pem", "AGENTS.md", "src\\escape.py", "src/*.py"):
            cases["unsafe " + name] = [part(name)]
        for name, parts in cases.items():
            with self.subTest(case=name):
                self.prepare(parts)
                result = self.command(COMPOSE, self.feature)
                self.assertNotEqual(result.returncode, 0)
                self.assertFalse((self.feature / "parallel.json").exists())

    def test_all_global_criteria_need_both_build_and_test_coverage(self):
        self.prepare([part("src/create.py", "build", (1, 2)),
                      part("tests/create.py", "test", (1,))], numbers=(1, 2))
        self.assertNotEqual(self.command(COMPOSE, self.feature).returncode, 0)
        self.prepare([part("src/create.py", "build", (1, 2)),
                      part("tests/create.py", "test", (1, 2))], numbers=(1, 2))
        plan = self.compose()
        self.assertEqual(plan["criteria"], [1, 2])
        for role in ("build", "test"):
            covered = {ac for front in plan["fronts"] if role in front["roles"]
                       for ac in front["criteria"]}
            self.assertEqual(covered, {1, 2})

    def test_criteria_ignore_fenced_examples_and_keep_global_numbers_across_sections(self):
        text = ("# Orders\n## Criteria\n1. Orders SHALL return 201.\n"
                "```text\n99. Example SHALL be ignored.\n```\n"
                "## Other\n50. Documentation SHALL be ignored.\n"
                "## User Stories\n2. Updates SHALL return 200.\n")
        self.prepare([part("src/rule.py", ac=(1, 2))], numbers=(1, 2), text=text)
        self.assertEqual(self.compose()["criteria"], [1, 2])

    def test_global_criterion_numbers_must_be_consecutive(self):
        self.prepare([part("src/rule.py", ac=(1, 3))], numbers=(1, 3))
        self.assertNotEqual(self.command(COMPOSE, self.feature).returncode, 0,
                            "The composition contract requires consecutive global AC numbers")

    def test_duplicate_json_keys_and_malformed_policy_are_rejected(self):
        cases = ["{\"slots\": 2, \"slots\": 4, \"reason\": \"measured slots\"}",
                 "{\"slots\": true, \"reason\": \"The host reserves slots for this local experiment.\"}",
                 "{\"slots\": 0, \"reason\": \"The host reserves slots for this local experiment.\"}",
                 "[]", "{invalid"]
        for value in cases:
            with self.subTest(policy=value):
                self.prepare([part("src/rule.py")])
                (self.root / ".tlc.json").write_text(value, encoding="utf-8")
                self.assertNotEqual(self.command(COMPOSE, self.feature).returncode, 0)
                self.assertFalse((self.feature / "parallel.json").exists())

    def test_invalid_dispatch_snapshots_fail_closed(self):
        plan = self.dependency_fixture()
        a = self.owner(plan, "generated/types.py")
        b = self.owner(plan, "generated/values.py")
        dependent = self.owner(plan, "src/join.py")
        base = self.state(plan)
        cases = []
        for field, value in (("owner", ""), ("shared_budget", True), ("shared_budget", 5),
                             ("fronts", {"Unknown": {"status": "pending"}})):
            state = copy.deepcopy(base)
            state[field] = value
            cases.append(state)
        for row in ({"status": "missing"}, {"status": "running"},
                    {"status": "pending", "pool": "unknown"}):
            state = copy.deepcopy(base)
            state["fronts"][a] = row
            cases.append(state)
        state = copy.deepcopy(base)
        state["fronts"] = {fid: {"status": "running", "pool": "subagent", "instance": "duplicate"}
                           for fid in (a, b)}
        cases.append(state)
        state = copy.deepcopy(base)
        state["fronts"][dependent] = {"status": "completed"}
        cases.append(state)
        state = copy.deepcopy(base)
        state["pools"]["subagent"]["occupied"] = 5
        cases.append(state)
        state = copy.deepcopy(base)
        state["pools"]["subagent"]["evidence"] = ""
        cases.append(state)
        for index, state in enumerate(cases):
            with self.subTest(case=index):
                self.dispatch(plan, state, valid=False)

    def test_reduced_policy_budget_needs_a_separate_reason_and_respects_pool_zero(self):
        self.prepare([part(f"src/rule_{i}.py") for i in range(4)], slots=4)
        plan = self.compose()
        state = self.state(plan, native=0, cli=4)
        state["shared_budget"] = 2
        self.dispatch(plan, state, valid=False)
        state["budget_reason"] = "Two slots are reserved for an independent release review."
        decision = self.dispatch(plan, state)
        self.assertEqual(len(decision["dispatch"]), 2)
        self.assertTrue(all(a["pool"] == "codex-exec" for a in decision["assignments"]))


if __name__ == "__main__":
    unittest.main()
