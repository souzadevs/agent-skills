#!/usr/bin/env python3
"""Reconcile CLI events with receipts. Measure process overlap separately from ID and activity windows."""
import argparse
from collections import defaultdict
from datetime import datetime
import json
from pathlib import Path
import re
import sys
from autogate import digest, require, read_json
from dispatch import decide
from tlc_slots import Replay, available


def number(stamp):
    return datetime.fromisoformat(stamp).timestamp()


def peak(intervals):
    points = []
    for fid, start, end in intervals:
        if number(end) > number(start):
            points.extend([(start, 1, fid), (end, -1, fid)])
    active, highest, seconds = set(), [], 0
    last = None
    for stamp, delta, fid in sorted(points, key=lambda x:(number(x[0]), x[1])):
        if last is not None and len(active) == len(highest):
            seconds += number(stamp) - number(last)
        if delta == 1:
            active.add(fid)
        else:
            active.remove(fid)
        if len(active) > len(highest):
            highest, seconds = sorted(active), 0
        last = stamp
    return dict(count=len(highest), example=highest, seconds=round(seconds, 3))


def slot_usage(rows, intervals=None):
    """Integrate CLI slot-seconds over recorded plan time, including failed attempts."""
    current, held = set(), set()
    previous = ceiling = None
    budget = reserved = processes = 0.0
    for event in rows:
        stamp = number(event['at'])
        if previous is not None and event['label'] != 'resume':
            seconds = stamp - previous
            budget += seconds * ceiling
            reserved += seconds * len(held)
            processes += seconds * len(current)
        previous = stamp
        label = event['label']
        if label == 'dispatch':
            capacity = event['capacity']
            ceiling = capacity.get('effective', capacity['shared_budget'])
            held.update(event['ids'])
        elif label == 'start':
            if event['front'] in current:
                return None
            current.add(event['front'])
        elif label == 'process_exit':
            if event['front'] not in current:
                return None
            current.remove(event['front'])
        elif label in ('accepted', 'failed'):
            if event['front'] in current:
                return None
            held.remove(event['front'])
        elif label == 'resume':
            # No observation between runs. The next dispatch sets a new ceiling.
            ceiling = 0
        if ceiling is None or not current <= held or len(held) > ceiling:
            return None
    if intervals is not None:
        budget = sum((right - left) * slots for left, right, slots in intervals)
    if held or current or not budget:
        return None
    return dict(effective_slot_s=round(budget, 6), reserved_slot_s=round(reserved, 6),
                process_s=round(processes, 6), unreserved_slot_s=round(budget - reserved, 6))


def recorded_delay(feature, report):
    """Measure a declared handoff. This never verifies or promotes the candidate."""
    if report['incomplete'] or not report['intervals']:
        return None
    try:
        data = read_json(feature/'execution.json')
        runs = {r['front']: r for r in data['runs']}
        if len(runs) != len(data['runs']) or len(runs) != len(report['intervals']):
            return None
        for row in report['intervals']:
            fid = row['front']
            if runs[fid] != read_json(feature/'receipts'/(fid+'.json')) or not runs[fid]['accepted']:
                return None
        start = max(number(row['accepted']) for row in report['intervals'])
        end = number(data['integration']['at'])
        return round(end - start, 6) if end >= start else None
    except (OSError, ValueError, TypeError, KeyError, AttributeError, OverflowError):
        return None


