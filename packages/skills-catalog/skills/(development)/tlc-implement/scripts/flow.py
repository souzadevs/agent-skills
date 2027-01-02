#!/usr/bin/env python3
"""Coordinate isolated TLC plans on a local develop-mix pivot. Never push or deploy."""
import argparse
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from contextlib import ExitStack
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time
import zipfile

from autobuild import Delivery
from autogate import digest, read_json, require
from compose import store
from flow_metrics import note, summary
import flow_pipeline
import flow_program
from hml_receipt import confirm, latest
from parallel_plan import _overlap
from status import report
from tlc_import import _lock
from tlc_session import now, safe
from tlc_slots import AuthorSlots
from validate_verification import strip_fences

LANDED = ('landed', 'healthy', 'superseded')
DEFAULT_MAX_PENDING = 3
ERRORS = (ValueError, TypeError, KeyError, AttributeError, RuntimeError, OSError,
          subprocess.SubprocessError, zipfile.BadZipFile)


def dependencies(jobs):
    before = {}
    def visit(key, stack):
        require(key in jobs and key not in stack, 'missing or cyclic dependency: '+key)
        if key not in before:
            parents = jobs[key]['needs']
            before[key] = parents.union(*(visit(p, stack | {key}) for p in parents))
        return before[key]
    for key in jobs:
        visit(key, set())
    return before


def width(fronts):
    """Maximum independent set in the dependency order via a minimum chain cover."""
    before = dependencies({k:dict(needs=set(f['depends_on'])) for k,f in fronts.items()})
    matched = {}
    def link(key, seen):
        for prior in before[key] - seen:
            seen.add(prior)
            if prior not in matched or link(matched[prior], seen):
                matched[prior] = key
                return True
        return False
    return len(fronts) - sum(link(key, set()) for key in fronts)


def deferred_tip(ledger, tip, requested):
    """Exclude one explicitly deferred, unconfirmed development tip from admission, never from verification."""
    pending = [row for row in ledger.values() if row['phase'] == 'landed']
    require(len(pending) == 1 and not pending[0].get('failed') and not pending[0].get('receipt')
            and re.fullmatch('[0-9a-f]{40}', requested) and requested == tip == pending[0].get('sha'),
            'deferral requires the single unconfirmed development tip at its full SHA')
    return requested


def select(jobs, ledger, free, limit, repair=None, *, shared=False, deferred=None, code_first=False):
    """Whole-plan ownership, with partial admission only behind the shared front allocator."""
    before = dependencies(jobs)
    if repair:
        pending = [k for k,r in ledger.items() if r['phase'] == 'landed']
        require(len(pending) == 1 and repair not in ledger and pending[0] in jobs[repair]['needs'],
                'repair must directly depend on the pending release')
    parked = {k for k, r in ledger.items() if code_first and flow_program.parked(r)}
    room = limit - sum(r['phase'] not in ('healthy', 'superseded') and k not in parked
                       for k, r in ledger.items())
    if deferred is not None:
        require(not repair, 'do not defer a failed release')
        deferred_tip(ledger, deferred, deferred)
        room += 1
    chosen, blocked = [], {}
    for key, job in jobs.items():
        if key in ledger:
            continue
        reasons = []
        for other, owner in jobs.items():
            if key == other or key in before[other]:
                continue
            if other in before[key]:
                if ledger.get(other, {}).get('phase') not in LANDED and other not in parked:
                    reasons.append('await landing of '+other)
            elif any(_overlap(a, b) for a in job['writes'] | job['inputs'] for b in owner['writes']):
                reasons.append('declare order for shared paths with '+other)
            elif other in ledger and any(_overlap(a,b) for a in job['writes'] for b in owner['inputs']):
                reasons.append('declare order after existing reader '+other)
        if job.get('error'):
            reasons.append(job['error'])
        if room <= 0 and key != repair:
            reasons.append('preview backlog full')
        if (1 if shared else job['cost']) > free:
            reasons.append('insufficient host slots')
        if reasons:
            blocked[key] = reasons
        else:
            chosen.append(key)
            free -= min(job['cost'], free)
            room -= int(key != repair)
    return chosen, blocked


def git(root, *args):
    exe = shutil.which('git')
    require(exe, 'git required')
    proc = subprocess.run([exe, '--no-replace-objects', *args], cwd=root, capture_output=True,
                          timeout=60, encoding='utf-8', errors='replace')
    require(proc.returncode == 0, 'Git rejected '+args[0]+'. Check base, history and working tree.')
    return proc.stdout.rstrip('\n')


def head(root):
    return git(root, 'rev-parse', '--verify', 'HEAD')


def pivot(root):
    require(git(root, 'symbolic-ref', 'HEAD') == 'refs/heads/develop-mix',
            'coordinator must be on develop-mix')
    return head(root)


