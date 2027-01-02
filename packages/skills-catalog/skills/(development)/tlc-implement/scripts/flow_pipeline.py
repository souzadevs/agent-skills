"""Opt-in coordinator adapters. Keep candidate checks off the pivot and author pool."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

from autogate import digest, read_json, require
from compose import store
from flow_metrics import note
import flow_program
from record_review import attach
from status import report
from tlc_import import _lock
from tlc_session import now

SCRIPTS = Path(__file__).resolve().parent


def _hash(path):
    require(path.resolve() == path and path.is_file(), 'missing or linked pipeline file')
    return digest(path.read_bytes())


def profiles(path, root, plans, code_first=False):
    if path is None:
        return {}
    path = Path(path)
    roots = [root] + [Path(p['checkout']) for p in plans.values()]

    def private(file):
        require(file.is_absolute() and not any(p in file.parents for p in roots),
                'keep pipeline inputs outside working trees')
        return _hash(file)

    private(path)
    obj = read_json(path)
    require(set(obj) == {'plans'} and isinstance(obj['plans'],dict) and obj['plans'],
            'expected named pipeline plans')
    for key, cfg in obj['plans'].items():
        if code_first and isinstance(cfg, dict):
            require('unit' in cfg, 'default programming needs a unit adapter for '+key+
                    '. Use --incremental only for per-increment validation')
        required = {'prepare','unit','owner'} if code_first else {'prepare','tests','technical','owner'}
        require(key in plans and isinstance(cfg, dict) and required <= set(cfg)
                and set(cfg) <= required | {'tests','technical','visual','parallel_runs','unit','critical',
                                            'regression','validation_resources'}
                and isinstance(cfg['owner'], str) and cfg['owner'].strip(),
                'invalid pipeline profile or unknown plan')
        hashes = {}
        critical = cfg.get('critical', [])
        require(isinstance(critical, list) and all(isinstance(n,str) and re.fullmatch(r'[\w-]+', n)
                                                   for n in critical), 'invalid critical Run list')
        resources = cfg.get('validation_resources', [])
        if 'validation_resources' in cfg:
            require(isinstance(resources, list) and resources and
                    all(isinstance(r, str) and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]*', r)
                        for r in resources) and len(set(map(str.casefold, resources))) == len(resources),
                    'invalid validation resources for '+key)
        claims = set(map(str.casefold, resources))
        cost = 1
        for role in set(cfg) - {'owner', 'critical', 'validation_resources'}:
            file = Path(cfg[role])
            hashes[role] = private(file)
            if role == 'parallel_runs':
                from check_proofs import parse_parallel
                cost, groups = parse_parallel(file)
                claims.update(*groups.values())
            else:
                require(file.suffix == '.py', 'expected a private Python adapter')
        cfg['hashes'] = hashes
        if resources:
            cfg['claims'], cfg['cost'] = claims, cost
    return obj['plans']


def validation_window(items, configs, limit, retry):
    """Reserve a contiguous prefix. Unknown isolation means exclusive use."""
    keys, busy = [], set()
    for index, (key, row) in enumerate(items):
        if key not in configs or (key != retry and not flow_program.parked(row)):
            break
        cfg = configs[key]
        claims, cost = cfg.get('claims'), cfg.get('cost', 1)
        if keys and (not claims or not busy.isdisjoint(claims) or cost > limit):
            break
        if index == len(items)-1:
            require('regression' in cfg, 'cumulative regression adapter required')
        keys.append(key)
        limit -= cost
        if not claims or limit <= 0:
            break
        busy.update(claims)
    return keys


def _input(cfg, role):
    path = Path(cfg[role])
    require(_hash(path) == cfg['hashes'][role], 'pipeline input changed: '+role)
    return path


@contextmanager
def measured(root, key, stage, sha, queued=None, *, enqueue=True):
    if enqueue:
        note(root, key, stage, 'queued', sha, at=queued)
    note(root, key, stage, 'started', sha)
    try:
        yield
    except Exception:
        note(root, key, stage, 'failed', sha)
        raise
    note(root, key, stage, 'passed', sha)


def _run(command, host, log, env):
    with log.open('xb') as out:
        result = subprocess.run(command, cwd=host.root, stdin=subprocess.DEVNULL,
                                stdout=out, stderr=subprocess.STDOUT, env=env)
    require(result.returncode == 0, 'failed '+log.name+' in '+str(log.parent))


def _prove(host, cfg, folder):
    cmd = [sys.executable, '-B', str(SCRIPTS/'check_proofs.py'), host.directory.name]
    if 'parallel_runs' in cfg:
        cmd += ['--parallel-runs', str(_input(cfg, 'parallel_runs'))]
    if (folder/'predictive.json').is_file():
        cmd += ['--predictive', str(folder/'predictive.json')]
    _run(cmd, host, folder/'proofs.log', os.environ.copy())


def check_result(host, state, tip, sha, *, private=False):
    """Recheck the exact reviewed artifacts on manual and automatic land alike."""
    require(state['status'] == ('checked' if private else 'verified')
            and state['base'] == tip and state['sha'] == sha,
            'pipeline pending, failed or stale. Revalidate this composition')
    folder = host.private/state['attempt']
    for role in ('tests', 'regression'):
        if role in state:
            require(_hash(folder/(role+'.log')) == state[role], role+' evidence changed after review')
    require(_hash(host.directory/'proofs.md') == state['proofs'], 'proofs changed after review')
    technical = folder/'technical.md' if private else host.directory/'verification.md'
    require(_hash(technical) == state['technical'], 'technical report changed')
    if 'visual' in state:
        require(_hash(host.private/state['attempt']/'visual.md') == state['visual'],
                'visual report changed after review')


def refresh(root, host, base):
    """Move a clean, unapplied candidate forward, never rebase or replace local edits."""
    from flow import check_base, git, head
    original = head(host.root)
    if original != base:
        check_base(host.root, original, {})
        git(host.root, 'fetch', '--no-tags', '--no-write-fetch-head', '--no-recurse-submodules',
            str(root), base)
        git(host.root, 'merge-base', '--is-ancestor', original, base)
        git(host.root, 'merge', '--ff-only', '--no-edit', base)
    check_base(host.root, base, {})


def run(root, host, base, cfg, queued, *, code_first=False, published=None, prior=0, program=None,
        cumulative=False, speculative=False):
    from flow import check_base, git, head, pivot
    key = host.directory.name
    with _lock(host.root/'.git/tlc-coordinator.lock'):
        folder = Path(tempfile.mkdtemp(prefix='checks-', dir=host.private))
        proof = host.directory/'proofs.md'
        verification = host.directory/'verification.md'

        def current(sha):
            require(pivot(root) == (published or base), 'pivot moved. Recompose and repeat checks')
            check_base(host.root, sha, {})

        def invoke(role, sha, target):
            result = folder/(role+'.json')
            env = dict(os.environ, TLC_PLAN=key, TLC_STAGE=role, TLC_BASE=base, TLC_REVISION=sha,
                       TLC_PIVOT=str(root), TLC_REPORT=str(target), TLC_RESULT=str(result), TLC_SCRIPTS=str(SCRIPTS))
            _run([sys.executable, '-B', str(_input(cfg, role))], host, folder/(role+'.log'), env)
            return result

        with measured(root, key, 'prepare', base, queued):
            data = read_json(host.execution)
            require(not data.get('reviews') and not verification.exists(),
                    'archive any prior review before retrying checks')
            require(pivot(root) == (published or base), 'stale pipeline base')
            if not data.get('applied'):
                refresh(root, host, base)
                host.apply()
            if program:
                check_base(host.root, program['sha'], program['outputs'])
            else:
                invoke('prepare', head(host.root), folder/'prepare.md')
            sha = head(host.root)
            require(sha != base, 'prepare must commit the candidate')
            git(host.root, 'merge-base', '--is-ancestor', base, sha)
            current(sha)
        if code_first:
            with measured(root, key, 'unit', sha):
                invoke('unit', sha, folder/'unit.md')
                current(sha)
                require((folder/'unit.log').read_bytes().strip(), 'missing focused check evidence')
                return flow_program.snapshot(root, host, base, sha, folder, prior)
        with measured(root, key, 'tests', sha):
            invoke('tests', sha, folder/'tests.md')
            current(sha)
            require((folder/'tests.log').read_bytes().strip(), 'missing test evidence')
            host.integrate(folder/'tests.log', cfg['owner'])
        with measured(root, key, 'proofs', sha):
            if proof.exists():
                _hash(proof)
                proof.rename(folder/'prior-proofs.md')
            if program:
                store(folder/'predictive.json', dict(pivot=str(root), base=base, sha=sha,
                                                      critical=cfg.get('critical', [])))
            _prove(host, cfg, folder)
            if cumulative:
                current(sha)
                invoke('regression', sha, folder/'regression.md')
                require((folder/'regression.log').read_bytes().strip(), 'missing cumulative regression evidence')
            current(sha)
            proof_hash = _hash(proof)
            match = re.search(r'^\*\*HEAD\*\*: ([0-9a-f]{4,40})$',
                              proof.read_text(encoding='utf-8'), re.M)
            require(match and sha.startswith(match[1]) and
                    git(host.root, 'rev-parse', '--verify', match[1]+'^{commit}') == sha,
                    'missing current proof revision')

        def review(role):
            with measured(root, key, role, sha):
                target = verification if role == 'technical' and not speculative else folder/(role+'.md')
                start = now()
                result = invoke(role, sha, target)
                end = now()
                _hash(result)
                receipt = read_json(result)
                instance = receipt['instance']
                require(receipt['revision'] == sha and receipt['verdict'] == 'PASS'
                        and receipt['source'] in ('codex-exec','subagent')
                        and isinstance(instance, str) and instance.strip(), 'invalid '+role+' review receipt')
                content = target.read_text(encoding='utf-8')
                require(sha in content and re.search(r'^\*\*Verdict\*\*\s*:\s*PASS\s*$',content,re.M),
                        'missing '+role+' PASS for this candidate')
                return (receipt['source'], instance, start, end), _hash(target)

        state = dict(base=base, sha=sha, proofs=proof_hash, attempt=folder.name,
                     tests=_hash(folder/'tests.log'), status='checked' if speculative else 'verified')
        if cumulative:
            state['regression'] = _hash(folder/'regression.log')
        with measured(root, key, 'review', sha):
            roles = ['technical'] + (['visual'] if 'visual' in cfg else [])
            identities = {cfg['owner'].strip().casefold()}
            identities.update(row['instance'].strip().casefold() for row in data['runs'])
            with ThreadPoolExecutor(max_workers=len(roles)) as pool:
                reviews = {role: pool.submit(review,role) for role in roles}
                for role, future in reviews.items():
                    receipt, state[role] = future.result()
                    identity = receipt[1].strip().casefold()
                    require(identity not in identities, 'require distinct authors, integrator and reviewers')
                    identities.add(identity)
            current(sha)
            check_result(host, state, base, sha, private=speculative)
            if speculative:
                state['receipt'] = reviews['technical'].result()[0]
                return state
            attach(host.root, host.directory, *reviews['technical'].result()[0])
            require(report(host)['phase'] == 'verified', 'incomplete review evidence')
            current(sha)
        note(root, key, 'land', 'queued', sha)
        return state


def promote(root, host, data, path, tip):
    """Caller holds both coordinator locks and has established chain order."""
    from flow import check_base, pivot
    row = data[host.directory.name]
    state, program = row['pipeline'], row['program']
    sha = program['sha']
    require(pivot(root) == tip == program['base'], 'stale validation base')
    check_base(host.root, sha, program['outputs'])
    check_result(host, state, tip, sha, private=True)
    source = host.private/state['attempt']/'technical.md'
    target = host.directory/'verification.md'
    require(not read_json(host.execution).get('reviews'), 'preserve prior review')
    with target.open('xb') as output:
        output.write(source.read_bytes())
    require(_hash(target) == state['technical'], 'technical report changed during promotion')
    try:
        attach(host.root, host.directory, *state['receipt'])
    except Exception as exc:
        # A malformed private report can pass the adapter's PASS check yet
        # fail the full verifier. Retain the original and unblock explicit retry.
        state.update(status='failed', error=str(exc)[:400])
        store(path, data)
        if not read_json(host.execution).get('reviews') and _hash(target) == state['technical']:
            target.rename(source.with_name('rejected.md'))
        raise
    require(report(host)['phase'] == 'verified', 'incomplete review evidence')
    check_base(host.root, sha, program['outputs'])
    state['status'] = 'verified'
    note(root, host.directory.name, 'land', 'queued', sha)


def validate_batch(root, hosts, programs, configs, published, last):
    """Workers own only their private candidates. Drain all before any landing."""
    with ThreadPoolExecutor(max_workers=len(programs)) as pool:
        jobs = {key: pool.submit(run, root, hosts[key], rec['base'], configs[key], now(),
                                 published=published, program=rec, cumulative=key == last,
                                 speculative=True) for key, rec in programs.items()}
    results = {}
    for key, job in jobs.items():
        try:
            results[key] = job.result()
        except Exception as exc:
            results[key] = dict(status='failed', base=programs[key]['base'], error=str(exc)[:400])
            print(f'{key} checks stopped: {exc}', file=sys.stderr)
    return results


class Queue:
    """One integration worker. Only the coordinator thread writes the plan ledger."""
    def __init__(self, root, path, plans, retry, code_first=False, final=False, limit=1):
        self.root = root
        self.limit = min(4, limit)
        self.batch = None
        self.configs = profiles(path, root, plans, code_first)
        self.code_first = code_first
        self.final = final
        require(not code_first or (self.configs and all('unit' in c for c in self.configs.values())),
                'supply focused unit adapters for programming')
        self.retry = retry
        require(not retry or retry in self.configs, 'retry requires a configured pipeline plan')
        self.future = None

    def validate_retry(self, hosts, data, tip):
        if not self.retry:
            return
        from flow import head
        row = data.get(self.retry, {})
        prior = row.get('pipeline', {})
        require(not self.code_first or not row.get('program'), 'already programmed')
        if self.final:
            items, _ = flow_program.chain(data, tip)
            require(items and items[0][0] == self.retry, 'retry the next candidate in order')
        require(row.get('phase') == 'staged' and prior, 'retry requires staged checks')
        if prior['status'] in ('verified', 'checked'):
            host = hosts[self.retry]
            sha = head(host.root)
            try:
                check_result(host, prior, tip, sha, private=prior['status'] == 'checked')
            except (ValueError, OSError):
                return  # evidence stale or archived
            raise ValueError('already verified. Retry only interrupted, failed or stale checks')

    def collect(self, path, hosts, data, tip, results):
        items, _ = flow_program.chain(data, tip)
        require(list(self.batch) == [k for k, _ in items[:len(self.batch)]]
                and all(data[k]['program'] == rec for k, rec in self.batch.items()),
                'program chain changed during validation')
        blocked = False
        for key, result in results.items():
            row = data[key]
            if blocked:
                row.setdefault('discarded_checks', []).append(result)
                row['pipeline'] = row['program'].copy()
                continue
            row['pipeline'] = result
            if key == self.key and result['status'] == 'checked':
                with _lock(hosts[key].root/'.git/tlc-coordinator.lock'):
                    promote(self.root, hosts[key], data, path, tip)
            blocked = result['status'] == 'failed'

    def tick(self, pool, path, hosts, data, tip):
        changed = False
        for key, row in data.items():
            if row['phase'] == 'staged' and key in self.configs and 'pipeline' not in row:
                row['pipeline'] = dict(status='queued', base=tip)
                changed = True
        if changed:
            store(path, data)
        if self.future is not None:
            if not self.future.done():
                return False
            try:
                result = self.future.result()
                if self.batch:
                    self.collect(path, hosts, data, tip, result)
                else:
                    data[self.key]['pipeline'] = result
                if self.code_first:
                    data[self.key]['program'] = result.copy()
            except Exception as exc:
                data[self.key]['pipeline'].update(status='failed', error=str(exc)[:400])
                print(f'{self.key} checks stopped: {exc}', file=sys.stderr)
            self.batch = self.future = None
            store(path, data)
            return True
        items, base = flow_program.chain(data, tip) if self.code_first or self.final else ([], tip)
        if self.final:
            if not items:
                return False
            key, row = items[0]
            if row['pipeline']['status'] == 'checked' and not self.retry:
                with _lock(hosts[key].root/'.git/tlc-coordinator.lock'):
                    promote(self.root, hosts[key], data, path, tip)
                store(path, data)
                return True
            keys = validation_window(items, self.configs, self.limit, self.retry)
            if not keys:
                return False
            self.key, self.retry = key, None
            # Only the head is running in the ledger. After an interruption
            # successors still have their unit receipts and no attached review.
            row['pipeline'] = dict(status='running',base=tip)
            store(path, data)
            if len(keys) > 1:
                self.batch = {k: data[k]['program'] for k in keys}
                self.future = pool.submit(validate_batch, self.root, hosts, self.batch,
                                          self.configs, tip, items[-1][0])
                return False
            self.future = pool.submit(run, self.root, hosts[key], tip, self.configs[key], now(),
                                      program=row['program'], cumulative=len(items) == 1)
            return False
        for key, row in data.items():
            if row['phase'] != 'staged' or key not in self.configs:
                continue
            if key != self.retry and (self.retry or row['pipeline']['status'] != 'queued'):
                continue
            queued = now() if self.retry else row.get('stopped_at')
            self.key, self.retry = key, None
            row['pipeline'] = dict(status='running',base=base)
            store(path, data)
            options = dict(code_first=True, published=tip, prior=flow_program.prior_order(data)) if self.code_first else {}
            self.future = pool.submit(run, self.root, hosts[key], base, self.configs[key], queued, **options)
            break
        return False
