"""Order a first wave of final checks. Selection never certifies a revision.

This small local model combines a risk cutoff with a top count. The constants
are initial heuristics, not measured recall targets. Train only on complete
attempts in execution order. Each revision contributes at most one vote per
test even if multiple changed paths overlap, or a retry later turns green.
"""
from collections import defaultdict


MIN_SAMPLES = 3
RISK_CUTOFF = 0.25


class _History:
    def __init__(self):
        self.seen = set()
        self.paths = defaultdict(set)
        self.ran = defaultdict(set)
        self.failed = defaultdict(set)
        self.last_failed = set()

    def learn(self, row):
        revision = row["revision"]
        if revision in self.seen:
            return
        self.seen.add(revision)
        for path in row["changed"]:
            self.paths[path].add(revision)
        for test, passed in row["results"].items():
            if type(passed) is not bool:
                raise ValueError("expected a boolean test outcome")
            self.ran[test].add(revision)
            if passed:
                self.last_failed.discard(test)
            else:
                self.failed[test].add(revision)
                self.last_failed.add(test)

    def rank(self, changed, tests, critical):
        related = set()
        for path in changed:
            related.update(self.paths.get(path, ()))
        cold = len(related) < MIN_SAMPLES
        required = set(critical) | self.last_failed
        scores = {}
        for test in sorted(set(tests)):
            ran, failed = self.ran[test], self.failed[test]
            n = len(related & ran)
            # Shrink the local failure rate towards a Laplace-smoothed
            # all-path rate using two pseudo-observations.
            prior = (len(failed) + 1) / (len(ran) + 2)
            risk = (len(related & failed) + 2 * prior) / (n + 2)
            scores[test] = risk
            if n < MIN_SAMPLES or risk >= RISK_CUTOFF:
                required.add(test)
        ranked = sorted(scores, key=lambda key: (-scores[key], key))
        top = (len(ranked) + 2) // 3
        selected = [t for i, t in enumerate(ranked) if i < top or t in required]
        return dict(selected=selected, scores=scores, cold=cold)


def predict(history, changed, tests, critical=()):
    """Return ranked selected IDs, per-test risk scores and cold-start state.

    Rows contain revision, changed path IDs, and results {test ID: passed}.
    Supply strictly earlier revisions, oldest first. Unknown, critical and
    last-failed tests always enter the first wave. IDs are opaque strings.
    """
    model = _History()
    for row in history:
        model.learn(row)
    return model.rank(changed, tests, critical)


def evaluate(history):
    """Walk forward once per distinct revision, including all cold starts.

    Selection rate counts selected test executions over all observed ones.
    Test recall counts selected failures. Change recall counts revisions with
    at least one selected failure among revisions with any failure. Undefined
    rates are None. This evaluates the model alone, without manual overrides.
    """
    model = _History()
    cold = tests = selected = failed = missed = broken = missed_changes = 0
    for row in history:
        if row["revision"] in model.seen:
            continue
        results = row["results"]
        plan = model.rank(row["changed"], results, ())
        first = set(plan["selected"])
        failures = {key for key, passed in results.items() if not passed}
        cold += plan["cold"]
        tests += len(results)
        selected += len(first)
        failed += len(failures)
        missed += len(failures - first)
        if failures:
            broken += 1
            missed_changes += failures.isdisjoint(first)
        model.learn(row)
    return dict(revisions=len(model.seen), cold_revisions=cold, tests=tests,
                selected=selected, failed_tests=failed, missed_tests=missed,
                failed_changes=broken, missed_changes=missed_changes,
                selection_rate=selected / tests if tests else None,
                test_recall=(failed - missed) / failed if failed else None,
                change_recall=(broken - missed_changes) / broken if broken else None)
