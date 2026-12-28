#!/usr/bin/env python3
"""Reconcile CLI events with receipts. Measure process overlap separately from ID and activity windows."""
import argparse
from collections import defaultdict
from datetime import datetime
import json
from pathlib import Path
import sys
from autogate import require, read_json
from dispatch import decide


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


def measure(feature, partial=False):
    plan = read_json(feature/'parallel.json')
    fronts = {f['id']: f for f in plan['fronts']}
    rows = [json.loads(line) for line in (feature/'timeline.jsonl').read_text(encoding='utf-8').splitlines()]
    events = defaultdict(lambda: defaultdict(list))
    seen, active = set(), set()
    reservations, retries, recovered = {}, {}, {}
    state = read_json(feature/'dispatch-state.json')
    final = state['fronts']
    state['fronts'] = {}
    decisions = 0
    expected = set()
    previous_at = None
    for e in rows:
        stamp = number(e['at'])
        require(previous_at is None or stamp >= previous_at, 'out of order timeline')
        previous_at = stamp
        if e['label'] == 'resume':
            failed = {fid for fid, s in state['fronts'].items() if s['status'] == 'failed'}
            require(not active and not expected and not recovered and failed and sorted(failed) == e['ids'],
                    'invalid recovery boundary')
            for fid in e['ids']:
                previous = events[fid]
                require(fid not in retries and len(previous['start']) == len(previous['process_exit']) == 1
                        and len(previous['failed']) == 1 and len(previous['id']) <= 1
                        and previous['start'][0].get('route') == fronts[fid].get('route')
                        and e['reasons'][fid] in ('timeout', 'transport', 'local_io'),
                        'invalid interrupted attempt')
                recovered[fid] = dict(start=previous['start'][0]['at'], end=previous['failed'][0]['at'],
                                      resumed=e['at'], instance=(previous['id'] or [{}])[0].get('instance'))
                events[fid] = defaultdict(list)
                del state['fronts'][fid]
            continue
        if e['label'] == 'dispatch':
            decision = decide(plan, state)
            require(all(decision[name] == e[name] for name in ['ready', 'blocked', 'capacity'])
                    and decision['dispatch'] == e['ids'] and sorted(active) == e['active'],
                    'decision could not be reproduced')
            expected.update(e['ids'])
            for fid in e['ids']:
                reservations[fid] = e['at']
                active.add(fid)
                state['fronts'][fid] = dict(status='running', pool='codex-exec', instance='reserved-'+fid)
            decisions += 1
            continue
        fid, kind = e['front'], e['label']
        require(fid in active, 'event outside its reservation')
        if kind == 'retry':
            previous = events[fid]
            require(fid not in retries and fid not in recovered
                    and len(previous['start']) == len(previous['process_exit']) == 1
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
            require(fid in expected and number(e['at']) >= number(retries.get(fid, reservations[fid])),
                    'unassigned launch')
            expected.remove(fid)
        elif kind == 'id':
            require(fid not in expected and e['instance'] not in seen, 'unknown or repeated session')
            seen.add(e['instance'])
            state['fronts'][fid]['instance'] = e['instance']
        elif kind in ('accepted', 'failed'):
            active.remove(fid)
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
        for name in ('start','id','process_exit','accepted'):
            require(len(group[name]) == 1, f'{fid}: expected one {name}')
        actual_start = group['start'][0]['at']
        if fid in retries:
            require(r['attempts'] == 2 and r['start'] == reservations[fid]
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
    return dict(decisions=decisions, deliveries=len(results), metrics=metrics, retries=sorted(retries),
                recoveries=recovered, attempts=sum(e['label'] == 'start' for e in rows),
                elapsed=round(max(number(e['at']) for e in rows if e['label'] == 'process_exit')
                              - min(number(e['at']) for e in rows if e['label'] == 'start'),3),
                intervals=results)


if __name__ == '__main__':
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8', errors='replace')
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('directory', type=Path)
    try:
        print(json.dumps(measure(p.parse_args().directory), indent=2))
    except (ValueError, TypeError, KeyError, OSError) as exc:
        sys.exit(f'measure: {exc}')
