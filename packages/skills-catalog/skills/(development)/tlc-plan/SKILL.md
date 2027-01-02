---
name: tlc-plan
description: 'Automatically plan a normal product change, a feature request in Portuguese or English, a CRUD, a bug fix or multi-module work. Turns a request, ticket, PRD, design or thread into one validated plan a builder can act on without the conversation: resolves reversible choices, records indispensable blockers, then writes the problem, EARS criteria with concrete values, the path and the data it touches (drawn in mermaid), the interface, and only the decisions that are hard to reverse. Captures that come with the request bind. Use when the user says "plan this", "plan feature", "specify feature", "write the plan", "cut this PRD into tasks", or "tlc-plan". Do NOT use to implement (that is tlc-implement), for a standalone design document, or when nobody has decided what to build.'
license: CC-BY-4.0
metadata:
  author: Tech Leads Club - github.com/tech-leads-club
  version: 1.1.4
---

# TLC Plan

Ground the plan in the real request. Validate it so a stranger can build it.

Plan the full requested scope before broad validation by default. Record the scope, criterion IDs,
focused unit checks and required final proofs across plans. Schedule inexpensive checks during
programming, then integration, regression, E2E and independent review of the completed scope.
Keep existing queue assignments. Use per-plan incremental validation only on explicit request or
when project policy requires it. A plan boundary alone never triggers early acceptance.

```
┌─────┐   ┌───────┐   ┌──────┐   ┌─────────┐
│ READ│ → │ SHAPE │ → │ CHECK│ → │ EXECUTE │ → tlc-implement
└─────┘   └───────┘   └──────┘   └─────────┘
```

The common failure of a coding agent is a requirement that never became an obligation, followed by
a completion claim. It starts here: a gray area the plan settled by guessing, a capture treated as
a suggestion, a sentence of the request that landed nowhere. This skill produces the one document a
reader can inspect before and during local execution, and it is the whole brief for whoever builds,
often a different agent with none of this conversation.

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

## Size work for integration

Start from existing code, decisions, prior attempts and the authorized base. Reuse valid plans and proofs. Preserve original IDs, acceptance and visual references. Check the decisive premise against a source and a plausible counterexample. Keep observations, hypotheses, targets and forecasts distinct. Give time or staffing estimates only with assumptions, comparable evidence and uncertainty. When challenged, explain the specific error or new evidence before revising a conclusion. Withdraw unsupported precision.

Use the smallest independently verifiable outcome. Size and risk are separate. An atomic ticket can use the documented single-front path. A feature keeps one accountable owner across layers with independent verification. For an epic, prepare the next independent increments while current ones run. Give each separately releasable increment its own plan when the runner applies whole plans. Split only where the extra handoff buys useful overlap. Preserve required QA, write ownership, dependency and migration constraints.

Name the integration owner, target and baseline before parallel work. If continuous preview is requested, make a working delivery path the first dependency, including authorization, candidate checks, serialized deployment, smoke and recovery. Track any missing capability in the existing plan. Continue safe independent work without accumulating a backlog of unlanded changes.

## Parallel flow customization

Project-scoped extension. Original Tech Leads Club attribution and CC-BY-4.0 license remain.
Keep a versioned copy of this extension before package updates overwrite upstream files.
All artifacts, prompts, examples, reports and diagnostics for this flow must use English.

**Automatic composition**. In projects with `.tlc.json`, always read [composition.md](references/composition.md) and produce the artifact inventory first. Run `python3 -B <skill-dir>/scripts/compose.py .specs/features/NAME` or `py -3 -B <skill-dir>/scripts/compose.py .specs/features/NAME` on Windows. Add `--check` to verify the generated graph. Do not wait for a scheduling request.

Before execution, create `parallel.json` beside the single `plan.md`. The normal
`validate_plan.py` gate requires this companion on every run, including fixtures.
Each front declares `id`, `module`, `split`, `deliverable`, `contract`, `depends_on`,
`writes` and `why`. See the reference for an executable example and evidence requirements.

Analyze splitting recursively per product slice, between modules, down to each module,
and within each module wherever useful deliverables have independent owners. Record this
analysis in each front's `split`, including the smallest useful independently verifiable
artifact and the remaining indivisible work. A module boundary is never sufficient evidence
to serialize. Do not split genuinely atomic work artificially.

For a single module with stable contracts and fixtures, author Server tests and Browser
tests concurrently in separate fronts with separate file ownership. UI, implementation,
fixtures and documentation can also begin against those examples. Authoring is distinct
from running tests. Runtime verification may depend on a binary without blocking authoring.
No artificial waves. Start every ready front up to measured capacity and release newly
ready work immediately after its own real prerequisites finish, not after unrelated fronts.

Each dependency requires a specific `why` identifying the missing artifact and why the
contract cannot substitute it. For multiple dependencies add `dependency_evidence`, keyed
exactly by dependency ID with specific evidence for each. A single front requires `why`
proving atomicity. Generic reasons such as "same module" or "one feature" are rejected.
Capacity 1 with multiple fronts requires a measured `capacity_reason`.

One owner per write resource, including directory descendants and `@resource` locks.
A common-file owner integrates incrementally. The graph must be acyclic. Use one isolated
instance per concurrent front, record origin, actual session ID, real intervals and delivery,
then request independent review after integration. Document and re-evaluate genuine capacity,
dependency and conflict blocks. Do not claim concurrency without evidence. Structural checks
cannot prove prose truthful or prove the real capacity available. Independent review must.

