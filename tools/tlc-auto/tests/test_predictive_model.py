"""Synthetic outcomes for the optional first wave. All checks still run."""
import json
import sys
import unittest

from test_paths import SKILLS
sys.path.insert(0, str(SKILLS/'tlc-implement/scripts'))
from predictive_model import evaluate, predict


TESTS = list("abcdefghi")


def row(revision, changed="x", failures="", tests=TESTS):
    return dict(revision=str(revision), changed=list(changed),
                results={test: test not in failures for test in tests})


class PredictiveModel(unittest.TestCase):
    def test_cold_history_and_unknown_changes_include_everything(self):
        history = [row(1), row(2), row(2)]
        for samples, paths in [(history, "x"), (history + [row(3)], "z"),
                               (history + [row(3)], "")]:
            plan = predict(samples, list(paths), TESTS)
            self.assertTrue(plan["cold"])
            self.assertCountEqual(plan["selected"], TESTS)
            self.assertEqual(set(plan["scores"]), set(TESTS))

    def test_relevant_failures_rank_first_and_threshold_can_exceed_top_third(self):
        history = [row(i, "xy", "efgh") for i in range(5)]
        history += [row(i, "z", "abcd") for i in range(5, 10)]
        history += [row(10, "x"), row(11, "z")]
        x = predict(history, ["x"], TESTS)
        z = predict(history, ["z"], TESTS)
        self.assertFalse(x["cold"])
        self.assertGreater(x["scores"]["e"], x["scores"]["a"])
        self.assertGreater(z["scores"]["a"], z["scores"]["e"])
        self.assertTrue(set("efgh").issubset(x["selected"]))
        self.assertNotIn("i", x["selected"])
        self.assertEqual(x, predict(history, ["y", "x", "x"], reversed(TESTS)))

    def test_rare_critical_unseen_and_last_failure_are_always_included(self):
        history = [row(i, tests=TESTS[:-1]) for i in range(20)]
        history.extend([row(i, failures="abcdef", tests=TESTS[:-1]) for i in range(20, 25)])
        history.extend([row(25, failures="h"), row(26, tests=["b"])])
        plan = predict(history, ["x"], TESTS + ["j", "j"], critical=["g", "absent"])
        self.assertTrue(set("ghij").issubset(plan["selected"]))
        self.assertNotIn("absent", plan["selected"])
        self.assertNotIn("g", predict(history, ["x"], TESTS)["selected"])
        self.assertNotIn("h", predict(history + [row(27)], ["x"], TESTS)["selected"])
        self.assertEqual(len(set(plan["selected"])), len(plan["selected"]))
        self.assertTrue(all(0 <= s <= 1 for s in plan["scores"].values()))
        json.dumps(plan, allow_nan=False)

    def test_null_labels_are_not_training_results(self):
        data = row(1)
        data["results"]["a"] = None
        with self.assertRaises(ValueError):
            predict([data], ["x"], TESTS)
        with self.assertRaises(ValueError):
            evaluate([data])

    def test_walk_forward_counts_missed_tests_and_changes_separately(self):
        history = [row(i) for i in range(3)]
        # All scores tied, so a,b,c precede d..i. No peeking at the first failure.
        history += [row(3, failures="i"), row(4, failures="hi")]
        stats = evaluate(history)
        self.assertEqual(stats["revisions"], 5)
        self.assertEqual(stats["cold_revisions"], 3)
        self.assertEqual(stats["tests"], 45)
        self.assertLess(stats["selection_rate"], 1)
        self.assertEqual(stats["selection_rate"], stats["selected"] / 45)
        self.assertEqual(stats["failed_changes"], 2)
        self.assertEqual(stats["missed_changes"], 1)
        self.assertEqual(stats["change_recall"], 0.5)
        self.assertEqual(stats["failed_tests"], 3)
        self.assertEqual(stats["missed_tests"], 2)
        self.assertEqual(stats["test_recall"], 1/3)
        self.assertEqual(stats, evaluate(history + [row(3), row(4, failures="a")]))

    def test_zero_failures_cannot_establish_recall(self):
        for history in ([], [row(i) for i in range(5)]):
            stats = evaluate(history)
            self.assertIsNone(stats["test_recall"])
            self.assertIsNone(stats["change_recall"])
            json.dumps(stats, allow_nan=False)
        self.assertIsNone(evaluate([])["selection_rate"])
