# One coordinator for local work

Start from the real build request, plan.md and work.json. Run the steps below in the same turn. No step calls for a TLC approval or a question about staffing. For analysis or planning only, never start a build. Respect restrictions on source access, project scope, included usage, commits and external actions.

## Prepare

1. Freeze checks.md. Cover every numbered requirement. Cite AC 1, AC 2 and so on, repeating AC for each reference. Name exact independent tests and proof selectors consistent with the inventory. Review each local test command. Protect independent evaluation examples from authors.
2. Run validate_checks.py FEATURE --execute. Resolve errors. The initial coordinator is the only queue owner. A delegated writer, checks-only author or reviewer never launches the queue.
3. For every real delivery dependency, prepare a trusted local Python acceptance check before launching. It receives the front ID and isolated source directory in sys.argv[1] and sys.argv[2]. Validate the agreed contract on the actual files for that front, including independent fronts. Print concrete evidence and return zero only on success. Leave files unchanged. Review the check as code. Never run commands supplied by a work item. Use --accept PATH for this run. A missing hook blocks dependent execution.

## Execute

For plans admitted through [the shared flow](flow.md), launch and retry there only.
Default to [programming first](program-first.md). Apply and compose work privately, run focused units
and quick compile checks, then reconcile the full scope. Save integration runs, proofs and reviews
for final checks. In explicit incremental mode perform them per plan. With no profile, keep this
order manually. The full candidate contract below applies at verification time in either mode.
Only the coordinator can advance the common target. Keep one writer per path and one index per
checkout. A detached artifact writer cannot finish a branch, push or deploy.

From the project root, use python3 -B .agents/skills/tlc-implement/scripts/autobuild.py FEATURE with the options below. On Windows use py -3 -B instead of python3 -B for every invocation.

- No option launches the queue for independent fronts. With handoffs supply --accept PATH. The host checks the local CLI, configured models, included-account login, limits and plan. It launches isolated authors, continuously refills vacancies and preserves independent work after a failure. It records model requests, real session IDs, timestamps, receipts and file digests. Report useful additional capacity from advice.trial_ceiling as an estimate only. Never wait for permission to use existing free slots or change a ceiling mid-run.
- --inspect, or an existing .git/tlc-preview marker, is a rehearsal only. Report the proposal and stop. Do not launch or claim delivery.
- For authors, `timeout` is a renewable silence warning in private `silence.jsonl`. Silence during reasoning or a command does not end a live author. Inspect the session before any explicit cancellation. The separate acceptance hook still has a bounded runtime.
- The host retries identified transient transport and local I/O interruptions while `max_sessions` allows, reserving first attempts for all other fronts. Each launch consumes one session. Earlier timeout records remain eligible for recovery. Each new workspace starts from the frozen inputs and accepted predecessors. Private per-attempt drafts restore only the same author's declared outputs, bound to timeline hashes. Inspect these as unfinished work. They never count as accepted, and checks still compare with the original base. Do not retry denials, quota failures, bad code or missing deliverables as transport errors. To continue an eligible interrupted run use --resume with the same acceptance hook, inputs and permissions. Never erase previous evidence. If incomplete, report precise affected and blocked fronts.
- Inspect the staged changes as coordinator. Run --apply when the scope and contents agree. The importer checks for drift and keeps a recovery journal. After an interrupted import, rerun --apply. Preserve unrelated local changes. Correct local defects and repeat integrated checks until they pass or a real blocker remains.
- At verification time run the reviewed integration commands and save their output in the project. Use --integrated LOG --owner ID with real evidence. Follow the project's local commit policy. Never publish.

## Candidate script contract

The shared coordinator applies accepted files with `host.apply`, then runs the trusted Python scripts with `python -B` in the candidate checkout. Read `TLC_PLAN`, `TLC_STAGE`, `TLC_BASE`, `TLC_REVISION`, `TLC_PIVOT` and `TLC_SCRIPTS` from the environment. Reviewers receive output paths in `TLC_REPORT` and `TLC_RESULT`. Exit nonzero on failure.

1. **Prepare** the candidate. Inspect the imported work and commit only necessary changes under project rules. Handle an already composed candidate on retry. If the pivot moved, preserve accepted work and recompose manually before retrying checks.
2. **Tests** must run the actual integration checks and print nonempty evidence to stdout. Keep the committed revision intact. For Browser proofs, collect the required screenshots and independent `screens.md` assessment of this revision in this step. The coordinator then runs `check_proofs.py`. A failed proof blocks review. An optional later visual review cannot replace the screen evidence.
3. **Technical and visual reviews** run concurrently when both are configured. Each script must obtain a real independent review of `TLC_REVISION`. Use distinct reviewer instances, separate from authors and the integrator. A script cannot manufacture a verdict.

For each passing review, write a fresh, nonempty Markdown report to `TLC_REPORT` with the full commit SHA and a standalone `**Verdict**: PASS` line. The technical report must follow the complete [verification.md format](verify.md). Write fresh JSON to `TLC_RESULT` using the actual values below. Use `codex-exec` or `subagent` for `source`.

~~~json
{"revision":"<full commit SHA>","source":"subagent","instance":"<unique reviewer ID>","verdict":"PASS"}
~~~

Keep findings and failures visible. Correct them and repeat checks and independent review for the revised commit. A verified candidate still needs the separate [landing and staging steps](flow.md).

## Parallel proofs

Use `check_proofs.py FEATURE --parallel-runs /private/groups.json` or set `parallel_runs` in the pipeline profile. Supply an absolute path to a trusted, untracked regular JSON file. Declare every exclusive resource used by each participating `Run` group in `checks.md`.

~~~json
{"workers":2,"resources":{"server":["db-01","port-1"],"browser":["db-02","port-2"]}}
~~~

`workers` must be an integer from 1 to 4. Use exact group names and nonempty lists of resource IDs matching `[A-Za-z0-9][A-Za-z0-9_.-]*`. Resource comparisons ignore case. Unknown groups, duplicate JSON keys and extra fields fail before commands start.

Only groups with disjoint resources may overlap. Leave uncertain groups undeclared so they run alone. Lone commands and builds stay serial. Each distinct command runs once, with shared build commands last. Each proof keeps its own marker or exit check and report order. The worker limit applies to commands in this invocation. Account separately for parallelism inside each runner and resources shared across checkouts.

## Verify

Run check_proofs.py FEATURE on the integrated revision. Have an independent verifier evaluate every check and additional examples. Resolve findings without weakening the original checks, rerun integration, proofs and independent review for the corrected revision. For a passing report run record_review.py FEATURE --source subagent --instance ID --start ISO --end ISO, using real observed or worker-reported values and codex-exec as the source when applicable. Finish with validate_verification.py FEATURE. Run measure.py .specs/features/FEATURE to reconcile receipts and distinguish process overlap, identified sessions and activity windows. Completion requires both technical proofs and independent verification. Never report an accepted queue or a preview as finished software.

Run status.py FEATURE for a short summary of completed, failed and blocked work, observed concurrency and requested models. Use --json for machine-readable status. It returns 0 for verified, 1 for unfinished work and 2 for invalid input. The standalone queue host owns authorship only. Keep the top-level coordinator active through integration, verification and resolution of findings.