def check_base(root, sha, inputs):
    require(head(root) == sha, 'refresh checkout against the current pivot')
    require(not git(root, 'status', '--porcelain', '--', '.', ':(exclude).specs/**'),
            'unexpected uncommitted source or input')
    for path, expected in inputs.items():
        require(digest(safe(root, path).read_bytes()) == expected, 'reviewed output drift: '+path)


def tooling_manifest(root, old, source, sha, key, release):
    """Match a separately reviewed coordinator upgrade byte-for-byte. No author paths change."""
    require(re.fullmatch(r'[a-f0-9]{40}\.\.[a-f0-9]{40}', release),
            'expected full tooling base and release SHAs')
    base, version = release.split('..')
    runner = Path(__file__).resolve()
    installed = runner.parents[4]
    require(runner == installed/'.agents/skills/tlc-implement/scripts/flow.py'
            and installed not in (root, source) and head(installed) == version
            and not git(installed, 'status', '--porcelain'),
            'use a separate clean checkout of the reviewed TLC runner')
    report_file = source/'.specs/features'/key/'verification.md'
    lines = strip_fences(report_file.read_text(encoding='utf-8'))
    require([line.strip() for line in lines if line.strip().startswith('**TLC**:')] == ['**TLC**: '+release],
            'independent review must identify the exact tooling range')
    git(installed, 'merge-base', '--is-ancestor', base, version)
    git(root, 'merge-base', '--is-ancestor', base, old)
    paths = set(git(installed, 'diff', '--no-renames', '--name-only', '-z', base, version).split('\0')) - {''}
    require('.agents/skills/tlc-implement/scripts/flow.py' in paths and all(
        name == 'AGENTS.md' or name.startswith('.agents/skills/tlc-implement/') for name in paths),
        'tooling release must contain only coordinator policy and TLC implementation files')
    for local, reviewed in ((old, base), (sha, version)):
        for part in ('AGENTS.md', '.agents/skills/tlc-implement'):
            require(git(root, 'ls-tree', local, '--', part) == git(installed, 'ls-tree', reviewed, '--', part),
                    'tooling tree or policy differs from the reviewed upgrade')
    return paths


def _test_input(path, root):
    """Recognize existing test conventions, excluding the API suite's support modules."""
    relative = path.relative_to(root)
    if 'tests' in relative.parts[:-1] and re.fullmatch(r'.+\.test\.[a-zA-Z0-9]+', path.name):
        return True
    if relative.parts[:2] != ('api', 'tests') or len(relative.parts) != 3 \
            or not re.fullmatch(r'[a-z0-9]+(?:-[a-z0-9]+)*\.mjs', path.name):
        return False
    try:
        text = path.read_text(encoding='utf-8')
    except UnicodeError:
        return False
    # Restrict this extra convention to unambiguous top-level headers. Do not
    # recognize examples inside comments, multiline strings or template literals.
    call = re.search(r'^test[ \t]*\(', text, re.M)
    if not call or '\0' in text:
        return False
    header = text[:call.start()]
    if any(marker in header for marker in ('/*', chr(96), chr(92) + '\n')):
        return False
    return bool(re.search(
        r"^import[ \t]+test(?:[ \t]*,[ \t]*\{[^}\n]*\})?[ \t]+from[ \t]+(['\"])node:test\1[ \t]*;?[ \t]*$",
        header, re.M))


