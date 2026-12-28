#!/usr/bin/env python3
"""Read-only TLC ready-queue dispatcher. Customization; original TLC license retained.

The host owns launching, atomic reservations, status updates and observed evidence.
This helper validates snapshots and selects work; it never executes plan commands.
"""
import argparse
import importlib.util
import json
import sys
from pathlib import Path

POOLS = ('subagent', 'codex-exec')
STATUSES = ('pending', 'running', 'completed', 'failed')


def _plan_errors(plan):
    path = Path(__file__).resolve().with_name('parallel_run.py')
    spec = importlib.util.spec_from_file_location('tlc_dispatch_parallel_run', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.plan_errors(plan)


def _integer(value, name, minimum=0):
    if type(value) is not int or value < minimum:
        raise ValueError(name + ' must be an integer >= ' + str(minimum))
    return value


def _text(value, name):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(name + ' must be a nonempty string')
    return value


def decide(plan, state):
    """Return a deterministic dispatch decision; raise ValueError on invalid input.

    Each call uses one authoritative snapshot. No state or files are changed.
    Pool order breaks ties only; capacity is independent for each worker backend.
    """
    issues = _plan_errors(plan)
    if issues:
        raise ValueError('invalid parallel plan: ' + '; '.join(issues))
    if not isinstance(state, dict):
        raise ValueError('state must be an object')
    _text(state.get('owner'), 'owner')
    budget = _integer(state.get('shared_budget'), 'shared_budget', 1)
    if budget > plan['capacity']:
        raise ValueError('shared_budget exceeds approved plan capacity')
    pools = state.get('pools')
    if not isinstance(pools, dict) or set(pools) != set(POOLS):
        raise ValueError('pools must contain exactly subagent and codex-exec')
    available, external = {}, 0
    for name in POOLS:
        row = pools[name]
        if not isinstance(row, dict):
            raise ValueError(name + ' pool must be an object')
        capacity = _integer(row.get('capacity'), name + '.capacity')
        occupied = _integer(row.get('occupied'), name + '.occupied')
        _text(row.get('evidence'), name + '.evidence')
        if occupied > capacity:
            raise ValueError(name + '.occupied exceeds pool capacity')
        available[name] = capacity - occupied
        external += occupied
    fronts = {front['id']: front for front in plan['fronts']}
    rows = state.get('fronts')
    if not isinstance(rows, dict) or any(fid not in fronts for fid in rows):
        raise ValueError('fronts must be an object containing only known front IDs')
    statuses, preferences, instances = {}, {}, set()
    active = 0
    for fid in fronts:
        row = rows.get(fid, {'status': 'pending'})
        if not isinstance(row, dict) or row.get('status') not in STATUSES:
            raise ValueError(fid + ': unknown or missing status')
        status = row['status']
        statuses[fid] = status
        pool = row.get('pool')
        if pool is not None and pool not in POOLS:
            raise ValueError(fid + ': unknown worker pool')
        preferences[fid] = pool
        if status == 'running':
            if pool not in POOLS:
                raise ValueError(fid + ': running work requires pool')
            instance = _text(row.get('instance'), fid + '.instance')
            if instance in instances:
                raise ValueError('running fronts require distinct instances')
            instances.add(instance)
            available[pool] -= 1
            active += 1
    if min(available.values()) < 0:
        raise ValueError('running fronts exceed measured pool capacity')
    if active > budget:
        raise ValueError('running fronts exceed shared_budget')
    for fid, front in fronts.items():
        if statuses[fid] in ('running', 'completed') and any(
                statuses[dep] != 'completed' for dep in front['depends_on']):
            raise ValueError(fid + ': running or completed work has undelivered dependencies')
    slots = budget - active
    ready, blocked, assignments = [], [], []
    allocations = {name: [] for name in POOLS}

    def place(fid, visited):
        eligible = (preferences[fid],) if preferences[fid] else POOLS
        for name in eligible:
            if name in visited:
                continue
            visited.add(name)
            if len(allocations[name]) < available[name]:
                allocations[name].append(fid)
                return True
            for incumbent in list(allocations[name]):
                if place(incumbent, visited):
                    allocations[name].remove(incumbent)
                    allocations[name].append(fid)
                    return True
        return False
    for fid, front in fronts.items():
        if statuses[fid] != 'pending':
            continue
        if any(statuses[dep] != 'completed' for dep in front['depends_on']):
            blocked.append(fid)
            continue
        ready.append(fid)
        if slots > 0 and place(fid, set()):
            slots -= 1
    # Pool evidence describes supply. A lower policy ceiling needs its own
    # explanation whenever it would leave otherwise ready work queued.
    if budget < plan['capacity'] and active + len(ready) > budget:
        _text(state.get('budget_reason'), 'budget_reason for reducing the approved capacity')
    for fid in ready:
        for name in POOLS:
            if fid in allocations[name]:
                assignments.append({'front': fid, 'pool': name})
    available = {name: available[name] - len(allocations[name]) for name in POOLS}
    return {'dispatch': [row['front'] for row in assignments],
            'assignments': assignments, 'ready': ready, 'blocked': blocked,
            'capacity': {'shared_budget': budget, 'running': active,
                         'external_occupied': external, 'remaining': slots,
                         'remaining_by_pool': available}}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--plan', required=True, type=Path)
    parser.add_argument('--state', required=True, type=Path)
    args = parser.parse_args(argv)
    try:
        plan = json.loads(args.plan.read_text(encoding='utf-8'))
        state = json.loads(args.state.read_text(encoding='utf-8'))
        result = decide(plan, state)
    except (OSError, ValueError, TypeError, ImportError, AttributeError) as exc:
        print(json.dumps({'errors': [str(exc)]}, ensure_ascii=True))
        return 2
    print(json.dumps(result, ensure_ascii=True))
    return 0


if __name__ == '__main__':
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    raise SystemExit(main())
