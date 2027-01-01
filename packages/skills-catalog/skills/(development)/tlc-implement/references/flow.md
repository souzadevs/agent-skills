# One integration pivot through staging

Use this policy only for a project adopting `develop-mix` → `develop-preview` → `homologacao` on GitHub. It requires the project workflow below, Git, Python 3.12 and GitHub CLI for remote reads. Local work and publication have separate authority. Keep the ordinary [single-plan runner](automatic.md) for unrelated projects. Tiny Intent tickets retain their single-front route. Integrate those under the same owner, pause other target updates and require the same CI and live receipt. Never fabricate a second plan or a feed entry for prior work.

## Register work once

One coordinator owns the clean local `develop-mix` checkout and its ledger. Use the project copies of tlc-plan and tlc-implement. Additional skills supply techniques within the assigned role. Keep one contract, one assignment per writer and an independent verifier. No nested schedulers. Resolve already answered questions from evidence. Provide the necessary versioned references and local engineering rules in the shared contract before freezing. Offline authors have no user configuration, outside files, delegation or web access.

For each independently releasable plan prepare a separate ordinary local clone of the pivot at its exact SHA. Use matching checkout filters and line endings. Keep the clone on a detached candidate or a local composition branch. Avoid a separate remote branch per worker. No shared index, database, port or fixture. Prepare and validate the real plan, work.json, generated parallel.json and frozen checks there. Keep exclusive resources in the same plan or order their users explicitly. Only filenames and declared edges are machine-visible. The operator must include other resource conflicts.

Write the private file `.git/tlc-flow.json` on the pivot. Example shape, with illustrative capacity and paths only:

~~~json
{
  "repository": "owner/repo",
  "slots": 4,
  "max_pending": 3,
  "open": true,
  "plans": {
    "orders": {"checkout": "/work/orders", "needs": []},
    "labels": {"checkout": "/work/labels", "needs": []},
    "balances": {"checkout": "/work/balances", "needs": ["orders"]}
  }
}
~~~

Use absolute paths, including a drive on Windows. Preserve admitted entries, their checkouts and the ledger `.git/tlc-flow-state.json`. While open, append fully prepared plans atomically. Set `open` to false to finish after runnable work drains. With a closed inventory, rerun after external progress. Keep this inventory private and archive the whole delivery window when complete.

### Register independent work

Omitting `max_pending` selects 3. An explicit project limit still wins. To raise an existing window, let the current run drain without interrupting authors. Back up the private inventory and ledger, update only `max_pending` between runs under the queue and coordinator locks, then resume the same queue. Preserve the slot budget and in-flight evidence.

From the pivot, start with `"plans": {}` or keep the current inventory. Register each prepared checkout through the same entry point. For example, with `runner=.agents/skills/tlc-implement/scripts/flow.py`:

~~~sh
python3 -B "$runner" --enqueue orders /work/orders --dry-run
python3 -B "$runner" --enqueue orders /work/orders
python3 -B "$runner" --enqueue labels /work/labels
python3 -B "$runner" --enqueue balances /work/balances --needs orders
~~~

Registration uses the coordinator lock and an atomic inventory replacement. It does not open a second queue or write to the ledger. A dry run reports the dependencies and reserved capacity without registering the plan. An open runner picks up additions. If closed, use the same coordinator's next `--run`.

Earlier writers precede later readers and writers on overlapping paths. A later writer also waits for earlier readers. Shared read-only inputs do not serialize work. Repeat `--needs PLAN` for contracts or exclusive resources outside the graph. Never add the last plan as a prerequisite just because it ran first. A missing input may be registered when a pending ancestor produces it. Refresh the clean checkout on the new pivot before dispatch. Input existence and hashes are checked again.

Size independent increments so several fit the shared slots. During review keep preparing other isolated plans. The pending limit includes work waiting for confirmation. Do not count registration or staging as a functional delivery.

