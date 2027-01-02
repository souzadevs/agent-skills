---
name: tlc-implement
description: 'Automatically implement real product build requests without a TLC approval pause. Implements work already planned - a plan.md from tlc-plan, or a small ticket - by freezing it into checks with proofs, building, and proving every check with a script and an independent Verifier before declaring done. Use when the user says "implement this plan", "build this ticket", "implement this spec", "write the checks", "verify work", or "tlc-implement". Do NOT use when nobody has decided what to build, or to plan a feature that needs one (that is tlc-plan).'
license: CC-BY-4.0
metadata:
  author: Tech Leads Club - github.com/tech-leads-club
  version: 1.8.0
---

# TLC Implement

Default to [programming the full requested scope first](references/program-first.md).
Write tests alongside code. Run focused units and quick type or compile checks during programming.
Track each criterion and its evidence. After reconciling the complete inventory, continue directly to
integration tests, full regression, E2E and independent review. Prediction changes order only.
Use incremental validation per plan only when explicitly requested or required by project policy.
Preserve the mode of an active queue. A programming receipt never grants acceptance.

**Project customization**: original Tech Leads Club attribution and CC-BY-4.0
license are retained. Measurable parallel execution is required as defined in
[parallel.md](references/parallel.md); these requirements apply to every phase.

Freeze the obligations. Free the build. Prove it with someone who did not build it.

```
┌────────┐   ┌───────┐   ┌────────┐
│ CHECKS │ → │ BUILD │ → │ VERIFY │
└────────┘   └───────┘   └────────┘
 obligations   yours       always
```

The common failure of a coding agent is a requirement that never became an active obligation,
followed by a completion claim. What works against it is a small, frozen, external obligation set
and a verifier that is not the author, so the budget goes there and not into choreographing the
model. Build scheduling follows the mandatory parallel execution contract below.

The input is a validated `.specs/features/<feature>/plan.md` from **tlc-plan**, carrying
`**Request**: <actual user request or explicit local reference>` (or legacy `**Approved**`), and
it is the whole brief: you may have none of the conversation that produced it. A change under roughly three
files with no one-way door may omit plan.md only with exactly one front in
`parallel.json`, a specific atomicity `why`, and `## Intent` in checks.md.
Anything larger with no plan, or a plan with an open `blocks` question, goes back to **tlc-plan**.

## Autonomous local execution

A real product request to build authorizes the local plan, composition, checks,
implementation and verification without any TLC approval, OK or confirmation pause.
Write `**Request**: <actual user request or explicit local reference>` beneath the
plan title. Read the source to distinguish a build request from analysis or planning
only; the latter ends with the requested analysis or plan. Never invent user words,
a delegated decision or an approval. Legacy `**Approved**` plans remain readable.

Resolve reversible choices from project conventions and record the default and
rationale. Preserve binding sources and frozen obligations. If an indispensable
fact, permission, conflicting obligation or unavailable capability prevents a safe
choice, record a concrete blocker and continue all independent fronts. A blocked
result stays incomplete; do not weaken tests or gates to call it done.

Autonomy covers local work within the user's scope and project rules only. Push,
publication, deploy, destructive operations, payments, messages or data sent to third
parties, and other external actions require their own explicit authorization.
Never bypass sandbox permissions, the included quota, or platform limits. Existing
commit restrictions still apply. These limits are not TLC approval stages.

## Coordinate delivery

Optimize for distinct requested outcomes integrated and independently verified per elapsed hour. For continuous preview, also track the outcomes confirmed on the running target. Protect acceptance, safety and resource budgets. More branches, sessions or busy time alone earn no credit.

Before dispatch, locate existing work and valid evidence. Name one integration owner and the authorized base. Keep an atomic ticket together. Read [delivery and evidence](references/delivery.md) for parallel plans, continuous preview, estimates or performance claims. Compose changes privately during programming. Integrate reviewed increments when eligible in the selected mode. Never infer publication authority.

## Build automatically in an installed project