def test_intent(directory, tip, sha, key, jobs, data, hosts, root):
    """Compose a one-file test correction independently proved on this exact pivot."""
    from validate_checks import check_file
    from validate_verification import _check_feature
    require(directory.is_absolute() and directory.resolve() == directory
            and directory.parent.name == 'features' and directory.parent.parent.name == '.specs'
            and not (directory/'plan.md').exists() and directory.name not in jobs
            and re.fullmatch(r'[\w-]+', directory.name, re.ASCII), 'expected a separate test Intent directory')
    ticket = directory.parent.parent.parent
    require((ticket/'.git').is_dir() and (ticket/'.git').resolve() == ticket/'.git'
            and not (ticket/'.git/tlc-preview').exists()
            and all(ticket != p and ticket not in p.parents and p not in ticket.parents
                    for p in [root, *(h.root for h in hosts.values())]), 'use an isolated ordinary test checkout')
    revision = head(ticket)
    require(git(ticket, 'rev-list', '--parents', '-n', '1', revision).split() == [revision, tip],
            'test Intent must be a single commit on the current pivot')
    lines = strip_fences((hosts[key].directory/'verification.md').read_text(encoding='utf-8'))
    require([s.strip() for s in lines if s.strip().startswith('**Test-Intent**:')]
            == [f'**Test-Intent**: {directory.name} {revision}'], 'review must identify the exact test Intent')
    for filename in ('parallel.json','execution.json','checks.md','proofs.md','verification.md'):
        path = directory/filename
        require(path.resolve() == path and path.is_file(), 'expected regular test Intent evidence')
    fronts = read_json(directory/'parallel.json')['fronts']
    require(len(fronts) == 1 and len(fronts[0]['writes']) == 1, 'expected one test Intent output')
    name = fronts[0]['writes'][0]
    path = safe(ticket, name)
    require(_test_input(path, ticket) and _test_input(safe(root, name), root)
            and name in hosts[key].plan['inputs'] and name.casefold() not in jobs[key]['writes'],
            'expected a declared test input only')
    for other, job in jobs.items():
        if other != key and data.get(other, {}).get('phase') not in LANDED:
            require(not any(_overlap(name.casefold(), p) for p in job['inputs'] | job['writes']),
                    'test Intent overlaps another plan: '+other)
    blob = git(ticket, 'ls-tree', revision, '--', name)
    require(git(ticket, 'diff', '--no-renames', '--name-only', '-z', tip, revision) == name+'\0'
            and blob.startswith('100644 blob ') and git(ticket, 'ls-tree', tip, '--', name).startswith('100644 blob ')
            and blob == git(hosts[key].root, 'ls-tree', sha, '--', name),
            'expected the identical reviewed test blob as the only change to an existing test')
    reviews = read_json(directory/'execution.json')['reviews']
    report_file = directory/'verification.md'
    checksum = digest(report_file.read_bytes())
    require(reviews and all(r['sha256'] == checksum and r['evidence'] == report_file.relative_to(ticket).as_posix()
                            for r in reviews), 'missing or modified test review')
    check_reviews(ticket, reviews, revision)
    for errors, warnings in (check_file(str(directory/'checks.md')), _check_feature(str(directory), directory.name)):
        require(not errors and not warnings, ' / '.join(errors + warnings))
    original = path.read_bytes()
    candidate = safe(hosts[key].root, name).read_bytes()
    # Git already proved identical blobs. Separate clones may use different checkout EOLs.
    require(original.replace(b'\r\n', b'\n') == candidate.replace(b'\r\n', b'\n'),
            'test contents differ between the two checkouts')
    check_base(ticket, revision, {name:digest(original)})
    return dict(feature=directory.name, sha=revision, path=name, digest=digest(candidate), review=checksum)


def advance(root, source, sha, outputs, key, tooling=None):
    """Fast-forward a reviewed local candidate. Diverged candidates need recomposition and review."""
    old = pivot(root)
    require(sha != old and head(source) == sha and outputs, 'expected a distinct reviewed candidate')
    require(not git(root, 'status', '--porcelain'), 'preserve local pivot changes')
    git(root, 'fetch', '--no-tags', '--no-write-fetch-head', '--no-recurse-submodules', str(source), sha)
    git(root, 'merge-base', '--is-ancestor', old, sha)
    extra = tooling_manifest(root, old, source, sha, key, tooling) if tooling else set()
    changed = git(root, 'diff', '--no-renames', '--name-only', '-z', old, sha).split('\0')
    require(all(not name or name in outputs or name in extra
                or name.startswith('.specs/features/'+key+'/') for name in changed),
            'unexpected paths outside reviewed increment')
    require(not git(source, 'status', '--porcelain', '--', *outputs), 'uncommitted reviewed output')
    git(source, 'ls-files', '--error-unmatch', '--', *outputs)
    check_base(source, sha, outputs)
    require(pivot(root) == old, 'pivot moved during composition')
    git(root, 'merge', '--ff-only', '--no-edit', sha)
    check_base(root, sha, outputs)


def complete(tip, spec, data):
    """Historical success must not certify an unobserved change to the local pivot."""
    if not data or set(data) != set(spec['plans']):
        return False
    rows = sorted(data.values(), key=lambda r:r.get('order', 0))
    for i, row in enumerate(rows):
        if row['phase'] == 'superseded' and i+1 < len(rows) and row['replaced_by'] == rows[i+1].get('sha'):
            continue  # Traced through its reviewed cumulative correction, never a separate pass.
        if row['phase'] != 'healthy' or row['receipt']['sha'] != row['sha']:
            return False
    return rows[-1]['sha'] == tip


def inventory(root, previous=None):
    path = root/'.git/tlc-flow.json'
    require(path.resolve() == path and path.stat().st_nlink == 1, 'linked flow inventory')
    spec = read_json(path)
    require(isinstance(spec, dict), 'invalid TLC flow configuration')
    spec.setdefault('max_pending', DEFAULT_MAX_PENDING)
    require(set(spec) == {'repository', 'slots', 'max_pending', 'plans', 'open'}
            and type(spec['open']) is bool and isinstance(spec['plans'], dict)
            and re.fullmatch(r'[\w-]+/[\w.-]+', spec['repository'], re.ASCII)
            and all(type(spec[k]) is int and spec[k] > 0 for k in ('slots', 'max_pending'))
            and spec['slots'] <= read_json(root/'.tlc.json')['slots'], 'invalid TLC flow configuration')
    if previous:
        require(all(spec[k] == previous[k] for k in ('slots','max_pending','repository'))
                and all(spec['plans'].get(k) == v for k,v in previous['plans'].items()),
                'append only while the coordinator runs')
    return spec