- Order by integration priority. Declare all cross-plan predecessors, including read-after-write and successive edits. A shared file passes to a new owner only on the reviewed pivot with matching bytes. Resolve missing order, cycles or a stale base before resubmitting. Refresh an unstarted checkout against the latest pivot without disturbing its local plan.
- Choose `slots` from the capacity actually free after other work and reviews, within the project ceiling. The coordinator bounds simultaneous authors using the maximum dependency antichain of each plan, capped by remaining fronts and policy. It skips jobs that cannot fit and rechecks as work finishes. The reservation is conservative. An individual graph wider than the entire budget needs a smaller releasable cut or verified capacity. The existing `max_sessions` and timeout apply within each plan. Honor any smaller shared account budget across the window separately. Never add up host capacity across plans.
- `max_pending` bounds admitted outcomes through confirmed staging. It includes partial runs, staged work, verification and deploy. Stop starting new work at the limit. Drain review and integration first. Choose the limit from measured delivery capacity. Keep the author and deployment bottlenecks visible separately.

## Run and integrate continuously

From the pivot, use `python3 -B .agents/skills/tlc-implement/scripts/flow.py` with the following options. Windows uses `py -3 -B`. Keep the coordinator available while writers run.

1. `--run` calls the existing runner for admitted plans. Supply `--accept ABSOLUTE_PYTHON_PATH` for dependencies within a plan. The trusted checker must cover every admitted front. Stop on an ambiguous contract. Never run a second author queue for that window. `--run --auto-land` additionally allows reviewed local fast-forwards when local integration is authorized. With permission to read GitHub, add `--observe` to check for the latest successful staging run at 30-second intervals while open. These flags never publish.
2. As each plan stages, inspect it. Bring its clean source base forward to the pivot before importing. Preserve the plan and journal. Run the [apply, integration and verification steps](automatic.md). Commit the actual candidate under project rules before proofs. Keep generated review records beside the plan. Rerun affected checks and independent review against the exact cumulative commit. Archive superseded evidence. Do not commit over the reviewed SHA. Never publish private evidence.
3. Use `--land PLAN` for explicit integration or let auto-land do it. The locked gate validates current proof and review records, the frozen graph, ownership, clean inputs, file hashes and fast-forward ancestry. A divergent candidate stays pending. Recompose the existing work against the latest pivot, check cumulative contracts and obtain fresh evidence. Do not restart independent authors. Retain the prior owner's SHA and receipts as history.
4. Keep only one unconfirmed release on the pivot. If publication is explicitly authorized, the coordinator checks the destination, full delta and current remote base and publishes just that validated commit to `develop-mix` without force. Withhold publication under any local-only restriction. Deploy via the authorized project pipeline. Continue unrelated authorship within the pending limit.
5. Use `--confirm RUN_ID` or observation. GitHub must report the latest successful `.github/workflows/tlc-hml.yml` for this repo, branch, SHA and attempt. Both remote refs must match. Require exactly one unexpired artifact `tlc-hml-SHA` containing `receipt.json` with schema 1, environment homologacao, status success, full sha, run_id and run_attempt as strings, distinct immutable api_image and app_image IDs, health and smoke true. Trust depends on protected source, workflow and environment. The workflow must check the running images and functional smoke before issuing this receipt.
6. `--status` reads cached evidence only. It and a drained run return 0 for a fully confirmed window at the current pivot, 1 while unfinished, 2 on invalid input. This is the last observed deployment. Recheck live state after any external changes. Local `status.py` continues to report verification alone. Report human acceptance separately.

## Coordinator maintenance

Only a coordinator explicitly asked to update the project TLC may include a reviewed upgrade with a real product increment. Author ownership and protected-path checks remain unchanged. Keep the coordinator's clean tooling checkout separate from the pivot and all product checkouts. Verify the release origin, inspect its entire diff and run the tooling tests independently before using its code.

1. Use the full `BASE..RELEASE` commit IDs from a tooling-only branch. The diff must include the runner and be confined to `.agents/skills/tlc-implement/` and the root `AGENTS.md`. The policy and skill on the pivot must exactly match the base. All existing product work stays under its original contract.
2. After importing the real product work, the coordinator composes the exact approved tooling changes in the isolated candidate. Commit before collecting proofs. Recheck product and tooling on this cumulative revision. The independent reviewer must verify both changes and add the single line `**TLC**: BASE..RELEASE` with the actual IDs to `verification.md` before attaching the review.
3. From the pivot, run the coordinator's separate clean release copy of `flow.py` with `--land PLAN --with-tlc BASE..RELEASE`. Normal staging policy still applies. Only if authorized, add `--defer-preview EXACT_PENDING_SHA` for development. The gate compares the Git tree and policy at both ends. The ledger records `tooling_range` separately. No worker receives write permission over tooling. There is no automatic upgrade or deployment.

