# Program the full scope, then validate

This is the default for new work. One coordinator owns the same inventory, scheduling window, author budget, locks and receipts in both phases. A program snapshot has **zero** acceptance credit.

Use the commands below only with the [shared flow](flow.md). In other projects keep the existing runner. Apply the same order manually, retaining focused results per criterion and all required final checks. A single ticket goes to verification as soon as its programming is complete. Never invent a branch, adapter or additional requirement to use this policy.

### Explicit incremental option

When the owner requests validation per increment or the project requires it, run `--run --incremental --pipeline ABS_FULL_JSON` for each invocation, including retries. This preserves per-plan proofs and independent reviews. For an existing incremental queue, add this flag before the first run after upgrading. Preserve its ledger and previous evidence. Never switch a parked programming chain into incremental mode. Finish or reconcile the original work first.

Without a mode flag, `--run --pipeline` is equivalent to `--run --code-first --pipeline`. A missing unit adapter stops programming. Supply the missing check instead of silently changing modes. Bare `--run` without a profile retains its existing authoring behavior.

## Transition

Let running commands and reviews finish. Preserve the active ledger, evidence, rejected drafts, local extensions and all isolated checkouts. Use a clean, independently checked copy of these scripts at the next coordinator invocation. Never start a second queue. Reconcile existing verified or failed attempts using their original gates before changing mode. Authoring and test design can continue independently. Do not convert a pending review into a unit receipt.

Inventory every in-scope ID, including unfinished and blocked work, and record the plan key and expected tests for each. The CLI checks registered plans only. The coordinator reconciles the list against the requirements before closing registration. For every ID report programmed SHA, focused result, required final checks and verified SHA separately. Never advance an acceptance matrix from a coding receipt.

## Programming

Use a private absolute pipeline profile outside every checkout. Paths below are illustrative. The prepare adapter only composes and commits the owned changes on the supplied base. It must safely handle a prior applied attempt. The unit adapter runs isolated function tests and quick type/compile checks, writes actual results to stdout and returns nonzero on failure. Author hooks must also stay focused. Defer regression, database integration, browser, native, visual, E2E and staging. Review adapter contents before enabling them.

```json
{"plans":{"billing":{"owner":"integrator","prepare":"/private/prepare.py","unit":"/private/unit.py"}}}
```

From the coordinator checkout, replace SCRIPT with the absolute path to this skill's scripts/flow.py. On Windows substitute `py -3` for `python3` and use native absolute paths.

```text
python3 -B SCRIPT --run --pipeline ABS_CODING_JSON
python3 -B SCRIPT --status
```

Use existing --accept or --deferred-tip only when applicable. New admissions need a configured adapter. Register additional plans through the same --enqueue path and refresh the profile between coordinator invocations. A successful unit check pins a private refs/tlc/programmed/SHA commit. The ledger stays staged with pipeline.status=programmed and a program record. This releases one admission slot and makes the cumulative bytes available to successors. It creates no proofs, release receipt or shared branch update. Keep local space for candidates. Exit 1 means pending, including a fully programmed scope. Inspect --status for blocked items. Exit 2 signals invalid invocation or state.

On focused failure, fix the private checkout within the contract and repeat with --retry-checks PLAN. If another independent candidate advanced the coding chain, reconcile its private tip into the failed checkout first, preserving both histories. Resolve conflicts under the original ownership. Never discard a failed receipt to free space.

## Final checks

The coordinator starts this phase explicitly as soon as programming is complete. Continue without waiting for another user request. First account for all required IDs and reconcile any private work with the registered plans. An empty queue or a count of local files cannot establish coverage.

After the entire authorized scope is programmed, close the inventory (open=false), ensure no pending authors, and give each plan the existing full pipeline adapters. The final candidate also requires a regression adapter running the cumulative regression and E2E suite against that exact combined SHA. Retain applicable platform proofs and review roles. The trusted adapter must fail on missing evidence and print results. Never use a placeholder command to pass. Host access, deployment and branch authorizations remain separate.

```json
{"plans":{"billing":{"owner":"integrator","prepare":"/private/prepare.py","tests":"/private/integration.py","technical":"/private/review.py","visual":"/private/visual.py","regression":"/private/regression-e2e.py","parallel_runs":"/private/resources.json","critical":["payment"]}}}
```

```text
python3 -B SCRIPT --run --final-checks --pipeline ABS_FINAL_JSON
python3 -B SCRIPT --prediction-metrics
```

### Parallel final checks

In the private final profile, add `"validation_resources":["db-a","api-4101","files-a","android-1"]` to the first plan and list the actual exclusive resources of each following plan. Provision isolation first. Include databases, services, ports, writable caches, fixtures, devices, review capacity and any cumulative suite dependencies. The scheduler reserves names, it cannot provision or discover shared infrastructure. Use the same name for the same resource everywhere. Omit the field for any plan whose isolation is uncertain.

With one `--final-checks` invocation the coordinator validates consecutive candidates concurrently until a resource overlaps, a profile or declaration is missing, or the smaller of four, slots and max_pending is reached. Resource names ignore case. Each plan reserves one place or its configured `parallel_runs` worker count and all nested resource names. A single plan retains its existing internal concurrency. Budget the separate review processes too. Unannotated profiles remain serial across plans.

Each checkout already contains its predecessors. Run all tests, proofs and independent reviews on the exact candidate. Run full regression and E2E only on the last cumulative SHA, even when it finishes early. Keep the pivot fixed until the window drains. A successor marked `checked` holds private evidence only. Always write to `TLC_REPORT`. The coordinator attaches that review only when the exact predecessor has landed and the hashes still match.

Integrate one reviewed SHA at a time with the existing authorized `--land` or `--auto-land` gates. Preserve preview and confirmation rules. Repeat the final invocation for remaining windows. A failed candidate blocks itself and every successor. Keep discarded attempts private. On unchanged transient failure use `--retry-checks PLAN` at the head of the chain. For a code defect, commit the correction on the failed private candidate, reconcile every unlanded successor in order on the corrected parent, and retain ancestry to each original SHA. Then use `--run --code-first --pipeline ABS_CODING_JSON --reprogram FAILED_PLAN`. It reruns focused checks and archives the prior receipts. Repeat `--final-checks`. Divergent histories, changed contracts, existing attached reviews or unrelated changes require independent reconciliation.

## Prediction and limitations

During final proofs, the coordinator learns from complete named Run results under .git/tlc-predictive.json. It stores up to 256 unique revisions, with hashed paths and commands and pass/fail only. The first complete result wins. Commands containing volatile absolute paths can remain cold. Keep stable Run commands where possible. No application data or remote inference.

This local adaptation of [predictive test selection](https://arxiv.org/abs/1810.05286) uses past failure frequency on shared paths, smoothed toward the overall frequency. It prioritizes the top third and scores at least 0.25, plus named critical groups, last failures and groups with fewer than three comparable samples. Thresholds are uncalibrated. Monitor proofs.log for early signals. Priorities only break ties between ready groups with declared independent resources. With no resources, preserve order. Undeclared commands, conflicts, aliases, builds and proof markers retain their constraints. Bad history falls back to ordinary full execution. All proofs run regardless of prediction.

Use --prediction-metrics for chronological replay of model selection, missed failures and changes, and recall before critical overrides. Undefined rates remain null. Check predictive-result.json in the private attempt for actual selection counts. Measure time to first failure and time to verified delivery separately. This scheduling policy does not promise cost reduction or reproduce another organization's model.
