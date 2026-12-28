# Ready-queue dispatch

This reusable customization selects the maximum useful ready work within an validated plan, measured worker pools and a shared plan budget. It is a read-only Python 3.8+ standard-library helper. It does not launch workers, execute commands from the plan, edit status, record timing, or certify evidence. Existing plan and execution validators remain mandatory.

## Host contract

One coordinator owns the queue snapshot and all reservations. Before initial launch and after **every** delivery or failure:

1. Update the authoritative snapshot from observed worker state. Mark `completed` only after accepting the contracted deliverable. Failed work stays `failed`; its dependents remain blocked. A deliberate retry changes that front to `pending` after resolving the cause.
2. Measure native subagent capacity and Codex CLI capacity **separately**. Record the source of each limit in `evidence`; do not infer one backend's capacity from the other's limit or from hardware guesses. Document why a chosen limit is below ready demand. Zero means unavailable.
3. Call the dispatcher, reserve every returned assignment atomically, then launch one isolated worker per assignment. Replace the temporary reservation with the actual instance ID and record observed start time. Never let two queue owners dispatch from the same snapshot. Record observed finish, delivery and evidence separately for the execution validator.
4. Call again immediately after any release; do not wait for a batch, phase or wave. A ready module may begin while another module continues. Test authoring needs a stable contract; running integrated tests may need the delivered implementation.

`shared_budget` limits this plan's running workers and cannot exceed validated `parallel.json.capacity`. A pool's `capacity` is its total currently usable allocation; `occupied` counts **external jobs only**, excluding this plan's `running` fronts. External jobs reduce that backend's free slots, not the plan budget. For example, with plan budget 2, one unrelated native worker does not consume a second slot from the plan budget. Pool evidence must make this accounting explicit. Reconcile inconsistent snapshots before dispatch.

When a reduced `shared_budget` leaves ready work queued, put a specific `budget_reason` in the state before dispatch. For example, two slots may be reserved for an independent release review. Backend evidence alone cannot explain a lower policy ceiling. If a restriction persists, record the effective capacity and its reason in the map before execution, preserve the validated snapshot and follow the ordinary plan change rules. The dispatch explanation does not waive execution evidence.

## Read-only CLI

```sh
python3 .agents/skills/tlc-implement/scripts/dispatch.py --plan .specs/features/example/parallel.json --state .specs/features/example/dispatch-state.json
```

Use `python` where that is the Python 3 command. Paths use `pathlib`; JSON files use UTF-8 and accept LF or CRLF. Output is one ASCII-safe JSON object. Exit status is 0 for a valid decision, including no work available; 2 means invalid input and returns `{"errors":[...]}`. No input files are changed. Unknown front IDs, invalid graphs, conflicting ownership, missing pool evidence, duplicate running instances, overbooking and undelivered running dependencies are rejected.

Minimal state (all omitted known fronts default to `pending`):

```json
{
  "owner": "single-coordinator",
  "shared_budget": 2,
  "pools": {
    "subagent": {"capacity": 2, "occupied": 0, "evidence": "Host reports two currently usable native worker slots."},
    "codex-exec": {"capacity": 0, "occupied": 0, "evidence": "No separate CLI allocation has been established."}
  },
  "fronts": {
    "Contract": {"status": "completed"},
    "Server_tests": {"status": "pending"},
    "Browser_tests": {"status": "pending"}
  }
}
```

For a validated graph `Contract -> Server_tests, Browser_tests`, this returns both IDs in `dispatch` and their selected backend in `assignments`. A pending front can specify `pool: "subagent"` or `pool: "codex-exec"` when it requires a backend. Without that restriction either backend is eligible. A running row requires `status`, `pool` and a distinct nonempty `instance`.

Plan order provides stable selection priority. Pool matching moves a flexible assignment to an alternative free backend when necessary to admit a restricted front; an early flexible front must not waste the only native slot while a CLI slot is free. Shared resources are already assigned exclusively by the plan validator; the dispatcher adds no phase barriers.

## Reproducible comparison without worker charges

```sh
python3 .agents/skills/tlc-implement/scripts/dispatch_selftest.py
```

The selftest compares the same four-root graph at two and four slots, asserts single-module Server/Browser authoring fan-out, incremental cross-module refill, external occupancy, unavailable pools, flexible/restricted pool matching, failed dependencies, malformed snapshots and read-only UTF-8/CRLF CLI behavior. It creates only temporary fixture files and starts no worker CLIs. These are deterministic scheduler tests, **not** evidence of real agent overlap, measured speedup, or real backend capacity.

For a real run, save successive observed snapshots and dispatcher outputs in the local evidence area, alongside actual instance IDs, timestamps and deliveries. The helper cannot authenticate prose capacity evidence, enforce a host's atomic reservation, prove a worker launched, or determine whether the agent decomposed a module sufficiently. Independent review must check those claims and the existing execution gate checks reported intervals.

## Programmatic API

Load `scripts/dispatch.py` with Python's `importlib.util`, then call `decide(plan_dict, state_dict)`. It returns the same JSON-compatible decision or raises `ValueError` for invalid inputs. Both arguments remain unchanged. The host may use its own callbacks to reserve and launch the returned assignments; this library intentionally never accepts an executable command from a plan.
