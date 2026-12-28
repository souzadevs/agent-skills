# From one product request to executable work

When a project has .tlc.json, use this path automatically for every planned feature. The requester supplies product behavior. Never ask them for workers, technical boundaries, a scheduling map or approval. Resolve reversible details from project conventions. Document indispensable missing facts and continue independent work. A genuinely indivisible small ticket can still follow the standard Intent route.

1. Plan outcomes using the normal TLC plan. Use global consecutive, positive numbers in ## Criteria, including across slices. Each numbered item states one observable SHALL. Put state, public signatures, errors, boundary examples, storage ownership and cross-module invariants in the plan. Preserve the user's exact vocabulary.
2. Inspect the repository. Break each outcome into separate useful artifacts. Probe individual rules, CRUD families, queries, import, persistence, UI, contract tests, fixtures and real integration. Try splitting within each large artifact again. Keep a shared router or migration under one writer. Give independent tests their own files when a contract lets them be authored in advance. A test may need the program at run time yet require no predecessor for authorship. A facade can import agreed symbols before their implementation exists.
3. Write work.json beside plan.md. The inventory is semantic. The compiler chooses IDs, groups, order, dependencies and ready sets. No worker list or schedule is entered by the user.

Use exactly these keys. The example illustrates shape only.

~~~json
{
  "contract":"Public calls, concrete example data, internal signatures, integration protocol and invariants shared across all files.",
  "inputs":[],
  "parts":[
    {"file":"rule.py","module":"billing","role":"build","size":"normal","risk":"critical","ac":[1],"job":"Implement the agreed calculation and errors.","split":"The calculation and its rounding share a single result boundary."},
    {"file":"test_rule.py","module":"billing","role":"test","size":"normal","risk":"standard","ac":[1],"job":"Prove the boundary with literal expected amounts.","split":"The independent test author has complete input and output examples."}
  ]
}
~~~

- One part per exact output file, including files to edit. Inputs are the *minimal* existing files every writer can read. Only list reviewed, non-sensitive relative source paths. No folders, globs, hidden paths, instructions, credentials, local databases or generated caches. The host includes the owner's existing files. A writer gets no other writer's draft. Put all shared names, data shape and internal call signatures in contract, including transaction ownership. Make job concrete and self-contained.
- Give each AC both build and test coverage. Use both only for real colocated proof (e.g. inline language tests). Size tiny, normal or large estimates effort. Tiny siblings with identical module, role and prerequisites may share a session, at most three files. Equal optional bind strings explicitly bind related files and must explain why they cannot be verified apart. Never bind for convenience or to save a turn. Record a concrete English sentence of at least six words in split, including what remains coupled. Do not claim a quota or an arbitrary number of modules.
- Omit needs unless an author must inspect a delivered file and cannot use a stable contract or fixture. Example optional field: "needs":{"generated/types.py":"The generated union enumerates runtime variants unavailable in the source schema."}. Reference only outputs from other owners and explain each reason. Continuous integration and final verification are downstream of the graph.
- Assign risk from the work. Choose mechanical for a narrow rule, rendering change, fixture or routine test with concrete expected values. Use standard (default) for general development and test design. Reserve critical for hard integration, financial invariants or high-impact decisions. The compiler uses the highest risk within each group and at least standard for a large artifact or a consumer needing another delivery. Models and effort come only from the local policy. A missing configured model is a blocker, never an excuse to weaken proofs.
- Run python3 -B .agents/skills/tlc-plan/scripts/compose.py .specs/features/NAME then validate_plan.py NAME using the skill's script directory. On Windows replace python3 with py -3. Review every ready and blocked file against the requested scope. Correct the inventory and rerun both if needed. Keep parallel.json generated. For an actual build request proceed directly to tlc-implement. A planning-only request ends with the plan.