def contracts(root, spec, data):
    jobs, hosts, roots = {}, {}, [root]
    for key, entry in spec['plans'].items():
        require(set(entry) == {'checkout','needs'} and isinstance(entry['needs'], list)
                and all(isinstance(k, str) for k in entry['needs']), 'invalid plan entry')
        path = Path(entry['checkout'])
        require(path.is_absolute() and path.resolve() == path
                and all(path != p and path not in p.parents and p not in path.parents for p in roots),
                'use distinct isolated ordinary checkouts')
        roots.append(path)
        host = hosts[key] = Delivery(path, key)
        require(not (path/'.git/tlc-preview').exists(), 'preview-only checkout')
        graph = digest((host.directory/'parallel.json').read_bytes())
        require(key not in data or graph == data[key]['graph'], 'admitted graph changed: '+key)
        require(host.profile == read_json(root/'.tlc.json'), 'inconsistent project policy: '+key)
        jobs[key] = dict(needs=set(entry['needs']),
                         graph=graph,
                         writes={f.casefold() for front in host.fronts.values() for f in front['writes']},
                         inputs={f.casefold() for f in host.plan['inputs']},
                         cost=min(host.plan['capacity'], width(host.fronts)))
        if 'test_intent' in data.get(key, {}):
            jobs[key]['writes'].add(data[key]['test_intent']['path'].casefold())
    return jobs, hosts


def ledger(root, spec):
    path = root/'.git/tlc-flow-state.json'
    require(path.resolve() == path and (not path.exists() or path.stat().st_nlink == 1), 'unsafe ledger')
    data = read_json(path) if path.exists() else {}
    require(all(spec['plans'].get(k) == r['contract'] and r['repository'] == spec['repository']
                for k, r in data.items()), 'preserve admitted plan identities')
    return path, data


def predecessors(jobs, key, needs):
    """Order conflicting work by registration. Two readers can share a file."""
    explicit = set(needs)
    require(key not in explicit and explicit <= jobs.keys(), 'unknown or self dependency')
    before = dependencies(jobs)
    current = jobs[key]
    required = explicit.copy()
    for name, prior in jobs.items():
        if name == key:
            continue
        if (any(_overlap(a, b) for a in current['writes'] for b in prior['writes'] | prior['inputs'])
                or any(_overlap(a, b) for a in current['inputs'] for b in prior['writes'])):
            required.add(name)
    # Keep explicit edges (including direct repairs) even when transitively implied.
    covered = set().union(*(before[name] for name in required))
    return sorted(explicit | (required - covered))


def check_session(host, resume=False):
    if not resume:
        require(not any(p.exists() for p in (host.execution, host.private, host.log,
                                             host.statefile, host.receipts)),
                'existing run, reconcile instead of resubmitting')
    require(len(host.fronts) <= host.profile['max_sessions'], 'session budget exceeded')


def enqueue(root, key, checkout, needs=(), dry_run=False, repair_of=None):
    """Append a prepared contract to the existing coordinator. Never start authors here."""
    with _lock(root/'.git/tlc-coordinator.lock'):
        tip = pivot(root)
        spec = inventory(root)
        _, data = ledger(root, spec)
        require(all(flow_program.parked(row) for _, row in flow_program.pending(data)),
                'keep the inventory frozen during final validation')
        require(key not in spec['plans'], 'plan already registered: '+key)
        entry = dict(checkout=str(checkout), needs=[])
        spec['plans'][key] = entry
        jobs, hosts = contracts(root, spec, data)
        job = jobs[key]
        require('error' not in job, job.get('error'))
        explicit = set(needs)
        if repair_of is not None:
            target = data.get(repair_of, {})
            require(target.get('phase') == 'landed' and target['sha'] == tip,
                    'repair must target the release pending on the pivot')
            explicit.add(repair_of)
        entry['needs'] = predecessors(jobs, key, explicit)
        job['needs'] = set(entry['needs'])
        ancestors = dependencies(jobs)[key]
        waiting = {name for name in ancestors if data.get(name, {}).get('phase') not in LANDED}
        require(repair_of is None or not waiting,
                'repair blocked: reconcile pending work first: '+', '.join(sorted(waiting)))
        pending_inputs = {path for name in waiting for path in jobs[name]['writes']}
        host = hosts[key]
        check_session(host)
        check_base(host.root, tip, {})
        host.validate(pending_inputs=pending_inputs)
        require(pivot(root) == tip, 'pivot changed during registration')
        if not dry_run:
            store(root/'.git/tlc-flow.json', spec)
        return dict(plan=key, pivot=tip, needs=entry['needs'], cost=job['cost'],
                    max_pending=spec['max_pending'], dry_run=dry_run)


def check_reviews(root, reviews, sha):
    """A recomposed candidate needs its own review, even when the files look identical."""
    for review in reviews:
        # Older record_review.py wrote only a short Git ID at the end of delivery.
        revision = review.get('revision', review.get('delivery', '').rsplit(' ', 1)[-1])
        require(re.fullmatch(r'[0-9a-f]{4,64}', revision) and sha.startswith(revision)
                and git(root, 'rev-parse', '--verify', revision+'^{commit}') == sha,
                'renew independent review on the current candidate')


