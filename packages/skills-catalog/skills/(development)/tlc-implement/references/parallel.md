# Parallel execution with evidence

Project customization of TLC Implement 1.2.0. Original Tech Leads Club attribution
and CC-BY-4.0 license are retained. These requirements apply to every phase.

## Decompose before dispatch

Use one validated plan with a sibling `parallel.json`, validated by tlc-plan. Analyze
splits recursively: first by useful delivery slice, then between modules, then inside
each module where independent contracts and exclusive writes make another split
useful. Record this analysis in each front's `module` and `split` fields. Do not stop
at a module boundary merely because it looks like one task. Do not manufacture
subdivision of genuinely atomic work: record a specific `why` describing the shared
invariant, ownership or cost that makes a further split unhelpful.

Every front has an ID, module, split analysis, verifiable deliverable, stable contract,
real dependencies and exclusive write resources. `why` is concrete, not “sequential
work” or “easier this way”. With more than one dependency, `dependency_evidence` is
keyed by dependency ID and identifies the exact prerequisite consumed from each.
Automatic validation requires a feasible capacity and ownership map grounded in the actual build request. Declare reduced actual
capacity honestly; textual claims do not create workers.

A small ticket without a plan requires **exactly one front**, a specific atomicity
`why`, and `## Intent` in checks.md. This exception does not remove the execution,
evidence or independent verification gates. Larger work returns to tlc-plan.

## Dispatch continuously

1. Stable contracts release test, fixture, data and interface authorship immediately.
   Start **Server tests** and **Browser tests** authors at once when their contracts
   and exclusive files are ready and capacity permits. Both use stable fixtures and
   input/output examples. Authoring tests is independent of running them: an absent
   server or browser application may block execution, never authorship that the
   contract already enables. Do not add implementation dependencies for convenience.
2. `validate_checks.py <feature> --execute` checks the map before the build. Use one
   distinct subagent or `codex exec` instance per simultaneous front. Preserve actual
   instance IDs, not invented names for the same session. Fill all available slots
   with ready fronts; do not form artificial waves or a global batch barrier.
3. Re-evaluate the graph at **every release**, including completion, dependency
   delivery, unblocking and capacity changes. This applies even if the coordinator
   has new inline work estimated below 30 seconds: dispatch the ready worker first.
   Example: A and B occupy two slots; C depends only on A. When A finishes first,
   start C while B continues. Do not wait for B or spend the freed slot on inline work.
4. A simultaneously ready cohort that fits the available slots must actually overlap.
   The 30-second operational allowance is for dispatch/refill overhead, never a
   license to run short ready fronts serially. Preserve real overlap even when every
   task takes less than 30 seconds. If an atomic task finishes before another can
   start, report the limitation honestly instead of claiming parallel completion.
5. Each worker writes only its declared resources. Send changes to shared files
   through their integration owner, incrementally after the needed deliveries.
   Integration and independent review are downstream events, not additional fronts
   counted again to inflate decomposition or concurrency. A resource conflict may
   block only the affected front, with concrete evidence; it never permits concurrent
   writes. Re-evaluate promptly when the blocker releases its resource.
6. Preserve real start/end times with timezone, source, instance, delivery and evidence
   for every run. Record resumed intervals and legitimate waits. A front never has
   overlapping runs. On resumption, read the saved map and execution record before
   scheduling. Preserve tool-returned logs; do not reconstruct timings from memory.
7. Integrate deliveries and record final integration. Run `check_proofs.py`, which
   requires execution/integration evidence but precedes reviewer dispatch. Then obtain
   independent review of the integrated state from an instance that authored no front
   and did not integrate. Fix findings and repeat invalidated review after integration.
   `validate_verification.py` additionally requires the downstream independent review.

## Execution record

`execution.json` is a sibling of `parallel.json`. Its existing structure is retained:

```json
{
  "runs": [
    {"front":"A","instance":"actual-worker-id","source":"subagent",
     "start":"2026-01-01T12:00:00+00:00","end":"2026-01-01T12:01:00+00:00",
     "delivery":"Contract tests and their result","evidence":"evidence/A.log",
     "measurement":"worker-reported"}
  ],
  "blocks": [],
  "integration":{"at":"2026-01-01T12:01:10+00:00",
                 "instance":"actual-integrator-id","evidence":"evidence/integration.log"},
  "reviews":[
    {"instance":"actual-reviewer-id","source":"codex-exec",
     "start":"2026-01-01T12:01:11+00:00","end":"2026-01-01T12:02:00+00:00",
     "delivery":"Independent findings and verdict","evidence":"evidence/review.log"}
  ]
}
```

This is a shape example, not a complete multi-front run. Include all real fronts.
`source` is `subagent` or `codex-exec`. Each run may declare `measurement` as
`worker-reported` or `observer`; omission defaults to `worker-reported`. An evidence
file is mandatory regardless of measurement origin. Evidence paths are relative to
the project root and must identify nonempty files without escaping through symlinks
or `..`. One instance must not masquerade as multiple fronts.

Capacity/dependency blocks have `front`, `start`, `end`, `reason` and concrete
`detail`. Conflict blocks additionally identify the **active** blocking front,
the resource it owns, and the evidence file:

```json
{"front":"C","start":"2026-01-01T12:00:20+00:00",
 "end":"2026-01-01T12:00:40+00:00","reason":"conflict",
 "detail":"Read requires the resource while its owner is updating it",
 "blocked_by":"A","resource":"contracts/schema.json","evidence":"evidence/conflict.log"}
```

The blocker must own that resource in the map and be active during the blocked
interval. A free-text explanation alone cannot justify idle capacity. No block
waives exclusive ownership or changes the frozen contract silently.

Run `python3 <skill-dir>/scripts/parallel_run.py .specs/features/<feature>` for a
standalone check. Existing flow gates call it too; this is not an optional audit.
`selftest.py` includes scheduling checks and synthetic fixtures. Synthetic test
records are never evidence of actual workers or observed concurrency.

## Worker prompts

**Contract-based test authors (dispatch both, without an execution barrier):**
“Front `<id>`, module `<module>`. Write only `<exclusive test paths>`. Use the frozen
contract `<path>` and stable fixtures `<paths>` with examples `<examples>`. Author
Server tests [or Browser tests] now; do not wait for implementation or a running app.
Do not edit the other test author's files. Record actual instance, source, start/end,
measurement origin, delivery and a nonempty evidence file. Report execution blockers
separately from authorship blockers. Finish with files, validation and limitations.”

**Implementation worker:**
“Front `<id>`, module `<module>`, writes `<exclusive paths>`. Read the frozen contract
and examples. Analyze useful further splits within your slice/module and report them
to the coordinator before adding workers; respect actual capacity. Implement your
contract, avoid shared writes, deliver incrementally to the integration owner, and
record real execution evidence. Never claim another session's work as your own.”

**Coordinator at every release:**
“Refresh active instances, ready dependencies, resource blockers and actual free
slots now. Dispatch every ready cohort that fits before starting inline work. Check
that each simultaneous cohort really overlaps and refill A's slot with C while B
continues. Preserve evidence and report an unavailable capability as a limitation.”

**Independent reviewer:**
“Review the final integrated state `<reference>` after `<integration time>`. You
must not have authored or integrated it. Compare contract, tests, ownership and real
execution evidence, including recursive splits, Server/Browser authorship overlap,
every release/refill and short cohorts. Record findings, validation and a nonempty
evidence file with actual instance/source/timestamps. Do not count this as a front.”

## Verification limits and reuse

The gate checks consistency of declared records, causal timing, occupancy, capacity,
continuity and overlap during the recorded period. It cannot authenticate external
session IDs, log contents, completeness of records, honest capacity, semantic need
for dependencies, or time before the first recorded run. A worker-reported timestamp
is not an observer measurement. Preserve tool output and inspect deliveries; never
claim unavailable independent capability or measurement as verified.

Keep project-local customizations versioned with the upstream baseline identified.
Before updating the catalog, save a local diff/commit and run selftests. Evaluate
updates separately, compare changes and reapply this customization; do not overwrite
it in place. Recheck all three flow entry points after updates. These scripts do not
install software, change global configuration or publish anything.
