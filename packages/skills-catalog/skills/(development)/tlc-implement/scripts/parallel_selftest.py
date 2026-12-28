#!/usr/bin/env python3
"""Parallel execution local customization CC-BY-4.0: deterministic scheduling mutants."""
import copy
import json
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from parallel_run import validate, check_feature

HERE = Path(__file__).resolve().parent

def artifacts():
    return (json.loads((HERE/'fixtures/parallel.json').read_text(encoding='utf-8')),
            json.loads((HERE/'fixtures/execution.json').read_text(encoding='utf-8')))

def seed(root):
    root = Path(root)
    feature = root/'.specs/features/billing'
    feature.mkdir(parents=True, exist_ok=True)
    for name in ('parallel.json','execution.json'):
        (feature/name).write_text((HERE/'fixtures'/name).read_text(encoding='utf-8'), encoding='utf-8')
    (feature/'parallel-evidence.txt').write_text('Synthetic fixture only: never claim as real pilot evidence.\n', encoding='utf-8')

def queue_regressions(plan, data, root):
    """Synthetic queue traces only. They never substitute for actual worker receipts."""
    def at(seconds):
        return (datetime(2025, 1, 1, tzinfo=timezone.utc) + timedelta(seconds=seconds)).isoformat()

    def scenario(rows, capacity=2):
        p, d = copy.deepcopy(plan), copy.deepcopy(data)
        p.update(capacity=capacity, fronts=[], capacity_reason='Synthetic queue configured with two available worker slots')
        d['runs'] = []
        for fid, dependencies, start, end in rows:
            reason = {dep: f"Consumes the schema fixture built by {dep} for the checkout contract" for dep in dependencies}
            front = dict(id=fid, depends_on=list(dependencies), writes=[fid + '.py'],
                         module='checkout' if fid in ('ServerTests', 'BrowserTests') else 'contracts',
                         split='Keep the fixture producer separate from independent assertion authors.',
                         deliverable=fid, contract='checkout fixture v1',
                         why='Requires the finalized checkout fixture to determine expected fields',
                         dependency_evidence=reason)
            p['fronts'].append(front)
            run = dict(data['runs'][0], front=fid, instance='worker-' + fid, start=at(start), end=at(end))
            d['runs'].append(run)
        d['integration']['at'] = at(300)
        d['reviews'][0].update(start=at(301), end=at(320))
        return p, d

    def check(rows, expected=None):
        p, d = scenario(rows)
        errors = validate(p, d, root)
        assert (not errors if expected is None else any(expected in e for e in errors)), (rows, errors)

    for roots in [[('Contract', [], 0, 20)], [('X', [], 0, 20), ('Y', [], 0, 20)]]:
        deps = [r[0] for r in roots]
        ready = roots + [('ServerTests', deps, 21, 31)]
        check(ready + [('BrowserTests', deps, 22, 32)])
        check(ready + [('BrowserTests', deps, 31, 41)], 'missed overlap')
    check([('A', [], 0, 60), ('B', [], 0, 61), ('C', ['A'], 63, 99)])
    check([('A', [], 0, 60), ('B', [], 0, 180), ('C', ['A'], 63, 99)])
    check([('A', [], 0, 60), ('B', [], 0, 180), ('C', ['A'], 180, 200)], 'avoidable idle')
    check([('A', [], 0, 60), ('B', [], 0, 61), ('C', ['A'], 91, 99)], 'avoidable idle')
    check([('A', [], 0, 60), ('B', [], 0, 61), ('C', [], 62, 80), ('D', [], 63, 85)])
    p, d = scenario([('A', [], 0, 12), ('B', [], 12, 20)])
    d['blocks'] = [dict(front='B', start=at(0), end=at(12), reason='conflict',
                        resource='A.py', blocked_by='A', detail='Temporary exclusive fixture lease',
                        evidence=d['runs'][0]['evidence'])]
    assert not validate(p, d, root), validate(p, d, root)
    d['blocks'][0]['resource'] = 'unclaimed'
    assert validate(p, d, root)
    print('queue_regressions: PASS (11 scheduling scenarios)')