### Include an independently verified test correction

When an existing regression test declared as an input needs its own correction, leave the staged plan and author receipts intact. Keep the small Intent in a separate clean clone, one commit directly on the current pivot. It may change only one existing regular `tests/**/name.test.ext` file or an existing direct `api/tests/<kebab-name>.mjs` suite importing and calling `node:test` before and after the correction. No other outstanding plan may read or write it. Validate its checks, proofs and independent review with the standard single-front process and attach the review with `record_review.py`.

Compose that exact test into the candidate and rerun the cumulative checks. The independent candidate reviewer must assess the correction and include the line `**Test-Intent**: FEATURE FULL_COMMIT_SHA` with the actual values in `verification.md` before recording the new review. From the pivot, add `--with-test-intent /absolute/clone/.specs/features/FEATURE` to the manual `--land PLAN` command. The coordinator checks the parent, paths, evidence and Git blob, then records the separate contribution and its hash for later readers. This option may accompany a reviewed tooling update. It never changes an author's frozen scope.

## Recover without losing work

- If just one author explicitly reported `BLOCKED` because an example or explanation was missing, a coordinator may supply reviewed context with `--run --retry PLAN --clarify FRONT /absolute/note.md` and the original acceptance hook, if any. Use a plain UTF-8 Markdown note of 40–32768 bytes without secrets. Never use it to change product decisions, files, dependencies, checks or permissions. A change of scope needs a new plan. Stop the existing watcher cleanly first. Refresh the checkout to the pivot without touching the original inputs or evidence. Only a clean refusal without a prior retry, with every sibling accepted and enough session budget, qualifies. The coordinator verifies the old receipts before admission, reserves one author slot, snapshots the note privately and records its SHA-256 in the ledger and execution evidence. Review the explanation alongside the resulting work. No automatic retry or additional coordinator is allowed.
- For explicitly authorized development-only work while staging is deferred, the coordinator may use `--land PLAN --defer-preview EXACT_PENDING_SHA` for a staged, reviewed, cumulative candidate on the current pivot. Verify that the project permits deferral first. This is a local fast-forward only. The previous row records `supersession: preview-deferred` and its successor. One cumulative preview remains pending, no health receipt is created, and automatic landing never chooses deferral. Normal confirmation still requires a real staging receipt. Do not use deferral to address a failed release.
- To register a repair, add `--repair-of PENDING_PLAN` to `--enqueue`. If the repair would also wait on unlanded work, reconcile the affected plans first. Preserve active writers and their evidence. Registration refuses this deadlock without modifying the queue.

- Inspect the execution, logs and accepted receipts before retrying. Stop the watcher cleanly, confirm no active owner and use `--run --retry PLAN` for preflight failures without artifacts or an eligible technical interruption. Refresh to the current pivot first. The runner checks ancestry, frozen inputs, prior acceptances and recovery budget. Prior automatic retries do not prevent technical recovery when sufficient sessions remain. Count each previous launch and reserve only the remaining authors. Changed drafts or receipts stop recovery. Never erase evidence after a partial crash. Resolve ambiguous interrupted imports with the existing import journal.
- If staging fails, hold the release. Verify recovery and retry the same SHA when possible. For a required cumulative correction, preserve the failed release and register a new plan that directly depends on it. Include every affected original criterion and regression proof. `--run --repair PLAN` lets this correction share the stalled release's pending slot. `--land PLAN --replace-failed OLD_SHA` requires the current failed SHA. Use only after failure is confirmed and correction authorized. Only a confirmed cumulative successor closes this chain. Count a replaced SHA separately as superseded, never as a healthy deployment.
- Reconcile [delivery metrics](delivery.md) with the ledger's ready, admission, stop, landing and confirmation times. Confirmation includes polling delay. A recorded admission is no proof of an active session. Keep outages, retries, unresolved approvals and unknown intervals visible.