For a project with the develop-mix delivery policy, follow [the shared flow](references/flow.md).
Use [flow.py](scripts/flow.py) as the single entry point for several automatic plans. Register
prepared independent plans with `--enqueue PLAN CHECKOUT` as soon as they are ready. The default
window holds three pending plans sharing one FIFO author budget. Declare non-file dependencies with
`--needs`. Keep one integration owner and renew proofs and review after a base change. It calls
the existing local runner for each contract and [hml_receipt.py](scripts/hml_receipt.py) for
authorized read-only confirmation. A local PASS leaves the preview obligation open.

With trusted shared-flow profiles, `--run --pipeline PROFILE` defaults to `--code-first`.
After programming, close the reconciled inventory and run `--run --final-checks --pipeline FINAL`.
Declare isolated `validation_resources` for [parallel final checks](references/program-first.md#parallel-final-checks).
One coordinator integrates exact reviewed revisions in chain order, one at a time.
For explicit per-plan validation use `--run --incremental --pipeline PROFILE`.
Elsewhere apply the same phase order with the project's own runner. Preserve all required gates.

For a feature with work.json and a project .tlc.json, read [the local runner](references/automatic.md). Always map every check claim to the original numbered obligations using literal AC 1, AC 2 etc. Pick concrete test names and files the writers can implement, consistent with each test owner in work.json. Do not put process scheduling in the user request. Once build intent is real and checks are frozen and validated, the single top-level coordinator runs the local host immediately. A checks-only author stops at the handoff. Never recursively launch a host inside a writer. A small ticket with Intent and no plan stays on the standard one-front route.

## Dispatch ready work

In installed projects the coordinator calls `autobuild.py` through the shared flow or directly for a standalone feature. The runner dispatches internally. Never launch both for a plan. In other projects, after checks pass, read [the dispatcher guide](references/dispatch.md). Before launching any worker and after each completion, failure or capacity change, call `python3 <skill-dir>/scripts/dispatch.py --plan <feature-dir>/parallel.json --state <feature-dir>/state.json`. Use the Windows command below where applicable. Record separate observations for native subagents and CLI sessions. A budget is a coordination decision. Measure hardware limits independently.

Reserve every returned assignment before launching its isolated worker. Record real instance IDs and receipts. Recompute immediately on every release, even while another module is still running. A failed front cannot release its dependents. The helper selects work and never executes instructions from a plan. The host owns actual launch, reconciliation and independent review.

## Rules

These hold even if no reference file is read. Each one lives here; the references point back.

1. Every check is one observable claim with a concrete value plus the proof that settles it: a test
   or command whose exit code decides, or, for a state a capture draws, a picture of it judged
   against the capture (rule 9).
2. Tests assert what the checks say, not what the code happens to do. Do not write a test by
   reading the implementation.
3. A test changes only with the claim it proves, and leaves with the code it proves, in the same
   commit. Changing a test to make a suite pass hides the failure it exists to show: a wrong check
   is reconciled against the real request and binding source; log an indispensable conflict
   and continue independent work without rewriting the frozen obligation.
4. Checks are fixed once `validate_checks.py` passes; a check may be appended when the walk or the
   Verifier finds a missing obligation. In the plan, `Landing`, `Surface` and the stored shape are
   additive; the path and `Changes underneath` are kept true in the commit that changes them.
5. The Verifier is an independent sub-agent. Obtain a current verdict for each feature,
   beside the screens sub-agent. `check_proofs.py` settles the mechanical part - every proof run
   and passing at `HEAD`, the build, the pictures, the walk - and the Verifier spends its time on
   judgement: it opens the test each check's proof selects and says whether that test would fail
   if the claim were false, then tries examples nobody named and assertions looser than their
   criterion. The work is done when every finding is closed by a commit and `proofs.md` is green
   at `HEAD`.
6. A proof is the project's own test command; the skill knows no test runner. Tests that run
   together go on one `Run <name>: <command>` line, run once, and each check that reads it writes
   `Proof: run <name> | <the line the run prints when its test passes>`, pass marker included, so
   a filter that selects nothing reads `no test ran` instead of a green exit code. A command run
   alone is judged by its exit code. The checks are the floor; an edge case or guard no check
   names is still the work.
7. The completion gate is a script: `validate_verification.py` exits 0. The final report opens
   with its last line; a red gate is said first, never left for the reader to find.
8. A real build request authorizes local execution within project rules. Push, publication,
   deploy, destructive operations, payments, sending to third parties and other external
   actions require their own explicit authorization. Never bypass sandbox or quota limits.
9. **A state a capture draws is one picture.** The author reaches that state and saves
   `<capture>.running.png` beside the capture from a browser window at the capture's size - its
   pixel size over its scale: a wider window lays the page out differently, and resizing the image
   afterwards hides it. Nobody reopens the app to judge it: a screens sub-agent judges the file
   ([verify-screens.md](references/verify-screens.md)), and a picture whose text reads smaller than
   the capture's was resized and is retaken. It matches the capture except for what
   `## Differences from the source` lists. A state no capture draws, and an existing screen the
   feature does not change, are proven by a test or a `walk` proof, with no picture and no judge.
10. A capture, frame or live site the plan cites as binding is changed only by the user. Removing,
    renaming or departing from something it draws requires a real user instruction already on record, recorded as a decision in
    `.specs/STATE.md`, and listed in the plan's `## Differences from the source` with
    `Confirmed: y - AD-NNN`.
11. **The files hold the run; the chat does not survive a compaction.** What the user settles while
    you build goes on `checks.md`'s `**Settled mid-build:**` line in the turn they say it. Each
    sub-agent goes on the `**Dispatched:**` line before it is sent. After a compaction or in a new
    session, re-read this file and the current phase's reference, then resume from the files
    ([memory.md](references/memory.md)).

12. **Maximum useful parallelism is mandatory.** Recursively analyze delivery slices,
    between-module splits and useful within-module splits; record per-front `module`,
    `split` and concrete `why`, plus `dependency_evidence` keyed by ID for multiple
    dependencies. Use actual capacity, stable contracts and exclusive write owners.
    Start Server tests and Browser tests authors together against stable fixtures;
    authorship does not wait for running those tests or for implementation. Dispatch
    every ready cohort that fits so it truly overlaps, without artificial waves.
    Re-evaluate at every release, even before inline work shorter than 30 seconds.
    When A finishes before B, start C dependent only on A while B continues. The
    30-second dispatch allowance never permits serializing a ready cohort. Record
    distinct instances and real evidence in `execution.json`, with optional per-run
    `measurement` (`worker-reported` by default, or `observer`). Integration and
    independent review are downstream events, never fronts counted twice. Document
    resource conflicts with active blocker, owned resource and evidence; see
    [parallel.md](references/parallel.md) for prompts, schema, gates and limits.
    Atomic work stays atomic with specific evidence; missing capability is a blocker.

## Who checks what

| Part                                                | Runs                                                                                                                                                                                          | Cannot catch                                                                                      |
| --------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------- |
| `check_proofs.py` (always)                          | each distinct command once at `HEAD`, each check's line in its run's output, the build, pictures and walk checked | a test that passes for the wrong reason |
| The Verifier (always)                               | each check's test read against its criterion, two examples nobody named, assertions looser than their criterion, checks that contradict a binding capture ([verify.md](references/verify.md)) | a wrong rule whose test reads as right                                                            |
| The screens sub-agent (a criterion cites a capture) | an inventory of each capture against the author's picture, every row `same` or `differs`, at a named `HEAD` ([verify-screens.md](references/verify-screens.md))                               | spacing, colour and type weight; detail smaller than a screenshot shows; screens no capture draws |

## Artifacts

```
.specs/
├── STATE.md                    # decisions log (AD-NNN)
├── LESSONS.md                  # rendered by scripts/lessons.py - do not hand-edit
├── lessons.json                # machine-owned
└── features/<feature>/
    ├── plan.md                 # from tlc-plan; read, and kept true
    ├── parallel.json           # validated ownership/dependency/capacity map
    ├── execution.json          # real run/block/integration/review evidence
    ├── checks.md               # claims + proofs, the coverage join, swept, handoff
    ├── captures/               # binding source files, and the author's <capture>.running.png
    ├── screens.md              # the screens sub-agent's inventory and verdict, per picture
    ├── proofs.md               # written by check_proofs.py: every proof at HEAD, and each run's output
    └── verification.md         # the Verifier's judgement of each check, and its findings closed by commits
```

## Phases

| Phase  | What it produces                                                                 | Reference                                                                            |
| ------ | -------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------ |
| Checks | claims with proofs, every set joined member by member, the nine dimensions swept | [checks.md](references/checks.md)                                                    |
| Build  | tests from the checks, the code, commits, the screens walked and saved           | [build.md](references/build.md)                                                      |
| Verify | rule 5                                                                           | [verify.md](references/verify.md), [verify-screens.md](references/verify-screens.md) |

Decisions, resuming and lessons: [memory.md](references/memory.md).

## Scripts

Resolve `<skill-dir>` as the directory containing this `SKILL.md` and run
`python3 <skill-dir>/scripts/<name>.py`. Pass `--root` when cwd is not the project root. A non-zero
exit means stop and fix. Run a script rather than read it: its messages say what to change. On
Windows, where `python3` may be the Microsoft Store alias, run `python` or `py -3`.

For the installed automatic route, run from the project root. The coordinator uses
`autobuild.py FEATURE`, `measure.py .specs/features/FEATURE` and
`record_review.py FEATURE` with the arguments in [automatic.md](references/automatic.md).
Finish with `python3 -B <skill-dir>/scripts/status.py FEATURE` (Windows
`py -3 -B <skill-dir>/scripts/status.py FEATURE`). This reads the results without
launching new work. Only a current, independently verified delivery returns zero.

| When                                               | Command                                                                                                                                                   |
| -------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Before starting to build                           | `validate_checks.py <feature> --execute` requires real `**Request**:` provenance or legacy `**Approved**:`. A red baseline blocks affected work. Follow [checks.md](references/checks.md). |
| Before each commit                                 | `check_commit.py --message "<msg>"` - it also prints what follows the last commit                                                                         |
| Before dispatching the Verifier, and after the fix | `check_proofs.py <feature>`                                                                                                                               |
| Before declaring done                              | `validate_verification.py <feature>`                                                                                                                      |
| Before writing checks, and after the gate          | `lessons.py ...`                                                                                                                                          |
| After editing a validator or template              | `selftest.py`                                                                                                                                             |

`selftest.py` mutates the fixtures in `scripts/fixtures/` once per gate rule and requires every
mutant to be killed; the fixtures are also a worked example of a passing artifact set.

## Requires

| Needs                               | For                                                                       | Without it                                                                |
| ----------------------------------- | ------------------------------------------------------------------------- | ------------------------------------------------------------------------- |
| Python 3.8+ (standard library only) | every script                                                              | the gates do not run; the phases still apply                              |
| git                                 | `check_proofs.py` (HEAD, clean tree)                                      | no HEAD check: say so in the report                                       |
| Git for Windows (on Windows)        | `check_proofs.py` runs proofs in its bash, because proofs are POSIX shell | proofs run in `cmd.exe` and the script warns                              |
| sub-agents                          | the Verifier and the screens sub-agent                                    | run their file in a new session and write `self-verified`; the gate warns |
| a model that reads images           | the screens sub-agent                                                     | record the missing capability as a blocker; continue independent work                            |
| a browser the agent can drive       | saving `<capture>.running.png` and the walk                               | record reproducible steps and the unavailable capability as a blocker                                                |

`check_proofs.py` runs the project's [proof commands](references/checks.md) serially by default,
without a timeout. Read [parallel proofs](references/automatic.md#parallel-proofs) before
using `--parallel-runs` for independent groups. Each command keeps its own runner settings.

## Output

Produce the artifact; do not narrate the phase. Lead with the verdict and state decisions plainly.
Section headings stay in English; prose follows the project; identifiers are never translated.