def inputs_for(key, jobs, data):
    """Bind every shared input to the latest declared predecessor that wrote it."""
    wanted = jobs[key]['inputs'] | jobs[key]['writes']
    result = {}
    before = dependencies(jobs)[key]
    def source(row):
        return row if row['phase'] in LANDED else row.get('program', row)
    for name, row in sorted(data.items(), key=lambda x: source(x[1]).get('order', 0)):
        if name in before:
            result.update({p: h for p, h in source(row)['outputs'].items() if p.casefold() in wanted})
    return result


def finish(root, args):
    with _lock(root/'.git/tlc-coordinator.lock'), ExitStack() as timers:
        tip = pivot(root)
        spec = inventory(root)
        path, data = ledger(root, spec)
        if args.confirm:
            pending = [(k, r) for k, r in data.items() if r['phase'] == 'landed' and r['sha'] == tip]
            require(len(pending) == 1, 'expected pending release on current pivot')
            key, row = pending[0]
            receipt = confirm(spec['repository'], tip, args.confirm)
            require(pivot(root) == tip, 'pivot moved while reading receipt')
            row.update(phase='healthy', receipt=receipt, confirmed_at=now())
        else:
            key = args.land
            row = data[key]
            jobs, hosts = contracts(root, spec, data)
            host = hosts[key]
            require(row['phase'] not in LANDED, 'already landed')
            pending = [r for r in data.values() if r['phase'] == 'landed']
            defer = getattr(args, 'defer_preview', None)
            if defer is not None or args.replace_failed:
                require(len(pending) == 1 and pending[0]['sha'] == tip,
                        'no pending release at current pivot')
            if defer is not None:
                require(defer == tip and not args.replace_failed and row['phase'] == 'staged',
                        'development continuation requires the exact pending SHA and a staged plan')
            elif pending:
                require(args.replace_failed == tip and any(
                    data[p] == pending[0] for p in jobs[key]['needs']),
                    'confirm prior preview or explicitly supersede a failed release')
            with _lock(host.root/'.git/tlc-coordinator.lock'):
                sha = head(host.root)
                if row.get('program'):
                    items, _ = flow_program.chain(data, tip)
                    require(not spec['open'] and set(spec['plans']) == set(data)
                            and items and items[0][0] == key, 'land the closed program chain in order')
                    flow_program.check_program(key, host, row['program'])
                    if row['pipeline']['status'] == 'checked':
                        flow_pipeline.promote(root, host, data, path, tip)
                        store(path, data)
                timers.enter_context(flow_pipeline.measured(root, key, 'land', sha, enqueue=False))
                if 'pipeline' in row:
                    flow_pipeline.check_result(host, row['pipeline'], tip, sha)
                execution = read_json(host.execution)
                require(execution.get('applied') and execution.get('integration') and execution.get('reviews')
                        and report(host)['phase'] == 'verified' and execution == read_json(host.execution)
                        and head(host.root) == sha, 'require current integrated proofs and independent review')
                require(execution['frozen']['graph'] == row['graph'], 'graph changed before review')
                if 'clarification' in row:
                    note = row['clarification']
                    saved = host.private/'clarification.md'
                    require(saved.resolve() == saved and digest(saved.read_bytes()) == note['sha256']
                            == execution['recoveries'][note['front']]['clarification_sha256'],
                            'clarification changed before review')
                check_reviews(host.root, execution['reviews'], sha)
                outputs = dict(execution['integrated_files'])
                check_base(root, tip, inputs_for(key, jobs, data))
                directory = getattr(args, 'with_test_intent', None)
                if directory is not None:
                    require(row['phase'] == 'staged' and outputs, 'stage the product before attaching an Intent')
                    ticket = test_intent(directory, tip, sha, key, jobs, data, hosts, root)
                    require(ticket['path'] not in outputs, 'test already owned by product')
                    outputs[ticket['path']] = ticket['digest']
                    row['test_intent'] = ticket
                tooling = getattr(args, 'with_tlc', None)
                advance(root, host.root, sha, outputs, key, tooling)
                if tooling:
                    row['tooling_range'] = tooling
                for prior in pending:
                    prior.update(phase='superseded', replaced_by=sha)
                    if defer is not None:
                        prior['supersession'] = 'preview-deferred'
                row.update(phase='landed', sha=sha, outputs=outputs, landed_at=now(),
                           order=1+max((r.get('order',0) for r in data.values()), default=0))
        store(path, data)
        print(json.dumps(dict(plan=key, phase=row['phase'], sha=row['sha'])))


def launch(host, hook, sha, required, graph, resume):
    with _lock(host.root/'.git/tlc-coordinator.lock'):
        check_base(host.root, sha, required)
        require(digest((host.directory/'parallel.json').read_bytes()) == graph, 'graph changed before launch')
        if resume:
            host.launch(hook, resume=True)
        else:
            host.launch(hook)


