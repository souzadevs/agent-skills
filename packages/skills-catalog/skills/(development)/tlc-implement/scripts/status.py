#!/usr/bin/env python3
"""Read local evidence without launching workers or executing project commands."""
import argparse
from collections import Counter
import json
from pathlib import Path
import sys

from autobuild import Delivery
from autogate import read_json, require
from measure import peak


def activity(rows):
    """Count every attempt, including failed sessions. Never mix two attempts."""
    attempts, current = [], {}
    for event in rows:
        label = event['label']
        if label not in ('start', 'id', 'activity', 'process_exit'):
            continue
        fid = event['front']
        if label == 'start':
            require(fid not in current, 'overlapping attempts on the same front')
            job = dict(key=f'{fid}.{len(attempts)+1}', start=event['at'], route=event.get('route'))
            current[fid] = job
            attempts.append(job)
        else:
            require(fid in current, 'event without an active attempt')
            job = current[fid]
            if label == 'id':
                job['id'] = event['at']
                job['instance'] = event['instance']
            elif label == 'activity':
                job.setdefault('first', event['at'])
                job['last'] = event['at']
            elif label == 'process_exit':
                job['end'] = event['at']
                del current[fid]
    metrics = {}
    for label, start, end in [('processes', 'start', 'end'), ('sessions', 'id', 'end'),
                              ('activity_windows', 'first', 'last')]:
        spans = [(job['key'], job[start], job.get(end, rows[-1]['at'])) for job in attempts if start in job]
        result = peak(spans)
        metrics[label] = dict(count=result['count'], seconds=result['seconds'])
    models = Counter((job['route'] or {}).get('model', 'default') for job in attempts)
    return dict(attempts=len(attempts), observed_sessions=len({job['instance'] for job in attempts if 'instance' in job}),
                models=dict(models), peaks=metrics, without_exit=sorted(current))


def report(host):
    data = read_json(host.execution) if host.execution.is_file() else {}
    events = []
    if host.log.is_file():
        # Ignore an incomplete write only while the coordinator is still running.
        lines = host.log.read_text(encoding='utf-8').splitlines(keepends=True)
        events = [json.loads(line) for line in lines if line.endswith('\n') or data.get('reviews')]
    status = {}
    trial, recovered = 0, set()
    for event in events:
        label = event['label']
        if label == 'dispatch':
            trial = max(trial, event.get('advice', {}).get('trial_ceiling') or 0)
        if label in ('accepted', 'failed', 'start'):
            status[event['front']] = label
        if label == 'retry':
            recovered.add(event['front'])
        if label == 'resume':
            recovered.update(event['ids'])
    accepted = {f for f, state in status.items() if state == 'accepted'}
    failed = {f for f, state in status.items() if state == 'failed'}
    pending = set(host.fronts) - accepted - failed
    blocked = {f for f in pending if set(host.fronts[f]['depends_on']) - accepted}
    phase = 'planned'
    if events:
        phase = 'pending'
    if len(accepted) == len(host.fronts):
        phase = 'staged'
    if failed:
        phase = 'partial'
    if data.get('applied'):
        phase = 'applied'
    if data.get('integration'):
        phase = 'integrated'
    issues = []
    if data.get('reviews'):
        from validate_verification import _check_feature
        host.validate()
        errors, warnings = _check_feature(str(host.directory), host.directory.name)
        issues = errors + warnings
        phase = 'review_failed' if issues else 'verified'
    return dict(feature=host.directory.name, phase=phase, total=len(host.fronts),
                accepted=len(accepted), failed=sorted(failed), blocked=sorted(blocked),
                pending=sorted(pending-blocked), retried=sorted(recovered), issues=issues,
                ceiling=host.plan['capacity'], trial_ceiling=trial or None, **activity(events))


def show(result):
    phase = {'planned':'planejado', 'pending':'em andamento ou interrompido', 'staged':'aguardando integração',
             'partial':'incompleto', 'applied':'importado, faltam provas', 'integrated':'aguardando revisão',
             'review_failed':'revisão inválida', 'verified':'verificado'}[result['phase']]
    print(f"{result['feature']} — {phase}. Entregas da fila {result['accepted']}/{result['total']}.")
    print(f"Tentativas {result['attempts']}. Pico de sessões identificadas {result['peaks']['sessions']['count']}."
          f" Limite {result['ceiling']}.")
    if result['models']:
        print('Modelos solicitados por tentativa — ' +
              ', '.join(f'{v} × {k}' for k, v in sorted(result['models'].items())))
    for key, label in [('retried','Repetidas'), ('failed','Falharam'), ('blocked','Dependem de outra entrega'),
                       ('pending','Pendentes'), ('issues','Problemas na verificação')]:
        if result[key]:
            print(label + ' — ' + ', '.join(result[key]))
    if result['trial_ceiling']:
        print(f"Houve demanda para testar até {result['trial_ceiling']} vagas, se houver capacidade.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('feature')
    parser.add_argument('--json', action='store_true')
    args = parser.parse_args()
    try:
        result = report(Delivery(Path.cwd(), args.feature))
        if args.json:
            print(json.dumps(result, indent=2, ensure_ascii=False))
        else:
            show(result)
        return 0 if result['phase'] == 'verified' else 1
    except (OSError, ValueError, KeyError, TypeError, RuntimeError) as exc:
        print(f'TLC: {exc}', file=sys.stderr)
        return 2


if __name__ == '__main__':
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8', errors='replace')
    raise SystemExit(main())