def measure(feature, partial=False):
    plan = read_json(feature/'parallel.json')
    fronts = {f['id']: f for f in plan['fronts']}
    log = (feature/'timeline.jsonl').read_text(encoding='utf-8')
    rows = [json.loads(line) for line in log.splitlines()]
    shared = any('shared' in row for row in rows)
    if shared:
        require(read_json(feature/'execution.json').get('shared_timeline') == digest(log.encode('utf-8')),
                'shared author timeline changed')
    replay = Replay(feature.name, plan['capacity'])
    limits = {}
    events = defaultdict(lambda: defaultdict(list))
    seen, active = set(), set()
    reservations, retries, recovered = {}, {}, {}
    counts, drafts, first = defaultdict(int), {}, {}
    state = read_json(feature/'dispatch-state.json')
    final = state['fronts']
    state['fronts'] = {}
    decisions = 0
    allocations, released, before_start = [], {}, []
    expected = set()
    previous_at = None
    for e in rows:
        stamp = number(e['at'])
        require(previous_at is None or stamp >= previous_at, 'out of order timeline')
        previous_at = stamp
        if e['label'] == 'resume':
            replay.reset()
            released.clear()  # An interruption is not scheduler latency.
            failed = {fid for fid, s in state['fronts'].items() if s['status'] == 'failed'}
            require(not active and not expected and failed and sorted(failed) == e['ids'],
                    'invalid recovery boundary')
            for fid in e['ids']:
                previous = events[fid]
                require(len(previous['start']) == len(previous['process_exit']) == 1
                        and len(previous['failed']) == 1 and len(previous['id']) <= 1
                        and previous['start'][0].get('route') == fronts[fid].get('route')
                        and e['reasons'][fid] in ('timeout', 'transport', 'local_io', 'clarification'),
                        'invalid interrupted attempt')
                original = previous['process_exit'][0]
                reason = e['reasons'][fid]
                require(original.get('transient') == reason or
                        (original.get('transient') is None and reason in ('local_io', 'clarification')),
                        'interruption reason changed')
                old = recovered.get(fid)
                recovered[fid] = dict(start=first[fid], end=previous['failed'][0]['at'],
                                      resumed=e['at'], instance=(previous['id'] or [{}])[0].get('instance'))
                if old:
                    recovered[fid]['history'] = old.get('history', []) + [
                        {k:v for k,v in old.items() if k != 'history'}]
                if e['reasons'][fid] == 'clarification':
                    original = previous['process_exit'][0]
                    checksum = e.get('clarification_sha256', '')
                    require(fid not in retries and not old and len(failed) == 1 and len(state['fronts']) == len(fronts)
                            and original.get('transient') is None and original.get('code') == 0
                            and recovered[fid]['instance'] and re.fullmatch(r'[0-9a-f]{64}', checksum)
                            and previous['failed'][0]['error'] == f'ValueError {fid}: no explicit delivery. See private events',
                            'invalid clarification evidence')
                    recovered[fid]['clarification_sha256'] = checksum
                events[fid] = defaultdict(list)
                del state['fronts'][fid]
            continue
        if e['label'] in ('dispatch', 'accepted', 'failed'):
            effective = replay.observe(e, len(active), stamp)
        if e['label'] == 'dispatch':
            snapshot = available(state, replay.limit, len(replay.foreign)) if replay.limit else state
            decision = decide(plan, snapshot)
            if replay.limit:
                decision['capacity']['effective'] = effective
            require(all(decision[name] == e[name] for name in ['ready', 'blocked', 'capacity'])
                    and decision['dispatch'] == e['ids'] and sorted(active) == e['active'],
                    'decision could not be reproduced')
            allocations.append(dict(at=e['at'], **decision['allocation'], ids=e['ids'],
                                    blocked=e['blocked'], running=len(active),
                                    release_to_decision_s={k: round(stamp - t, 6) for k, t in released.items()}))
            released.clear()
            expected.update(e['ids'])
            for fid in e['ids']:
                limits[fid] = replay.limit
                counts[fid] = 0
                reservations[fid] = e['at']
                active.add(fid)
                state['fronts'][fid] = dict(status='running', pool='codex-exec', instance='reserved-'+fid)
            decisions += 1
            continue
        fid, kind = e['front'], e['label']
        require(fid in active, 'event outside its reservation')
        if kind == 'retry':
            previous = events[fid]
            require(len(previous['start']) == len(previous['process_exit']) == 1
                    and len(previous['id']) <= 1 and previous['process_exit'][0].get('transient') == e['reason']
                    and e['reason'] in ('timeout', 'transport', 'local_io')
                    and previous['start'][0].get('route') == fronts[fid].get('route')
                    and number(previous['start'][0]['at']) <= number(previous['process_exit'][0]['at'])
                    <= number(e['at']), 'invalid retry')
            retries[fid] = e['at']
            events[fid] = defaultdict(list)
            expected.add(fid)
            continue
        events[fid][kind].append(e)
        if kind == 'start':
            require(fid in expected and number(e['at']) >= number(retries[fid] if counts[fid] else reservations[fid]),
                    'unassigned launch')
            if not counts[fid]:
                first[fid] = e['at']
            counts[fid] += 1
            expected.remove(fid)
        elif kind == 'draft':
            require(len(events[fid]['draft']) == 1 and len(events[fid]['process_exit']) == 1
                    and (e['files'] or fid in drafts) and set(e['files']) <= set(fronts[fid]['writes'])
                    and all(re.fullmatch(r'[0-9a-f]{64}', h) for h in e['files'].values()), 'invalid draft')
            if e['files']:
                drafts[fid] = dict(attempt=e['attempt'], files=e['files'])
            else:
                del drafts[fid]
        elif kind == 'id':
            require(fid not in expected and e['instance'] not in seen, 'unknown or repeated session')
            seen.add(e['instance'])
            state['fronts'][fid]['instance'] = e['instance']
        elif kind in ('accepted', 'failed'):
            if partial and kind == 'failed' and fid in expected:
                require(set(events[fid]) == {'failed'}, 'unexpected events before launch')
                expected.remove(fid)
                before_start.append(fid)
            active.remove(fid)
            released[fid] = stamp
            if kind == 'accepted':
                state['fronts'][fid]['status'] = 'completed'
            else:
                state['fronts'][fid] = dict(status='failed', pool='codex-exec')
        else:
            require(kind in ('activity','process_exit'), 'unknown event')
    require(not active and not expected and state['fronts'] == final and
            (partial or set(final) == set(fronts) and all(v['status'] == 'completed' for v in final.values())),
            'incomplete or inconsistent execution')
    results = []
    for fid, front in fronts.items():
        if partial and final.get(fid, {}).get('status') != 'completed':
            continue
        group = events[fid]
        r = read_json(feature/'receipts'/(fid+'.json'))
        require(r.get('author_slots') == limits[fid], 'shared ceiling differs from receipt')
        for name in ('start','id','process_exit','accepted'):
            require(len(group[name]) == 1, f'{fid}: expected one {name}')
        actual_start = group['start'][0]['at']
        if counts[fid] > 1:
            require(r['attempts'] == counts[fid] and r['start'] == reservations[fid]
                    and r['attempt_start'] == actual_start, 'missing retry evidence')
        else:
            require(r['start'] == actual_start and r.get('attempts', 1) == 1, 'missing start evidence')
        require(r['instance'] == group['id'][0]['instance'] == group['accepted'][0]['instance']
                and r['pid'] == group['start'][0]['pid']
                and r['process_end'] == group['process_exit'][0]['at']
                and r['exit_code'] == group['process_exit'][0]['code'] == 0
                and r['files'] == group['accepted'][0]['files'], f'{fid}: timeline mismatch')
        require(r.get('requested_route') == group['start'][0].get('route') == front.get('route'),
                f'{fid}: assigned model does not match launch')
        times = [e['at'] for e in group['activity']]
        require(number(actual_start) <= number(group['id'][0]['at']) <= number(r['process_end'])
                <= number(r['end']) <= number(group['accepted'][0]['at']), 'inconsistent time order')
        results.append(dict(front=fid, files=front['writes'], roles=front['roles'], pid=r['pid'], route=front.get('route'),
                            instance=r['instance'], start=actual_start, identified=group['id'][0]['at'],
                            first=min(times, default=None), last=max(times, default=None),
                            end=r['process_end'], accepted=group['accepted'][0]['at']))
    metrics = {}
    for role in ('all', 'build', 'test', 'both'):
        items = [r for r in results if role == 'all' or role in r['roles']]
        metrics[role] = {name: peak([(r['front'], r[k], r[j]) for r in items if r[k] and r[j]])
                         for name, k, j in [('processes','start','end'),('sessions','identified','end'),
                                            ('activity_windows','first','last')]}
    starts = [number(e['at']) for e in rows if e['label'] == 'start']
    ends = [number(e['at']) for e in rows if e['label'] == 'process_exit']
    intervals = replay.intervals if shared else None
    return dict(decisions=decisions, allocations=allocations, slot_usage=slot_usage(rows, intervals),
                author_capacity=intervals,
                failed_before_start=before_start,
                incomplete=sorted(set(fronts) - {r['front'] for r in results}),
                deliveries=len(results), metrics=metrics, retries=sorted(retries),
                drafts=drafts, recoveries=recovered, attempts=sum(e['label'] == 'start' for e in rows),
                elapsed=round(max(ends) - min(starts), 3) if starts and len(starts) == len(ends) else None,
                intervals=results)


if __name__ == '__main__':
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8', errors='replace')
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('directory', type=Path)
    p.add_argument('--partial', action='store_true', help='diagnose a stopped run, exit 1 for unfinished fronts')
    try:
        args = p.parse_args()
        result = measure(args.directory, partial=args.partial)
        result['last_acceptance_to_recorded_integration_s'] = recorded_delay(args.directory, result)
        print(json.dumps(result, indent=2))
        if result['incomplete']:
            sys.exit(1)
    except (ValueError, TypeError, KeyError, OSError) as exc:
        print(f'measure: {exc}', file=sys.stderr)
        sys.exit(2)
