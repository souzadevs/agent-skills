#!/usr/bin/env python3
"""Parallel execution customization, CC-BY-4.0; original TLC attribution retained.
Local deterministic evidence gate; does not attest external session identity or logs.
"""
import importlib.util
import json
import sys
from datetime import datetime
from pathlib import Path

DISPATCH_SECONDS = 30

def plan_errors(data):
    path = Path(__file__).resolve().parents[2] / 'tlc-plan/scripts/parallel_plan.py'
    try:
        spec = importlib.util.spec_from_file_location('tlc_parallel_plan', path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module.validate(data)
    except Exception as exc:
        return [f'parallel plan validator unavailable: {exc}']

def _validate(plan, data, root, require_review):
    errors = list(plan_errors(plan))
    if errors:
        return errors
    if not isinstance(data, dict):
        return ['execution must be an object']
    root = Path(root).resolve()
    fronts = {f['id']: f for f in plan['fronts']}
    capacity = plan['capacity']
    def time(value):
        try:
            result = datetime.fromisoformat(value.replace('Z', '+00:00'))
            if result.utcoffset() is None:
                raise ValueError('timezone required')
            return result.timestamp()
        except (TypeError, ValueError, AttributeError):
            errors.append(f'invalid timestamp with timezone: {value!r}')
            return None
    def evidence(value):
        try:
            p = Path(value)
            full = (root / p).resolve()
            if p.is_absolute() or '..' in p.parts or root not in full.parents:
                raise ValueError()
            if not full.is_file() or full.stat().st_size == 0:
                raise ValueError()
        except (TypeError, ValueError, OSError):
            errors.append(f'missing or unsafe nonempty evidence: {value!r}')
    def interval(row, label):
        if not isinstance(row, dict):
            errors.append(f'{label}: expected object')
            return None
        start, end = time(row.get('start')), time(row.get('end'))
        if start is None or end is None:
            return None
        if end <= start:
            errors.append(f'{label}: end must follow start')
            return None
        return start, end
    def execution(row, label):
        span = interval(row, label)
        if not isinstance(row, dict):
            return None
        if not isinstance(row.get('instance'), str) or not row['instance'].strip():
            errors.append(f'{label}: missing distinct instance')
        if row.get('source') not in ('subagent', 'codex-exec'):
            errors.append(f'{label}: source must be subagent or codex-exec')
        if not isinstance(row.get('delivery'), str) or not row['delivery'].strip():
            errors.append(f'{label}: missing delivery')
        evidence(row.get('evidence'))
        if row.get('measurement', 'worker-reported') not in ('observer', 'worker-reported'):
            errors.append(f'{label}: unknown timing measurement')
        if isinstance(row.get('instance'), str) and row['instance'] != row['instance'].strip():
            errors.append(f'{label}: instance must have no surrounding whitespace')
        return span
    rows = data.get('runs')
    if not isinstance(rows, list) or not rows:
        return errors + ['execution.runs must be a nonempty list']
    runs = []
    owners = {}
    for row in rows:
        span = execution(row, 'run')
        if not isinstance(row, dict):
            continue
        fid = row.get('front')
        if fid not in fronts:
            errors.append(f'unknown front: {fid!r}')
        instance = row.get('instance')
        if isinstance(instance, str):
            if instance in owners and owners[instance] != fid:
                errors.append('same instance reused across fronts')
            owners[instance] = fid
        if span and fid in fronts:
            runs.append((fid, *span, instance))
    # A stopped CLI turn is a real attempt. Its front is unavailable until
    # resumed. Automatic evidence binds these intervals to the observed log.
    outages = {}
    if data.get('recoveries'):
        if plan.get('version') != 'tlc-auto-1' or data.get('engine') != 'tlc-auto-1':
            return errors + ['only automatic CLI runs can record recoveries']
        intervals = [(fid, row) for fid, last in data['recoveries'].items()
                     for row in [*last.get('history', []), last]]
        for fid, recovery in intervals:
            previous = interval(recovery, 'interrupted attempt')
            resumed = time(recovery['resumed'])
            if fid not in fronts or not previous or resumed is None or resumed < previous[1]:
                return errors + ['invalid recovery']
            if not any(r[0] == fid and r[1] >= resumed for r in runs):
                return errors + ['missing resumed work']
            instance = recovery.get('instance')
            if instance:
                if instance in owners:
                    return errors + ['repeated interrupted instance']
                owners[instance] = fid
            runs.append((fid, *previous, instance))
            outages.setdefault(fid, []).append((previous[1], resumed))
    starts, ends = {}, {}
    for fid in fronts:
        mine = sorted((r for r in runs if r[0] == fid), key=lambda r:r[1])
        if not mine:
            errors.append(f'missing execution for {fid}')
        else:
            starts[fid], ends[fid] = mine[0][1], max(r[2] for r in mine)
            for a,b in zip(mine, mine[1:]):
                if b[1] < a[2]:
                    errors.append(f'concurrent runs for same front {fid}')
    if errors:
        return errors
    supply = []
    if 'shared_timeline' in data or any('author_slots' in row for row in rows):
        if plan.get('version') != 'tlc-auto-1' or data.get('engine') != 'tlc-auto-1':
            return ['only automatic CLI runs can record shared capacity']
        from measure import measure
        from autogate import read_json
        feature = (root / rows[0]['evidence']).resolve().parent.parent
        if feature.parent != root/'.specs'/'features' or read_json(feature/'parallel.json') != plan:
            return ['invalid shared author feature']
        recorded = read_json(feature/'execution.json')
        if (recorded['shared_timeline'] != data['shared_timeline'] or recorded['runs'] != rows):
            return ['shared author evidence changed']
        supply = measure(feature)['author_capacity']
        if not supply:
            return ['missing shared author evidence']
    for fid,f in fronts.items():
        for dep in f['depends_on']:
            if starts[fid] < ends[dep]:
                errors.append(f'{fid} starts before dependency {dep} delivered')
    blocks = data.get('blocks', [])
    if not isinstance(blocks, list):
        return errors + ['blocks must be a list']
    parsed_blocks = []
    for row in blocks:
        span = interval(row, 'block')
        if not isinstance(row, dict) or not span:
            continue
        fid, reason = row.get('front'), row.get('reason')
        detail = row.get('detail')
        if (fid not in fronts or reason not in ('capacity', 'dependency', 'conflict')
                or not isinstance(detail, str) or not detail.strip()):
            errors.append('block needs a known front, a reason and a nonempty detail')
            continue
        owner = row.get('blocked_by')
        if reason == 'conflict':
            evidence(row.get('evidence'))
            if owner == fid or owner not in fronts or row.get('resource') not in fronts[owner]['writes']:
                errors.append(f'{fid}: conflict needs the resource of a distinct blocking owner')
        if span[0] < min(starts.values()) or span[1] > ends[fid]:
            errors.append(f'{fid}: block outside the work interval')
        parsed_blocks.append((fid, *span, reason, owner))

    # Recompute vacancies at every start, finish, pause and unblock. Finish events
    # release their slots before starts at the same timestamp. Intervals are half-open.
    boundaries = sorted({t for _, s, e, _ in runs for t in (s, e)} |
                        {t for _, s, e, _, _ in parsed_blocks for t in (s, e)} |
                        {t for s, e, _ in supply for t in (s, e) if min(starts.values()) < t < max(ends.values())} |
                        {t for periods in outages.values() for pair in periods for t in pair})
    idle = {fid: 0 for fid in fronts}
    for left, right in zip(boundaries, boundaries[1:]):
        active = {fid for fid, s, e, _ in runs if s <= left < e}
        effective = next((limit for s, e, limit in supply if s <= left < e), capacity)
        if len(active) > effective:
            errors.append('concurrency exceeds capacity')
        ready = {fid for fid, f in fronts.items() if left < ends[fid]
                 and not any(s <= left < e for s, e in outages.get(fid, []))
                 and all(ends[d] <= left for d in f['depends_on'])}
        for fid, s, e, reason, owner in parsed_blocks:
            if s <= left < e:
                justified = fid not in active and (
                    (reason == 'capacity' and len(active) >= effective)
                    or (reason == 'dependency' and fid not in ready)
                    or (reason == 'conflict' and owner in active and fid in ready))
                if not justified:
                    errors.append(f'{fid}: unsubstantiated {reason} block')
                elif reason == 'conflict':
                    ready.discard(fid)
        if len(ready) > capacity and not str(plan.get('capacity_reason') or '').strip():
            errors.append('capacity_reason required for observed ready work above capacity')
        waiting = ready - active if len(active) < effective else set()
        for fid in fronts:
            idle[fid] = idle[fid] + right - left if fid in waiting else 0
            if idle[fid] > DISPATCH_SECONDS:
                errors.append(f'{fid}: avoidable idle exceeds {DISPATCH_SECONDS}s')
        # A short run may not consume an entire opportunity while a ready
        # sibling waits beside a free slot. A newly freed slot near the end
        # of a long run still receives the ordinary dispatch allowance.
        for running, start, end, _ in runs:
            if end != right:
                continue
            for pending in sorted(waiting):
                if idle[pending] >= end - start:
                    errors.append(f'missed overlap: {pending} ready with spare capacity throughout {running}')
    integration = data.get('integration')
    if not isinstance(integration, dict):
        errors.append('missing integration event')
        integration_time = None
    else:
        integration_time = time(integration.get('at'))
        evidence(integration.get('evidence'))
        if not isinstance(integration.get('instance'), str) or not integration['instance'].strip():
            errors.append('integration needs instance')
        if integration_time is not None and integration_time < max(ends.values()):
            errors.append('integration precedes a delivery')
    if require_review:
        reviews = data.get('reviews')
        if not isinstance(reviews, list) or not reviews:
            errors.append('missing independent review after integration')
        else:
            authors = set(owners) | {integration.get('instance') if isinstance(integration,dict) else None}
            for row in reviews:
                span = execution(row, 'review')
                if isinstance(row,dict) and row.get('instance') in authors:
                    errors.append('reviewer must be independent of authors/integrator')
                if span and (integration_time is None or span[0] < integration_time):
                    errors.append('review must start after integration')
    return sorted(set(errors))

def validate(plan, data, root, require_review=True):
    """Return errors, never exceptions; require_review=False only for pre-Verifier proofs."""
    try:
        return _validate(plan, data, root, require_review)
    except Exception as exc:
        return [f'invalid parallel execution: {type(exc).__name__}: {exc}']

def check_feature(directory, root=None, execution=True, require_review=True):
    directory = Path(directory).resolve()
    root = Path(root).resolve() if root else Path(directory.parent.parent.parent)
    try:
        plan = json.loads((directory/'parallel.json').read_text(encoding='utf-8'))
        from autogate import mapped, verify_receipts
        issues = plan_errors(plan)
        if not issues:
            issues = mapped(directory, plan)
        if issues or not execution:
            return issues
        data = json.loads((directory/'execution.json').read_text(encoding='utf-8'))
        return validate(plan, data, root, require_review) + verify_receipts(directory, root, plan, data)
    except (ValueError, OSError) as exc:
        return [f'parallel artifacts required: {exc}']

if __name__ == '__main__':
    import argparse
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('feature', type=Path)
    p.add_argument('--root', type=Path, default=Path.cwd())
    a = p.parse_args()
    issues = check_feature(a.feature, a.root)
    print('\n'.join(issues) if issues else 'parallel_run: PASS (local evidence only)')
    raise SystemExit(bool(issues))