def ticket_regressions(root):
    from validate_checks import check_file
    folder = root / '.specs/features/ticket'
    folder.mkdir()
    checks = folder / 'checks.md'
    checks.write_text((HERE / 'fixtures/checks.md').read_text(encoding='utf-8'), encoding='utf-8')
    plan, _ = artifacts()
    path = folder / 'parallel.json'

    def issues():
        path.write_text(json.dumps(plan), encoding='utf-8')
        return check_file(str(checks))[0]

    assert any('atomic front' in e for e in issues())
    plan['fronts'] = plan['fronts'][:1]
    assert any('why' in e for e in issues())
    plan['fronts'][0]['why'] = 'Only one assertion and its private fixture change together.'
    assert not issues(), issues()
    checks.write_text(checks.read_text(encoding='utf-8').replace('## Intent', '## Missing'), encoding='utf-8')
    assert any('Intent' in e for e in issues())
    print('ticket_regressions: PASS (atomicity, rationale and Intent)')


def main():
    count = 0
    with tempfile.TemporaryDirectory() as folder:
        root=Path(folder); seed(root)
        plan,data=artifacts()
        queue_regressions(plan, data, root)
        ticket_regressions(root)
        assert not validate(plan,data,root), validate(plan,data,root)
        def bad(label, change, fragment):
            nonlocal count
            p,d=copy.deepcopy(plan),copy.deepcopy(data)
            change(p,d)
            errors=validate(p,d,root)
            assert any(fragment in e for e in errors), (label, errors)
            count += 1
        bad('cycle',lambda p,d:p['fronts'][0].update(depends_on=['C'],why='cycle'), 'cycle')
        bad('write conflict',lambda p,d:p['fronts'][1].update(writes=['a/']), 'conflicting ownership')
        bad('same instance',lambda p,d:d['runs'][1].update(instance='agent-A'), 'same instance')
        bad('missing proof',lambda p,d:d['runs'][0].update(evidence='absent'), 'evidence')
        bad('timezone',lambda p,d:d['runs'][0].update(start='2026-12-28T12:00:00'), 'timestamp')
        bad('missing run',lambda p,d:d['runs'].pop(), 'missing execution')
        bad('early dependency',lambda p,d:d['runs'][2].update(start='2026-12-28T12:00:20+00:00'), 'dependency')
        bad('delayed refill',lambda p,d:d['runs'][2].update(start='2026-12-28T12:03:00+00:00',end='2026-12-28T12:04:00+00:00'), 'avoidable idle')
        bad('author reviews',lambda p,d:d['reviews'][0].update(instance='agent-A'), 'independent')
        bad('early review',lambda p,d:d['reviews'][0].update(start='2026-12-28T12:01:00+00:00'), 'after integration')
        bad('missing review',lambda p,d:d.pop('reviews'), 'independent review')
        bad('missing integration',lambda p,d:d.pop('integration'), 'integration')
        bad('fake blocking',lambda p,d:d['blocks'].append({'front':'C','start':'2026-12-28T12:01:00+00:00','end':'2026-12-28T12:01:10+00:00','reason':'dependency','detail':'invented'}), 'unsubstantiated')
        p,d=copy.deepcopy(plan),copy.deepcopy(data)
        p['fronts']=p['fronts'][:2]
        d['runs']=d['runs'][:2]
        d['runs'][0].update(end='2026-12-28T12:00:05+00:00')
        d['runs'][1].update(start='2026-12-28T12:00:06+00:00',end='2026-12-28T12:00:10+00:00')
        assert any('overlap' in e for e in validate(p,d,root))
        count+=1
        d=copy.deepcopy(data); d.pop('reviews')
        assert not validate(plan,d,root,require_review=False)
        for malformed in (None, [], {'runs':[None]}, {'runs':[]}):
            assert validate(plan, malformed, root)
        assert not check_feature(root/'.specs/features/billing',root)
        (root/'.specs/features/billing/parallel.json').unlink()
        assert check_feature(root/'.specs/features/billing',root,execution=False)
    print(f'parallel_selftest: PASS; {count} negative cases, refill, overlap, review phase, malformed and missing artifacts')
    return 0
if __name__ == '__main__':
    raise SystemExit(main())