## Rules

1. Every criterion is one observable outcome with a concrete value - a status code, a field, a
   bound, a label - that one run settles. "Gracefully", a percentile or "the columns exist" is not
   a criterion.
2. Resolve reversible ambiguities locally and record assumptions with rationale. Log truly
   indispensable missing facts or decisions as blockers; continue independent fronts. Never
   invent scope, user decisions or consent.
3. A capture, frame or live site that comes with the request binds unless the user called it
   inspiration. Only the user changes a binding source: a departure requires a real instruction already on record, recorded as
   an `AD-NNN` in `.specs/STATE.md`, and listed in `## Differences from the source`.
4. The rules that change what a user sees run in a layer the repo's tests reach. Filtering,
   searching, sorting and counting are rules.
5. Only what is hard to reverse is decided here, with its literal shape. Placement, names and
   types inside the conventions are the builder's and are settled in the diff.
6. `validate_plan.py` exits 0 before local execution. Record the actual request as
   `**Request**: <real user request or explicit local reference>`. Legacy `**Approved**` lines
   remain valid; never invent one. Continue from composition to implementation automatically
   when the request authorizes building. Persist new evidence immediately: a compaction keeps
   the file, not the chat.
   After a compaction, or in a new session, re-read this file and the plan reference, then continue from
   `plan.md`. The plan stays true through the build: `Landing`, `Surface` and the data are additive;
   the path and `Changes underneath` change in the commit that changes them.

## Cut: how many plans

Read the binding sources together. Review interacting one-way decisions together. Use one plan per
independently releasable outcome. The automatic importer applies a whole plan. When A is usable
and testable while B waits, give each its own feature folder, acceptance IDs and cumulative gates.
Keep inseparable layers together. Avoid a plan or branch per agent, file or layer.

Before admission, declare each predecessor whose output the next plan reads or replaces.
Give shared files, migration order and other exclusive resources one owner at a time. Preserve the
first owner's evidence at its SHA. Start the next writer on the matching private unit-checked
revision during programming or the reviewed pivot in incremental mode. Verify input hashes.
Leave unrelated plans runnable. Keep later discoveries in the same coordination inventory.

Say when it is big, and what makes it big: one-way doors first, a migration among them, then the
number of slices. Show the seams that exist - order constraints first, marked as the kind that
cannot be collapsed - and select reversible local cuts with recorded rationale.

A slice inside a plan is one outcome someone can watch, never a layer. Preparation that proves
nothing on its own - a nullable column, a client with no caller - is a commit, not a slice.

## Artifacts

```
.specs/
├── STATE.md                    # decisions log (AD-NNN)
├── LESSONS.md                  # rendered by scripts/lessons.py - read it
└── features/<feature>/
    ├── plan.md                 # problem, shape, surface, doors, criteria
    ├── parallel.json           # mandatory companion scheduling contract
    └── captures/               # the binding source files
```

The plan format, how to resolve choices, the surface walk and EARS: [references/plan.md](references/plan.md).
Its section headings are a schema **tlc-implement** and the validator read; prose and examples use English, and identifiers are never translated.

## Decisions and lessons

`.specs/STATE.md` holds the decisions a future feature has to conform to:

```markdown
# Project state

## Decisions

| ID | Decision | Rationale | Status | Date |
| --- | --- | --- | --- | --- |
| AD-001 | Webhook ingest is idempotent on provider delivery id | replays are routine and cheap to dedup at the edge | active | 2026-02-14 |
```

Edit only the body of `## Decisions`. Where the repo already keeps ADRs or a decision log, append
there instead. Every `active` entry constrains the plan: conform, or append one that supersedes it
(the old row's status becomes `superseded by AD-NNN`) and say why. An answer that departs from a
binding source is a decision: it says what the product shows instead, and its rationale quotes the
question and the option chosen.

Lessons are written by **tlc-implement** from real verification findings. Read the confirmed ones
for the area before resolving choices:

```bash
python3 <skill-dir>/scripts/lessons.py --root <project> list --status confirmed [--scope <area>]
```

## Scripts

Resolve `<skill-dir>` as the directory containing this `SKILL.md`. Pass `--root` when cwd is not
the project root. Run a script rather than read it: its messages say what to change. On Windows,
where `python3` may be the Microsoft Store alias, run `python` or `py -3`.

| When                                                    | Command                                                                           |
| ------------------------------------------------------- | --------------------------------------------------------------------------------- |
| Before presenting the plan, and after each change to it | `python3 <skill-dir>/scripts/validate_plan.py <feature>`                          |
| Before resolving choices                                  | `python3 <skill-dir>/scripts/lessons.py --root <project> list --status confirmed` |
| After editing the validator or the template             | `python3 <skill-dir>/scripts/selftest.py`                                         |

## Requires

| Needs                                        | For                                 | Without it                                                   |
| -------------------------------------------- | ----------------------------------- | ------------------------------------------------------------ |
| Python 3.8+ (standard library only)          | the scripts                         | the plan still applies; say the validator did not run        |
| a model that reads images                    | binding captures                    | record the unavailable image capability in `Sources`; block affected criteria |
| access to the design source (file, MCP, URL) | exporting each state to `captures/` | log missing files as a blocker; continue independent fronts                     |

## Output

Produce the artifact; do not narrate the phase. When you stop, lead with the verdict: the plan, the
indispensable blockers first with your recommendation, then the defaults selected with their rationale. Section headings stay in English.
