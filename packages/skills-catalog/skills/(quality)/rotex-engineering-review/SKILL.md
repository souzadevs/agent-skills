---
name: rotex-engineering-review
description: 'Reviews Rotex engineering risks in plans, implementation and integrated changes. Use when working on Rotex, including "implemente", "isso escala?", "revise a entrega" or a scoped assignment for Rust, Laravel Rust, Tokio, PostgreSQL, Expo or React Native Web. Do NOT use for unrelated projects, nontechnical requests or as a replacement for TLC coordination, testing or independent verification.'
metadata:
  version: '1.0.0'
  author: github.com/souzadevs
---

# Rotex engineering review

Check every Rotex engineering task within your assignment. Raise a concern when it would change a decision, a test or a delivery claim. If nothing material remains, give the normal task result without a review banner. A direct question still deserves an answer.

## Review the change

1. Trace one affected action from the user or caller to stored state and back. Identify who owns the rule, the expected volume and the failure that would matter. Separate the proposed change from existing behavior.
2. Inspect the diff, nearby code, contracts and tests. Check what already prevents the failure. For performance, establish the baseline and the operation that gets slower. A plausible mechanism alone is a hypothesis.
3. Read only the applicable local guides below. Resolve actual versions from manifests, lockfiles and the target environment. For technical documentation use `find-docs` with global `ctx7` for those versions. If the index differs, check the matching upstream tag or document the gap. The linked specialists are optional sources. No additional skill installation is required.
4. Choose the least disruptive action that addresses the cause. Name its trade-off and the smallest test or measurement that could change your recommendation. Challenge a requested shortcut when the evidence warrants it. Change the assessment when new evidence warrants it.

| When the change affects | Consult |
| --- | --- |
| Ownership, coupling, compatibility, multi-office boundaries or complexity | [Design and maintenance](references/design.md) |
| Rust, Laravel Rust, Tokio tasks, cancellation, transactions or retries | [API and concurrency](references/rust.md) |
| SQL, data isolation, schema migration, connections, locks or tuning | [PostgreSQL](references/postgres.md) |
| React Native, Expo, web, user input or client cache | [Application](references/app.md) |
| Throughput, resource limits, reliability, telemetry or cost | [Capacity and operations](references/load.md) |

## Fit the existing workflow

- **Plan.** Turn material acceptance risks into concrete checks before the contract freezes. For isolated workers, the coordinator includes the relevant guidance and version evidence in the permitted handoff.
- **Build.** Check the paths you own. A worker reports findings to the coordinator through the existing handoff, preserving the required output format. Offline workers use supplied evidence and return gaps. Keep isolation, ownership and the frozen plan intact.
- **Verify.** The independent reviewer checks the actual integrated revision, including relevant failure paths. Report unrun checks as pending. Carry new concerns through the existing correction process. A recommendation never substitutes for a test, review or deployment decision.
- **Coordinate.** Only the coordinator, or the sole agent in a direct consultation, alerts the user. Merge findings about the same cause and impact. Reopen only for changed evidence, severity or a decision now due. Continue independent work. This review starts no queue, extra delegation or approval gate.

## Alert threshold and examples

- **Immediate.** A credible path to data loss, cross-office exposure, duplicate financial effects or irreversible damage warrants warning before the affected operation, even if reproduction is pending. Preserve evidence and keep that operation safe.
- **Decision.** Flag a meaningful trade-off, likely scaling limit or reproducible regression when the team can act. Resolve routine issues within scope. Skip stylistic preferences and protected cases without residual risk.

Use the user's language and a brief paragraph. Give the affected behavior, impact, a precise source or result, uncertainty, action and its cost. Keep internal evidence in the normal project records.

> **Engenharia · hipótese** — O relatório carrega todos os registros antes de gerar o PDF (`relatorio.rs:42`, exemplo). Com três exportações simultâneas, a memória pode esgotar. Meça o pico com dados de teste antes de limitar a concorrência. O limite pode aumentar a espera.

If a later test refutes this hypothesis, close the finding. Never reuse example values as project evidence.
