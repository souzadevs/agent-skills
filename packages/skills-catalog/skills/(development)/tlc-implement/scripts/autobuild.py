#!/usr/bin/env python3
"""Single-coordinator continuous queue. No command is taken from work.json."""
import argparse
import concurrent.futures as cf
from contextlib import nullcontext
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import threading
import tempfile

import tlc_drafts

from autogate import digest, require, read_json, frozen, mapped
from compose import store
from dispatch import decide
from capacity_advice import advice
from tlc_slots import available
from tlc_session import TransientTurn
from tlc_session import (check_catalog, cli_environment, inspect_files, now, observe, preflight, prompt, safe,
                         snapshot, write_new)


class Delivery:
    def __init__(self, root, feature):
        self.root = root.resolve()
        require(re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]*', feature), 'invalid feature ID')
        self.directory = self.root / '.specs' / 'features' / feature
        require(self.directory.resolve() == self.directory, 'linked feature directories unsupported')
        self.plan = read_json(self.directory / 'parallel.json')
        self.profile = read_json(self.root / '.tlc.json')
        require(self.plan.get('version') == 'tlc-auto-1', 'compose the inventory first')
        self.fronts = {f['id']: f for f in self.plan['fronts']}
        require((self.root/'.git').is_dir() and (self.root/'.git').resolve() == self.root/'.git',
                'run in the root of an ordinary Git checkout')
        self.private = self.root/'.git'/'tlc-auto'/feature
        self.receipts = self.directory/'receipts'
        self.execution = self.directory/'execution.json'
        self.log = self.directory/'timeline.jsonl'
        self.statefile = self.directory/'dispatch-state.json'
        for p in [self.private, self.receipts, self.execution, self.log, self.statefile]:
            require(p.resolve() == p, f'linked path {p.name}')
        self.lock = threading.Lock()
        self.budget_lock = threading.Lock()
        self.retried = 0
        self.no_retry = set()
        self.recoveries = {}
        self.drafts = {}
        self.clarification = None
        self.author_slots = None

    def emit(self, label, **details):
        with self.lock:
            stamp = now()
            event = dict(at=stamp, label=label, **details)
            with self.log.open('a', encoding='utf-8') as f:
                print(json.dumps(event, ensure_ascii=False), file=f)
            if label in ('start', 'accepted', 'failed', 'dispatch', 'retry'):
                print(stamp, label, details.get('front', details.get('ids')), flush=True)
            return stamp

    def validate(self, pending_inputs=()):
        import validate_checks
        import validate_plan
        issues = validate_plan.check_file(str(self.directory/'plan.md'))[0]
        issues += validate_checks.check_file(str(self.directory/'checks.md'))[0]
        issues += mapped(self.directory, self.plan)
        require(not issues, ' / '.join(issues))
        self.freeze = frozen(self.directory)
        self.plan_text = (self.directory/'plan.md').read_text(encoding='utf-8')
        self.checks = (self.directory/'checks.md').read_text(encoding='utf-8')
        require(not re.search(r'\|\s*blocks\s*\|', self.plan_text + '\n' + self.checks, re.I),
                'a blocking product question is still open')
        self.base = {}
        paths = set(self.plan['inputs']) | {n for f in self.fronts.values() for n in f['writes']}
        for n in sorted(paths):
            path = safe(self.root, n)
            # Only queue registration may reference an output that has yet to land.
            # Dispatch and the author runner always repeat this with no exemptions.
            require(path.is_file() or n not in self.plan['inputs']
                    or (not path.exists() and n.casefold() in pending_inputs), f'unknown input {n}')
            self.base[n] = digest(path.read_bytes()) if path.is_file() else None

    def single(self, fid, number):
        attempts = 0
        while True:
            attempts += 1
            suffix = '' if attempts == 1 else f'-retry{attempts-1}'
            try:
                with tempfile.TemporaryDirectory(prefix='.tlc-artifact-', dir=self.root) as directory:
                    row = self.isolated(fid, f'{number}{suffix}', Path(directory).resolve())
                if attempts > 1:
                    row['attempt_start'] = row['start']
                    row['start'] = self.reservations[fid]
                    row['attempts'] = attempts
                return row
            except TransientTurn as error:
                # Each front owns one initial session, including those waiting on dependencies.
                with self.budget_lock:
                    if fid in self.no_retry or len(self.fronts) + self.retried >= self.profile['max_sessions']:
                        raise
                    self.retried += 1
                    self.emit('retry', front=fid, reason=str(error))

    def isolated(self, fid, number, src):
        f = self.fronts[fid]
        meta = self.private / f'{fid}-{number}'
        meta.mkdir(mode=0o700)
        files = set(self.plan['inputs']) | set(f['writes'])
        for name in sorted(files):
            if self.base[name] is not None:
                blob = safe(self.root, name).read_bytes()
                require(digest(blob) == self.base[name], f'input moved {name}')
                write_new(src, name, blob)
        # Direct and transitive predecessors are immutable in the new sandbox.
        todo, seen = list(f['depends_on']), set()
        while todo:
            dep = todo.pop()
            if dep in seen:
                continue
            seen.add(dep)
            todo.extend(self.fronts[dep]['depends_on'])
            for name, expected in self.accepted[dep]['files'].items():
                blob = safe(self.private/'staged', name).read_bytes()
                require(digest(blob) == expected, f'changed dependency {name}')
                path = safe(src, name)
                if path.exists():
                    path.write_bytes(blob)
                else:
                    write_new(src, name, blob)
        start = snapshot(src)
        task = prompt(f, self.plan_text, self.checks) + tlc_drafts.restore(self, fid, src)
        if self.clarification and fid == self.clarification[0]:
            task += ('\nCoordinator clarification for this front only. Original scope, files, '
                     'checks and permissions remain binding. If incompatible, report BLOCKED.\n'
                     + self.clarification_bytes.decode('utf-8'))
        if self.gate:
            task += '\nFor unchanged outputs already satisfying the contract, explain PRESERVED and list the paths in the delivery.'
        try:
            run = observe(self.exe, src, meta, task, self.profile['timeout'], self.emit, fid,
                          **({'route': f['route']} if 'route' in f else {}))
            preserve = bool(self.gate and 'PRESERVED' in run['delivery'])
            hashes = inspect_files(src, start, f, preserve)
            kept = [name for name in hashes if start.get(name) == hashes[name]]
            require(all(name in run['delivery'] for name in kept), 'list preserved files in the receipt')
            if kept:
                run['preserved'] = kept
            if self.gate:
                # A coordinator-supplied, trusted verifier only. No plan text is executed.
                require(digest(self.gate.read_bytes()) == self.gate_hash, 'acceptance hook changed')
                with (meta/'gate.log').open('x', encoding='utf-8') as log:
                    p = subprocess.run([sys.executable, '-IB', str(self.gate), fid, str(src)],
                                       cwd=src, env=cli_environment(), stdout=log, stderr=subprocess.STDOUT,
                                       timeout=self.profile['timeout'])
                require(not p.returncode and (meta/'gate.log').stat().st_size, f'{fid}: acceptance gate failed')
                require(inspect_files(src, start, f, preserve) == hashes, 'verification modified the delivery')
        except BaseException:
            # Save only owned bytes, before the temporary workspace is removed.
            tlc_drafts.save(self, fid, meta, src, start)
            raise
        for name in hashes:
            write_new(self.private/'staged', name, safe(src, name).read_bytes())
        return dict(**run, front=fid, files=hashes, graph=self.freeze['graph'], accepted=True,
                    evidence=(self.receipts/(fid+'.json')).relative_to(self.root).as_posix(),
                    acceptance='reviewed hook' if self.gate else 'structure only, pending integrated proofs')

    def initial_state(self):
        profile = self.profile
        slots = self.plan['capacity']
        return dict(owner='tlc-auto', shared_budget=slots, pools={
            'subagent':dict(capacity=0, occupied=0, evidence='No native workers in this allocation'),
            'codex-exec':dict(capacity=slots, occupied=0, evidence=profile['reason'])}, fronts={})

    def dispatch(self, state, active, serial):
        result = decide(self.plan, state)
        shared, name = self.author_slots, self.directory.name
        demand = len(result['dispatch'])
        with shared.changed if shared else nullcontext():
            details = {}
            if shared:
                free = shared.supply(name, demand)
                effective = min(self.plan['capacity'], len(active) + free)
                state = available(state, shared.limit, shared.limit - free - len(active))
                result = decide(self.plan, state)
                result['capacity']['effective'] = effective
                details['shared'] = shared.evidence(name)
            with self.budget_lock:
                remaining = self.profile['max_sessions'] - serial - self.retried
                tip = advice(self.plan, state, result, remaining)
                reserved = self.emit('dispatch', ids=result['dispatch'], ready=result['ready'],
                                     blocked=result['blocked'], active=sorted(active.values()),
                                     capacity=result['capacity'], advice=tip, **details)
            if shared:
                shared.book(name, result['dispatch'], reserved, demand)
        return result, reserved, tip

    def finish(self, label, fid, **fields):
        shared, name = self.author_slots, self.directory.name
        if not shared:
            return self.emit(label, front=fid, **fields)
        with shared.changed:
            at = self.emit(label, front=fid, shared=shared.evidence(name), **fields)
            shared.release(name, fid, at)

    def inspect(self):
        self.validate()
        state = self.initial_state()
        selection = decide(self.plan, state)
        recommendation = advice(self.plan, state, selection, self.profile['max_sessions'])
        print('TLC PREVIEW ONLY. No worker started. Stop here and report the proposed work.')
        print(json.dumps(dict(ready=selection['ready'], blocked=selection['blocked'], advice=recommendation,
                              proposed={fid:self.fronts[fid]['writes'] for fid in selection['dispatch']})))

    def launch(self, gate=None, resume=False):
        require(not self.clarification or resume, 'clarification requires a blocked run')
        self.validate()
        profile = self.profile
        slots = self.plan['capacity']
        require(type(profile['max_sessions']) is int and len(self.fronts) <= profile['max_sessions'],
                'requested session count exceeds project policy')
        require(type(profile['timeout']) is int and profile['timeout'] > 0, 'invalid timeout')
        self.gate = gate.resolve() if gate else None
        if gate:
            require(self.gate.is_file(), 'cannot locate acceptance hook')
        require(self.gate or not any(f['depends_on'] for f in self.fronts.values()),
                'dependent work needs a trusted contract check via --accept FILE')
        self.gate_hash = digest(self.gate.read_bytes()) if gate else None
        if resume:
            import tlc_recovery
            prepared = tlc_recovery.prepare(self, self.gate_hash)
        else:
            require(not any(p.exists() for p in (self.private, self.execution, self.log, self.receipts, self.statefile)),
                    'this feature already has a run. Inspect its journal. Do not overwrite earlier evidence')
        self.exe = preflight()
        check_catalog(self.exe, self.fronts.values())
        if resume:
            state, serial = tlc_recovery.resume(self, prepared)
        else:
            self.private.mkdir(mode=0o700, parents=True, exist_ok=False)
            # Concurrent writers can race Windows path resolution while creating a shared parent.
            staged = self.private/'staged'
            staged.mkdir(mode=0o700)
            for front in self.fronts.values():
                for name in front['writes']:
                    safe(staged, name).parent.mkdir(parents=True, exist_ok=True)
            self.receipts.mkdir()
            store(self.private/'base.json', self.base)
            self.accepted = {}
            state = self.initial_state()
            store(self.private/'freeze.json', self.freeze)
            serial = 0
        failures = {}
        self.reservations = {}
        active = {}
        shared, name = self.author_slots, self.directory.name
        membership = shared.member(name) if shared else nullcontext()
        with membership, cf.ThreadPoolExecutor(max_workers=slots) as pool:
            while True:
                result, reserved, tip = self.dispatch(state, active, serial)
                if tip['trial_ceiling'] and not serial:
                    print(f"TLC: {slots} vagas. Há trabalho pronto para testar até {tip['trial_ceiling']} "
                          "em outra execução, se houver capacidade. Mantendo o limite atual.", flush=True)
                for fid in result['dispatch']:
                    self.reservations[fid] = reserved
                    state['fronts'][fid] = dict(status='running', instance='reserved-'+fid, pool='codex-exec')
                store(self.statefile, state)
                for fid in result['dispatch']:
                    serial += 1
                    sequence = f'{serial + self.retried}-resumed' if resume else serial
                    future = pool.submit(self.single, fid, sequence)
                    active[future] = fid
                    if shared:
                        future.add_done_callback(shared.wake)
                if not active and not result['ready']:
                    break
                done = shared.wait(name, active) if shared else cf.wait(active, return_when=cf.FIRST_COMPLETED)[0]
                for future in done:
                    fid = active.pop(future)
                    try:
                        row = future.result()
                        require(all(r['instance'] != row['instance'] for r in self.accepted.values()),
                                'duplicate session ID')
                        row['end'] = now()
                        if shared:
                            row['author_slots'] = shared.limit
                        store(self.receipts/(fid+'.json'), row)
                        self.accepted[fid] = row
                        state['fronts'][fid].update(status='completed', instance=row['instance'])
                        self.finish('accepted', fid, files=row['files'], instance=row['instance'])
                    except Exception as e:
                        failures[fid] = f'{type(e).__name__} {e}'[:300]
                        state['fronts'][fid] = dict(status='failed', pool='codex-exec')
                        self.finish('failed', fid, error=failures[fid])
        store(self.statefile, state)
        data = dict(engine='tlc-auto-1', runs=list(self.accepted.values()), frozen=self.freeze,
                    blocks=[], gate=self.gate_hash, recoveries=self.recoveries, failed=failures,
                    blocked=result['blocked'])
        if shared or (resume and 'shared_timeline' in read_json(self.execution)):
            data['shared_timeline'] = digest(self.log.read_text(encoding='utf-8').encode('utf-8'))
        store(self.execution, data)
        require(len(self.accepted) == len(self.fronts), f'partial delivery {failures}, blocked {result["blocked"]}')
        print(f'{len(self.accepted)} deliveries staged in {self.private}/staged. Inspect before --apply. Proofs still pending.')

    def apply(self):
        self.validate()
        data = read_json(self.execution)
        require('integration' not in data and 'applied' not in data, 'already imported')
        require(not data['failed'] and not data['blocked'] and
                {r['front'] for r in data['runs']} == set(self.fronts), 'incomplete queue')
        require(self.freeze == data['frozen'] == read_json(self.private/'freeze.json'), 'frozen checks changed')
        original_base = read_json(self.private/'base.json')
        from measure import measure
        measured = measure(self.directory)
        require(measured['recoveries'] == data.get('recoveries', {})
                and measured['attempts'] <= self.profile['max_sessions'], 'invalid retry evidence or budget')
        blobs = {}
        for run in data['runs']:
            fid = run['front']
            require(read_json(self.receipts/(fid+'.json')) == run and run['accepted'] is True, 'invalid receipt')
            require(set(run['files']) == set(self.fronts[fid]['writes']), 'scope changed')
            for name, h in run['files'].items():
                blob = safe(self.private/'staged', name).read_bytes()
                require(digest(blob) == h, f'{name}: staged content changed')
                blobs[name] = blob
        from tlc_import import import_files
        import_files(self.root, self.private, original_base, blobs)
        data['applied'] = now()
        store(self.execution, data)
        print('Files imported. Integration, proofs and independent review still required.')

    def integrate(self, evidence, owner):
        self.validate()
        data = read_json(self.execution)
        require(data.get('applied') and not data.get('reviews'), 'import first. Preserve prior reviews on changes')
        log = evidence.resolve()
        require(self.root in log.parents and log.is_file() and log.stat().st_size > 0 and owner.strip(),
                'supply actual owner and nonempty in-project integration evidence')
        data['integrated_files'] = {n: digest(safe(self.root, n).read_bytes())
                                    for f in self.fronts.values() for n in f['writes']}
        data['integration'] = dict(at=now(), instance=owner, evidence=log.relative_to(self.root).as_posix())
        from autogate import verify_receipts
        from parallel_run import validate
        issues = validate(self.plan, data, self.root, False) + verify_receipts(self.directory, self.root, self.plan, data)
        require(not issues, ' / '.join(issues))
        store(self.execution, data)
        print('Integration recorded. Run check_proofs and obtain a fresh independent review.')


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('feature')
    action = p.add_mutually_exclusive_group()
    action.add_argument('--apply', action='store_true')
    action.add_argument('--integrated', type=Path, metavar='LOG')
    action.add_argument('--accept', type=Path, metavar='TRUSTED_PYTHON_CHECK')
    action.add_argument('--inspect', action='store_true')
    p.add_argument('--resume', action='store_true')
    p.add_argument('--owner', default='')
    a = p.parse_args()
    if a.resume and (a.apply or a.integrated or a.inspect):
        p.error('--resume is a launch option')
    try:
        host = Delivery(Path.cwd(), a.feature)
        if a.inspect or (host.root/'.git'/'tlc-preview').exists():
            host.inspect()
        else:
            from tlc_import import _lock
            with _lock(host.root/'.git'/'tlc-coordinator.lock'):
                if a.apply:
                    host.apply()
                elif a.integrated:
                    host.integrate(a.integrated, a.owner)
                else:
                    host.launch(a.accept, resume=a.resume)
    except (ValueError, TypeError, KeyError, OSError, RuntimeError, subprocess.SubprocessError) as e:
        sys.exit(f'TLC build stopped: {e}')


if __name__ == '__main__':
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8', errors='replace')
    main()
