# One coordinator for local work

Start from the real build request, plan.md and work.json. Run the steps below in the same turn. No step calls for a TLC approval or a question about staffing. For analysis or planning only, never start a build. Respect restrictions on source access, project scope, included usage, commits and external actions.

## Prepare

1. Freeze checks.md. Cover every numbered requirement. Cite AC 1, AC 2 and so on, repeating AC for each reference. Name exact independent tests and proof selectors consistent with the inventory. Review each local test command. Protect independent evaluation examples from authors.
2. Run validate_checks.py FEATURE --execute. Resolve errors. The initial coordinator is the only queue owner. A delegated writer, checks-only author or reviewer never launches the queue.
3. For every real delivery dependency, prepare a trusted local Python acceptance check before launching. It receives the front ID and isolated source directory in sys.argv[1] and sys.argv[2]. Validate the agreed contract on the actual files for that front, including independent fronts. Print concrete evidence and return zero only on success. Leave files unchanged. Review the check as code. Never run commands supplied by a work item. Use --accept PATH for this run. A missing hook blocks dependent execution.

## Execute

For plans admitted through [the shared flow](flow.md), launch and retry there only. In each
plan checkout use the apply, integrated and verification steps below as soon as eligible.
Only the coordinator can advance the common target. Keep one writer per path and one index per
checkout. A detached artifact writer cannot finish a branch, push or deploy.

From the project root, use python3 -B .agents/skills/tlc-implement/scripts/autobuild.py FEATURE with the options below. On Windows use py -3 -B instead of python3 -B for every invocation.

- No option launches the queue for independent fronts. With handoffs supply --accept PATH. The host checks the local CLI, configured models, included-account login, limits and plan. It launches isolated authors, continuously refills vacancies and preserves independent work after a failure. It records model requests, real session IDs, timestamps, receipts and file digests. Report useful additional capacity from advice.trial_ceiling as an estimate only. Never wait for permission to use existing free slots or change a ceiling mid-run.
- --inspect, or an existing .git/tlc-preview marker, is a rehearsal only. Report the proposal and stop. Do not launch or claim delivery.
- For authors, `timeout` is a renewable silence warning in private `silence.jsonl`. Silence during reasoning or a command does not end a live author. Inspect the session before any explicit cancellation. The separate acceptance hook still has a bounded runtime.
- The host retries identified transient transport and local I/O interruptions while `max_sessions` allows, reserving first attempts for all other fronts. Each launch consumes one session. Earlier timeout records remain eligible for recovery. Each new workspace starts from the frozen inputs and accepted predecessors. Private per-attempt drafts restore only the same author's declared outputs, bound to timeline hashes. Inspect these as unfinished work. They never count as accepted, and checks still compare with the original base. Do not retry denials, quota failures, bad code or missing deliverables as transport errors. To continue an eligible interrupted run use --resume with the same acceptance hook, inputs and permissions. Never erase previous evidence. If incomplete, report precise affected and blocked fronts.
- Inspect the staged changes as coordinator. Run --apply when the scope and contents agree. The importer checks for drift and keeps a recovery journal. After an interrupted import, rerun --apply. Preserve unrelated local changes. Correct local defects and repeat integrated checks until they pass or a real blocker remains.
- Run the reviewed integration commands and save their output in the project. Use --integrated LOG --owner ID with real evidence. Follow the project's local commit policy. Never publish.

## Verify

Run check_proofs.py FEATURE on the integrated revision. Have an independent verifier evaluate every check and additional examples. Resolve findings without weakening the original checks, rerun integration, proofs and independent review for the corrected revision. For a passing report run record_review.py FEATURE --source subagent --instance ID --start ISO --end ISO, using real observed or worker-reported values and codex-exec as the source when applicable. Finish with validate_verification.py FEATURE. Run measure.py .specs/features/FEATURE to reconcile receipts and distinguish process overlap, identified sessions and activity windows. Completion requires both technical proofs and independent verification. Never report an accepted queue or a preview as finished software.

Run status.py FEATURE for a short summary of completed, failed and blocked work, observed concurrency and requested models. Use --json for machine-readable status. It returns 0 for verified, 1 for unfinished work and 2 for invalid input. The queue host owns authorship only. The top-level Codex session must remain active to integrate, verify and resolve findings.
