## TLC project workflow

If assigned a single local artifact, a review or a checks-only role by a coordinator, stay inside that assignment. Do not orchestrate, delegate, open a second queue or apply other deliveries.

For an ordinary product change in Portuguese or English, automatically use the project-local TLC workflow. Read .agents/skills/tlc-plan/SKILL.md for a new request. Continue directly to .agents/skills/tlc-implement/SKILL.md once a real build request and its scope have been recorded and validated. An existing plan continues there. An indivisible small ticket uses Intent. Read the project policy, let the queue choose local model assignments and proceed without a TLC approval pause. Do not count a preview or submitted task as finished work. A request for explanation, review or planning only never starts a build.

Respect the user's operating constraints. Never authorize publication, push, deployment, messaging, destructive operations, quota purchases or external charges on behalf of the user. Report blockers, retain evidence, and continue the remaining authorized independent work.

### Validation order

Program the full requested scope first by default. Run focused unit tests and quick compile or type checks while coding. Reconcile every criterion with the same coordinator, then run integration, full regression, E2E and independent review. Keep programming and acceptance counts separate. With shared-flow profiles use `--run --pipeline PROFILE`, then `--run --final-checks --pipeline FINAL`. Use `--incremental` for per-plan validation only on explicit request or when project policy requires it. Preserve active queues and their current modes.

### Resolve competing skill instructions

- The project copies of tlc-plan and tlc-implement own decomposition, assignments, integration and completion. Use one coordinator. For a configured develop-mix pivot follow .agents/skills/tlc-implement/references/flow.md. No competing plans, queues, per-author branches, worktree creation, nested agents or branch finishing routines.
- For programming, start with using-superpowers. Apply relevant Superpowers methods within each assignment, including TDD, systematic debugging and verification. Give them priority over Matt Pocock's techniques. Use grilling for unresolved consequential decisions, research for missing facts and writing-for-agents for durable instructions. Carry settled decisions forward. Apply the actual project and user authorization rules.
- Pin versions from the project. Use find-docs (Context7) for technical references. For public web research use Firecrawl and its appropriate search, scrape or crawl skill. The coordinator supplies reviewed references and applicable practice instructions to offline writers in the shared contract. Never relax isolation to fetch a skill. Record unavailable capabilities honestly.
- For UI work combine project-ui-design, ui-ux-pro-max and frontend-design with the project's visual sources. Add vercel-react-best-practices for React or Next.js. Use applicable Trail of Bits guidance for defensive work, including property-based-testing for invariants, modern-cpp for C++ and cvss-scoring for documented findings. CI/CD guidance may inform the pipeline. It creates no new release authority.
- Follow the user's communication preferences, including caveman when requested. For questions give the conclusion, benefits, downsides and reproducible evidence. Identify missing proof. Keep machine-readable records and acceptance criteria complete.
