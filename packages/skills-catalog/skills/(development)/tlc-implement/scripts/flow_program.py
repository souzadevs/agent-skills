"""One coordinator, two phases. Private program commits are never release receipts."""
from autogate import digest, read_json, require
from tlc_session import safe


def parked(row):
    return (row.get('phase') == 'staged' and bool(row.get('program'))
            and row.get('pipeline', {}).get('status') == 'programmed')


def snapshot(root, host, base, sha, folder, prior):
    """Pin a program-only increment without advancing the integration branch."""
    from flow import check_base, git
    outputs = {name: digest(safe(host.root, name).read_bytes())
               for front in host.fronts.values() for name in front['writes']}
    changed = set(git(host.root, 'diff', '--no-renames', '--name-only', '-z', base, sha).split('\0')) - {''}
    prefix = '.specs/features/' + host.directory.name + '/'
    require(outputs and all(p in outputs or p.startswith(prefix) for p in changed),
            'program snapshot contains unrelated files')
    check_base(host.root, sha, outputs)
    git(host.root, 'ls-files', '--error-unmatch', '--', *outputs)
    git(root, 'fetch', '--no-tags', '--no-write-fetch-head', '--no-recurse-submodules', str(host.root), sha)
    git(root, 'update-ref', 'refs/tlc/programmed/'+sha, sha)
    return dict(status='programmed', base=base, sha=sha, attempt=folder.name,
                outputs=outputs, unit=digest((folder/'unit.log').read_bytes()),
                order=prior+1)


def pending(data):
    return [(k, r) for k, r in data.items() if r.get('phase') == 'staged' and r.get('program')]


def chain(data, tip):
    """Each staged SHA includes preceding changes. Final verification visits them in order."""
    items = sorted(pending(data), key=lambda p: p[1]['program']['order'])
    for _, row in items:
        snapshot = row['program']
        require(snapshot['base'] == tip, 'private coding chain diverged. Reconcile before continuing')
        tip = snapshot['sha']
    return items, tip


def check_program(key, host, rec):
    from flow import check_base
    check_base(host.root, rec['sha'], rec['outputs'])
    log = host.private/rec['attempt']/'unit.log'
    require(log.resolve() == log and log.is_file() and digest(log.read_bytes()) == rec['unit'],
            'unit receipt missing or changed: '+key)
    require(read_json(host.execution).get('applied'), 'missing programmed delivery')


def validate(spec, hosts, data, tip, configs, final):
    if final:
        require(not spec['open'] and set(data) == set(spec['plans']) and
                all(r['phase'] in ('healthy', 'landed', 'superseded') or
                    (r['phase'] == 'staged' and r.get('program')) for r in data.values()),
                'close the inventory and finish programming every registered plan first')
    else:
        # Advancing the pivot under a new programming chain would invalidate its base.
        require(not any(row['phase'] == 'staged' and not row.get('program') and
                        row.get('pipeline', {}).get('status') == 'verified' for row in data.values()),
                'finish the reviewed candidate with --incremental before programming')
    items, _ = chain(data, tip)
    for key, row in items:
        check_program(key, hosts[key], row['program'])
        if not final:
            require(parked(row), 'finish or reconcile the active final validation first')
    if final and items:
        require(items[0][0] in configs, 'supply the final pipeline profile for '+items[0][0])
        if len(items) == 1:
            require('regression' in configs[items[0][0]], 'supply the cumulative regression and E2E adapter')


def reprogram(root, key, tip, hosts, data, configs):
    """Re-check a corrected suffix. Retain every old receipt, never reset an author's files."""
    from flow import check_base, head, git
    from flow_pipeline import run
    items, _ = chain(data, tip)
    require(items and items[0][0] == key and items[0][1]['pipeline']['status'] == 'failed',
            'reprogram only the first failed final candidate')
    # Owners reconcile their own checkouts first. All commits must extend the pinned work.
    for name, row in items:
        host = hosts[name]
        sha = head(host.root)
        require(name in configs and (name == key or parked(row) or
                row['pipeline']['status'] in ('checked', 'failed')), 'reconcile the whole unlanded suffix')
        require(sha != row['program']['sha'], 'supply the corrected commit, including dependent compositions')
        git(host.root, 'merge-base', '--is-ancestor', row['program']['sha'], sha)
        check_base(host.root, sha, {})
        require(not read_json(host.execution).get('reviews'), 'preserve prior reviews on changes')
    published = tip
    for name, row in items:
        previous = row['program']
        git(hosts[name].root, 'merge-base', '--is-ancestor', tip, head(hosts[name].root))
        result = run(root, hosts[name], tip, configs[name], None, code_first=True,
                     published=published,
                     prior=previous['order']-1, program=dict(sha=head(hosts[name].root), outputs={}))
        row.setdefault('program_history', []).append(dict(snapshot=previous, pipeline=row['pipeline']))
        row.update(program=result, pipeline=result.copy())
        tip = result['sha']


def admission(data, tip, code_first):
    """Only this explicit mode accepts a programmed dependency. Never treat it as landed."""
    if not code_first:
        return tip
    return chain(data, tip)[1]


def prior_order(data):
    return max((max(r.get('order', 0), r.get('program', {}).get('order', 0))
                for r in data.values()), default=0)
