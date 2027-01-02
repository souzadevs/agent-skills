"""Resume a technical interruption or one explicitly clarified refusal. Never reissue accepted work."""
import json

import tlc_drafts

from autogate import digest, read_json, require
from compose import store
from measure import measure
from tlc_session import local_io_failure, safe


def _last_message(private, fid):
    paths = list(private.glob(f'{fid}-*/events.jsonl'))
    if len(paths) != 1 or paths[0].resolve() != paths[0]:
        return ''
    last = ''
    with paths[0].open(encoding='utf-8') as stream:
        for line in stream:
            event = json.loads(line)
            item = event.get('item') or {}
            if event.get('type') == 'item.completed' and item.get('type') == 'agent_message':
                last = item.get('text', '').strip()
    return last


def clarification(host, path):
    """Read reviewed context once. Never add files to the worker or change its contract."""
    require(path.is_absolute() and path.resolve() == path and path.is_file() and path.suffix == '.md'
            and 40 <= path.stat().st_size <= 32768, 'use an absolute regular Markdown clarification (40-32768 bytes)')
    raw = path.read_bytes()
    require(len(raw.decode('utf-8').strip()) >= 40 and b'\0' not in raw, 'empty or invalid clarification')
    require(getattr(host, 'clarification_bytes', raw) == raw, 'clarification changed since admission')
    require(not (host.private/'clarification.md').exists(), 'clarification already supplied')
    host.clarification_bytes = raw
    return digest(raw)


def prepare(host, gate_hash):
    data = read_json(host.execution)
    require(data.get('engine') == 'tlc-auto-1' and data.get('failed') and not data.get('applied'),
            'expected an interrupted, unimported queue')
    require(host.base == read_json(host.private/'base.json'), 'sources moved before recovery')
    require(data.get('gate') == gate_hash and host.freeze == data['frozen'] == read_json(host.private/'freeze.json'),
            'plan, evidence or acceptance hook changed before recovery')
    state = read_json(host.statefile)
    require(dict(state, fronts={}) == host.initial_state(), 'capacity changed before recovery')
    measured = measure(host.directory, partial=True)
    require(measured['recoveries'] == data.get('recoveries', {}), 'changed recovery evidence')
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
    note = getattr(host, 'clarification', None)
    if note:
        require(not measured['recoveries'] and not failed.intersection(measured['retries'])
                and failed == {note[0]} and set(accepted) == set(host.fronts) - failed
                and not data.get('blocked'), 'clarify only the sole refused front after all siblings delivered')
    require(failed == set(data['failed']), 'inconsistent failure')
    require(measured['attempts'] + len(host.fronts) - len(accepted) <= host.profile['max_sessions'],
            'recovery exceeds session budget')
    rows = [json.loads(line) for line in host.log.read_text(encoding='utf-8').splitlines()]
    reasons, recovery = {}, {}
    for fid in sorted(failed):
        events = [e for e in rows if e.get('front') == fid]
        start = max((i+1 for i,e in enumerate(events) if e['label'] == 'failed' and i < len(events)-1), default=0)
        events = events[start:]
        starts = [e['at'] for e in events if e['label'] == 'start']
        require(starts, f'{fid}: no previous launch to recover')
        events = events[max((i+1 for i,e in enumerate(events) if e['label'] == 'retry'), default=0):]
        def one(label):
            matches = [e for e in events if e['label'] == label]
            require(len(matches) == 1, f'{fid}: invalid interrupted event {label}')
            return matches[0]
        reason = one('process_exit').get('transient')
        error = one('failed')['error']
        require(error == data['failed'][fid], 'failure evidence changed')
        if reason:
            require(error == f'TransientTurn {reason}', 'interrupted turn failed validation')
        message = _last_message(host.private, fid) if reason is None and 'no explicit delivery' in error else ''
        if local_io_failure(message):
            reason = 'local_io'
        if note:
            require(reason is None and one('process_exit').get('code') == 0 and one('id').get('instance')
                    and error == f'ValueError {fid}: no explicit delivery. See private events'
                    and message.upper().startswith('BLOCKED'), 'clarification requires a recorded BLOCKED response')
            reason = 'clarification'
        else:
            require(reason in ('timeout', 'transport', 'local_io'), f'{fid}: failure is not a transient interruption')
        reasons[fid] = reason
        if fid in measured['drafts']:
            draft = measured['drafts'][fid]
            tlc_drafts.load(host, fid, draft)
            host.drafts[fid] = draft
        recovery[fid] = dict(start=starts[0], end=one('failed')['at'],
                             instance=next((e['instance'] for e in events if e['label'] == 'id'), None))
        if fid in measured['recoveries']:
            old = measured['recoveries'][fid]
            recovery[fid]['history'] = old.get('history', []) + [{k:v for k,v in old.items() if k != 'history'}]
        if note:
            recovery[fid]['clarification_sha256'] = clarification(host, note[1])
        del state['fronts'][fid]
    return state, accepted, recovery, reasons, measured


def resume(host, prepared):
    state, accepted, recovery, reasons, measured = prepared
    host.accepted = accepted
    host.recoveries = {**measured['recoveries'], **recovery}
    # Count every earlier start, not just the number of distinct retried fronts.
    host.retried = measured['attempts'] - len(accepted)
    snapshot = host.private/('before-resume.json' if not measured['recoveries']
                             else f"before-resume-{measured['attempts']}.json")
    require(not snapshot.exists(), 'recovery snapshot already exists')
    extra = {}
    if getattr(host, 'clarification', None):
        fid = host.clarification[0]
        extra['clarification_sha256'] = recovery[fid]['clarification_sha256']
        with (host.private/'clarification.md').open('xb') as out:
            out.write(host.clarification_bytes)
    store(snapshot, read_json(host.execution))
    stamp = host.emit('resume', ids=sorted(reasons), reasons=reasons, **extra)
    for row in recovery.values():
        row['resumed'] = stamp
    return state, len(accepted)