def follow(root, spec, hosts, data, tip, auto_land, observe):
    """Use the exact same locked gates as explicit actions. No GitHub writes."""
    if any(row['phase'] == 'landed' for row in data.values()):
        if observe:
            run_id = latest(spec['repository'], tip)
            if run_id:
                finish(root, argparse.Namespace(confirm=run_id))
                return True
        return False
    if auto_land:
        items, _ = flow_program.chain(data, tip)
        for key, row in (items[:1] if items else data.items()):
            if row['phase'] != 'staged' or row.get('pipeline', {}).get('status', 'verified') != 'verified':
                continue
            try:
                record = hosts[key].execution
                if record.exists() and read_json(record).get('reviews'):
                    finish(root, argparse.Namespace(confirm=None, land=key, replace_failed=None))
                    return True
            except ERRORS as exc:
                print(f'{key} pending composition: {exc}', file=sys.stderr)
    return False


def coordinate(root, hook, retry=None, repair=None, auto_land=False, observe=False, clarify=None,
               deferred=None, pipeline=None, retry_checks=None, code_first=None, final_checks=False, reprogram=None):
    # A bare --run still handles authorship without executing private adapters.
    if code_first is None:
        code_first = pipeline is not None and not final_checks
    require(not reprogram or (code_first and not (retry or retry_checks)), 'use reprogram in coding mode')
    require(not code_first or not (auto_land or observe or final_checks or repair),
            'coding cannot verify, land, observe, or replace a release. Use --final-checks or explicit --incremental')
    require(not final_checks or (pipeline and not (retry or repair)), 'final checks require a pipeline')
    require(not clarify or retry, 'clarification needs an explicit retry')
    require(deferred is None or not (observe or repair), 'keep deferral separate from observation or repair')
    running, last, ready = {}, None, {}
    next_read = 0
    previous = inventory(root)
    authors = AuthorSlots(previous['slots'])
    initial = True
    queue = flow_pipeline.Queue(root, pipeline, previous['plans'], retry_checks, code_first, final_checks,
                                limit=min(previous['slots'], previous['max_pending']))
    with _lock(root/'.git/tlc-flow.lock'), ThreadPoolExecutor(max_workers=previous['slots']) as pool, \
            ThreadPoolExecutor(max_workers=1) as integration:
        while True:
            with _lock(root/'.git/tlc-coordinator.lock'):
                tip = pivot(root)
                spec = inventory(root, previous)
                if final_checks:
                    require(not spec['open'] and spec == previous, 'final inventory must stay closed and frozen')
                previous = spec
                path, data = ledger(root, spec)
                jobs, hosts = contracts(root, spec, data)
                if initial:
                    if reprogram:
                        flow_program.reprogram(root, reprogram, tip, hosts, data, queue.configs)
                        store(path, data)
                        return 1  # Programming receipts, never final acceptance.
                    if code_first or final_checks:
                        flow_program.validate(spec, hosts, data, tip, queue.configs, final_checks)
                    else:
                        require(not flow_program.pending(data), 'use --code-first or --final-checks for parked work')
                    queue.validate_retry(hosts, data, tip)
                if deferred is not None:
                    if initial:
                        deferred_tip(data, tip, deferred)
                    elif tip != deferred or not any(row['phase'] == 'landed' for row in data.values()):
                        deferred = None
                initial = False
                changed = False
                interrupted = None
                resume = False
                if retry:
                    interrupted = data.pop(retry)
                    require(interrupted['phase'] in ('admitted','partial'), 'retry only an interrupted run')
                    git(root, 'merge-base', '--is-ancestor', interrupted['base'],
                        flow_program.admission(data, tip, code_first))
                    resume = hosts[retry].execution.exists()
                    if clarify:
                        require(resume and interrupted['phase'] == 'partial', 'clarify a partial execution only')
                        host = hosts[retry]
                        host.clarification = (clarify[0], Path(clarify[1]))
                    if resume:
                        # Validate the old evidence and reserve only the remaining authors.
                        import tlc_recovery
                        host = hosts[retry]
                        host.validate()
                        _, accepted, *_ = tlc_recovery.prepare(host, digest(hook.read_bytes()) if hook else None)
                        jobs[retry]['cost'] = min(jobs[retry]['cost'], len(host.fronts) - len(accepted))
                for key, (_, future) in list(running.items()):
                    if future.done():
                        del running[key]
                        if data[key]['phase'] not in LANDED:
                            changed = True
                            error = future.exception()
                            data[key].update(phase='partial' if error else 'staged', stopped_at=now())
                            note(root, key, 'authorship', 'failed' if error else 'passed',
                                 data[key]['base'], at=data[key]['stopped_at'])
                            if error:
                                data[key]['error'] = str(error)[:240]
                free = authors.free()
                program_tip = flow_program.admission(data, tip, code_first)
                resume_base = interrupted['base'] if code_first and resume else program_tip
                if retry:
                    jobs = {retry:jobs[retry], **jobs}
                # Validate only potential admissions. Refill immediately on a failed preflight.
                checked = set()
                while True:
                    chosen, blocked = select(jobs, data, free, spec['max_pending'], repair,
                                             shared=True, deferred=deferred, code_first=code_first)
                    candidates = set(chosen) - checked
                    if not candidates:
                        break
                    for key in candidates:
                        host = hosts[key]
                        try:
                            check_session(host, key == retry and resume)
                            if code_first:
                                require(key in queue.configs, 'missing focused pipeline for '+key)
                                if not (key == retry and resume):
                                    flow_pipeline.refresh(root, host, program_tip)
                            auth_base = resume_base if key == retry else program_tip
                            check_base(host.root, auth_base, inputs_for(key, jobs, data))
                            host.validate()
                            require(hook or not any(f['depends_on'] for f in host.fronts.values()),
                                    'trusted acceptance hook required')
                        except ERRORS as exc:
                            jobs[key]['error'] = str(exc)[:240]
                        checked.add(key)
                require(not retry or retry in chosen, 'retry blocked: '+str(blocked.get(retry)))
                for key in jobs:
                    if key not in data and not any(r not in ('insufficient host slots','preview backlog full')
                                                  for r in blocked.get(key, [])):
                        ready.setdefault(key, now())
                    else:
                        ready.pop(key, None)
                for key in chosen:
                    host = hosts[key]
                    host.author_slots = authors
                    required = inputs_for(key, jobs, data)
                    auth_base = resume_base if key == retry else program_tip
                    data[key] = dict(phase='admitted', repository=spec['repository'], base=auth_base, graph=jobs[key]['graph'],
                                     contract=spec['plans'][key], ready_at=ready[key], admitted_at=now())
                    if key == retry:
                        data[key]['interruptions'] = interrupted.pop('interruptions', []) + [interrupted]
                        if clarify:
                            data[key]['clarification'] = dict(front=clarify[0], sha256=digest(host.clarification_bytes))
                    note(root, key, 'authorship', 'queued', auth_base, at=ready[key])
                    note(root, key, 'authorship', 'started', auth_base, at=data[key]['admitted_at'])
                    store(path, data)
                    running[key] = host, pool.submit(launch, host, hook, auth_base, required, jobs[key]['graph'],
                                                     key == retry and resume)
                retry = None
                if repair in chosen:
                    repair = None
                if changed and not chosen:
                    store(path, data)
                checked_plan = queue.tick(integration, path, hosts, data, tip)
                event = dict(pivot=tip, admitted=chosen, blocked=blocked, free_before=free,
                             phases={k:r['phase'] for k,r in data.items()},
                             pipelines={k:r['pipeline']['status'] for k,r in data.items() if 'pipeline' in r})
                if event != last:
                    print(json.dumps(event), flush=True)
                    last = event
            if auto_land or observe:
                poll = observe and time.monotonic() >= next_read and any(
                    r['phase'] == 'landed' for r in data.values())
                if poll:
                    next_read = time.monotonic() + 30
                try:
                    if follow(root, spec, hosts, data, tip, auto_land, poll):
                        continue
                except ERRORS as exc:
                    print(f'Preview still pending: {exc}', file=sys.stderr)
            if checked_plan:
                continue
            if running or queue.future:
                futures = [f for _, f in running.values()]
                if queue.future:
                    futures.append(queue.future)
                wait(futures, timeout=1, return_when=FIRST_COMPLETED)
            elif spec['open']:
                time.sleep(2)
            elif not chosen:
                return 0 if complete(tip, spec, data) else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument('--run', action='store_true')
    action.add_argument('--land', metavar='PLAN')
    action.add_argument('--confirm', metavar='GITHUB_RUN_ID')
    action.add_argument('--status', action='store_true')
    action.add_argument('--prediction-metrics', action='store_true', help='walk-forward evaluation of final proof order')
    phase = parser.add_mutually_exclusive_group()
    phase.add_argument('--code-first', action='store_const', const=True,
                       help='program privately with focused unit checks (default with --pipeline)')
    phase.add_argument('--incremental', dest='code_first', action='store_const', const=False,
                       help='run full checks and independent review per increment')
    phase.add_argument('--final-checks', action='store_true', help='run all proofs and reviews on a closed programmed scope')
    action.add_argument('--metrics', nargs='?', const='', metavar='PLAN', help='show observed wait and run times')
    action.add_argument('--timing', nargs=3, metavar=('PLAN','STAGE','EVENT'),
                        help='record a manual stage boundary, such as correction started or passed')
    parser.add_argument('--deferred-tip', metavar='SHA',
                        help='exclude exactly one authorized deferred preview from the development window')
    action.add_argument('--enqueue', nargs=2, metavar=('PLAN', 'CHECKOUT'),
                        help='register an isolated plan in the shared window without launching it')
    parser.add_argument('--needs', action='append', default=[], metavar='PLAN',
                        help='additional contract or resource dependency (repeatable)')
    parser.add_argument('--dry-run', action='store_true', help='preview registration without writing it')
    parser.add_argument('--repair-of', metavar='PLAN', help='register a repair of the current pending plan')
    parser.add_argument('--with-tlc', metavar='BASE..RELEASE',
                        help='include an explicitly reviewed coordinator upgrade during manual landing')
    parser.add_argument('--with-test-intent', metavar='DIRECTORY', type=Path,
                        help='include a separately verified one-file test Intent during manual landing')
    parser.add_argument('--accept', type=Path)
    parser.add_argument('--pipeline', type=Path, help='trusted absolute private adapter configuration')
    parser.add_argument('--auto-land', action='store_true', help='fast-forward reviewed local candidates')
    parser.add_argument('--observe', action='store_true', help='read the latest GitHub deployment for the pivot')
    recovery = parser.add_mutually_exclusive_group()
    recovery.add_argument('--retry', metavar='PLAN')
    recovery.add_argument('--retry-checks', metavar='PLAN')
    recovery.add_argument('--reprogram', metavar='PLAN', help='recheck a corrected failed final candidate and its successors')
    parser.add_argument('--clarify', nargs=2, metavar=('FRONT','NOTE.md'),
                        help='supply approved context for the only remaining BLOCKED author during --retry')
    recovery.add_argument('--repair', metavar='PLAN')
    replacement = parser.add_mutually_exclusive_group()
    replacement.add_argument('--replace-failed', metavar='OLD_SHA')
    replacement.add_argument('--defer-preview', metavar='OLD_SHA',
                             help='advance local development only and keep cumulative preview unconfirmed')
    args = parser.parse_args()
    if (args.code_first is not None or args.final_checks) and not (args.run and args.pipeline):
        parser.error('use --run --pipeline ABS_JSON with the selected phase')
    if args.reprogram and (not args.pipeline or args.code_first is False or args.final_checks):
        parser.error('use --run --pipeline ABS_JSON --reprogram PLAN in coding mode')
    if args.pipeline and not args.run or args.retry_checks and not args.pipeline:
        parser.error('use --run --pipeline ABS_JSON [--retry-checks PLAN]')
    if args.deferred_tip is not None and (not args.run or args.repair or args.observe):
        parser.error('use --deferred-tip only with a development --run without --repair or --observe')
    if args.clarify and not (args.run and args.retry):
        parser.error('use --clarify FRONT /absolute/NOTE.md only with --run --retry PLAN')
    if (args.needs or args.dry_run or args.repair_of is not None) and not args.enqueue:
        parser.error('use --needs, --repair-of and --dry-run with --enqueue')
    if args.defer_preview is not None and not args.land:
        parser.error('use --defer-preview only with --land')
    if args.with_tlc is not None and (not args.land or not args.with_tlc):
        parser.error('use --with-tlc BASE..RELEASE only with --land')
    if args.with_test_intent is not None and not args.land:
        parser.error('use --with-test-intent only with --land')
    if (args.auto_land or args.observe) and not args.run:
        parser.error('use --auto-land and --observe with --run')
    if ((args.accept or args.retry or args.repair) and not args.run) or (args.replace_failed and not args.land):
        parser.error('use --accept/--retry/--repair with --run or --replace-failed with --land')
    root = Path.cwd().resolve()
    try:
        require((root/'.git').is_dir() and (root/'.git').resolve() == root/'.git'
                and not (root/'.git/tlc-preview').exists(), 'ordinary coordinator checkout required')
        if args.enqueue:
            key, checkout = args.enqueue
            print(json.dumps(enqueue(root, key, Path(checkout), args.needs, args.dry_run, args.repair_of)))
            return 0
        if args.run:
            return coordinate(root, args.accept, args.retry, args.repair, args.auto_land, args.observe,
                              args.clarify, args.deferred_tip, args.pipeline, args.retry_checks,
                              args.code_first, args.final_checks, args.reprogram)
        if args.prediction_metrics:
            from predictive_history import report as evaluate_history
            print(json.dumps(evaluate_history(root), indent=2))
            return 0
        if args.metrics is not None:
            print(json.dumps(summary(root, args.metrics or None), indent=2))
            return 0
        if args.timing:
            key, stage, event = args.timing
            require(key in inventory(root)['plans'], 'unknown timing plan')
            print(json.dumps(note(root, key, stage, event)))
            return 0
        if args.status:
            spec = inventory(root)
            _, data = ledger(root, spec)
            tip = pivot(root)
            done = complete(tip, spec, data)
            print(json.dumps(dict(pivot=tip, confirmed=done, plans=data), indent=2))
            return 0 if done else 1
        finish(root, args)
        return 0
    except ERRORS as exc:
        print(f'TLC flow stopped: {exc}', file=sys.stderr)
        return 2


if __name__ == '__main__':
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8', errors='replace')
    sys.exit(main())
