"""Resume a recorded technical interruption once. Never reissue accepted work."""
import json

from autogate import digest, read_json, require
from compose import store
from measure import measure
from tlc_session import local_io_failure, safe


def _legacy_local_error(private, fid):
    paths = list(private.glob(f'{fid}-*/events.jsonl'))
    if len(paths) != 1 or paths[0].resolve() != paths[0]:
        return False
    last = ''
    with paths[0].open(encoding='utf-8') as stream:
        for line in stream:
            event = json.loads(line)
            item = event.get('item') or {}
            if event.get('type') == 'item.completed' and item.get('type') == 'agent_message':
                last = item.get('text', '').strip()
    return local_io_failure(last)


def prepare(host, gate_hash):
    data = read_json(host.execution)
    require(data.get('engine') == 'tlc-auto-1' and data.get('failed') and not data.get('applied')
            and not data.get('recoveries'), 'expected one interrupted, unimported queue')
    require(host.base == read_json(host.private/'base.json'), 'sources moved before recovery')
    require(data.get('gate') == gate_hash and host.freeze == data['frozen'] == read_json(host.private/'freeze.json'),
            'plan, evidence or acceptance hook changed before recovery')
    state = read_json(host.statefile)
    require(dict(state, fronts={}) == host.initial_state(), 'capacity changed before recovery')
    measured = measure(host.directory, partial=True)
    require(not measured['recoveries'], 'already resumed')
    accepted = {r['front']: r for r in data['runs']}
    require(len(accepted) == len(data['runs']) == measured['deliveries']
            and set(accepted) == {r['front'] for r in measured['intervals']}, 'accepted set changed')
    for fid, receipt in accepted.items():
        require(receipt == read_json(host.receipts/(fid+'.json')) and receipt['accepted'] is True
                and receipt['graph'] == host.freeze['graph']
                and set(receipt['files']) == set(host.fronts[fid]['writes']), 'changed receipt')
        for name, expected in receipt['files'].items():
            require(digest(safe(host.private/'staged', name).read_bytes()) == expected,
                    f'{name}: changed staged delivery')
    failed = {fid for fid, row in state['fronts'].items() if row['status'] == 'failed'}
    require(failed == set(data['failed']) and not failed.intersection(measured['retries']),
            'inconsistent failure or retry already consumed')
    require(measured['attempts'] + len(host.fronts) - len(accepted) <= host.profile['max_sessions'],
            'recovery exceeds session budget')
    rows = [json.loads(line) for line in host.log.read_text(encoding='utf-8').splitlines()]
    reasons, recovery = {}, {}
    for fid in sorted(failed):
        events = [e for e in rows if e.get('front') == fid]
        def one(label):
            matches = [e for e in events if e['label'] == label]
            require(len(matches) == 1, f'{fid}: invalid interrupted event {label}')
            return matches[0]
        reason = one('process_exit').get('transient')
        error = one('failed')['error']
        require(error == data['failed'][fid], 'failure evidence changed')
        if reason is None and 'no explicit delivery' in error and _legacy_local_error(host.private, fid):
            reason = 'local_io'
        require(reason in ('timeout', 'transport', 'local_io'), f'{fid}: failure is not a transient interruption')
        reasons[fid] = reason
        recovery[fid] = dict(start=one('start')['at'], end=one('failed')['at'],
                             instance=next((e['instance'] for e in events if e['label'] == 'id'), None))
        del state['fronts'][fid]
    return state, accepted, recovery, reasons, measured


def resume(host, prepared):
    state, accepted, recovery, reasons, measured = prepared
    host.accepted = accepted
    host.recoveries = recovery
    host.retried = len(measured['retries']) + len(recovery)
    host.no_retry = set(recovery)
    snapshot = host.private/'before-resume.json'
    require(not snapshot.exists(), 'recovery snapshot already exists')
    store(snapshot, read_json(host.execution))
    stamp = host.emit('resume', ids=sorted(reasons), reasons=reasons)
    for row in recovery.values():
        row['resumed'] = stamp
    return state, measured['attempts'] - len(measured['retries']) - len(recovery)
