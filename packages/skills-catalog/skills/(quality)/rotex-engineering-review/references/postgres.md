# PostgreSQL and database tuning

Match the actual server version and available extensions. A Compose image describes that environment only. Use sanitized data, representative distributions and an isolated test database for experiments. Keep production configuration unchanged during review.

## Diagnose before recommending a change

1. Follow one app action. Count queries and rows returned. Separate client retries, pool wait, lock wait, execution time and transfer time. Locate repeated queries per row, deep offsets, full counts, sorts, unbounded exports and searches with uneven selectivity.
2. If available, compare calls, total execution time and rows in `pg_stat_statements` over comparable windows. Use request traces for tail latency. Check active waits and blocking transactions first. A slow request can spend most of its time outside SQL.
3. Read the plan. Compare estimated and actual rows, loops, buffers, spills and affected predicates. A sequential scan can be efficient. `EXPLAIN ANALYZE` executes the statement. Use plain `EXPLAIN` for inspection, and measured execution only on approved safe test data. Rollback alone cannot undo every external effect.
4. Compare alternatives under the same data and load. Include write cost, index space and maintenance. For keyset pagination, require a stable tie-breaker and account for direct page jumps and total-count requirements. Preserve office filters in data and count queries.
5. For pool or memory changes, consider all replicas, active sessions, concurrent sorts or hashes and parallel workers. `work_mem` is an operation budget. Do not derive a global value from connection count alone. Preserve durability and recovery guarantees.

## Schema and data changes

Check lock mode and duration for the exact statement and version. Estimate rewrite size, old rows, backfill batches, index build constraints, mixed-version clients and recovery. Test forward migration, interruption, retry, validation and the supported rollback or forward repair. Compare before/after totals and business invariants.

Optional reading: [Supabase Postgres practices](https://github.com/supabase/agent-skills/blob/c9be0e931b7930f7d02126d04774d904c381e7d7/skills/supabase-postgres-best-practices/SKILL.md), [Microsoft query diagnostics](https://github.com/microsoft/postgres-skills/blob/b10cde4de34568635468280fe3ac6ce4ba9f50e2/plugin/skills/postgresql-best-practices/references/postgresql-query-performance.md), PostgreSQL 18 [plans](https://www.postgresql.org/docs/18/sql-explain.html), [memory](https://www.postgresql.org/docs/18/runtime-config-resource.html), [paging](https://www.postgresql.org/docs/18/queries-limit.html) and [schema changes](https://www.postgresql.org/docs/18/sql-altertable.html).
