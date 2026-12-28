"""Checks specific to installed TLC Auto projects. No commands are executed."""
from pathlib import Path
import json
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'tlc-plan/scripts'))
from compose import read_json, digest, require, verify, checked_path


def mapped(directory, plan):
    issues = verify(directory, plan)
    if issues or plan.get('version') != 'tlc-auto-1':
        return issues
    try:
        from validate_checks import parse_checks, strip_fences
        lines = (directory / 'checks.md').read_text(encoding='utf-8').splitlines()
        checks, duplicates = parse_checks(strip_fences(lines))
        require(not duplicates, 'duplicate check IDs')
        covered = set()
        for cid, check in checks.items():
            ids = {int(n) for n in re.findall(r'\bAC\s*(\d+)\b', check['claim'], re.I)}
            require(ids and ids <= set(plan['criteria']), f'{cid}: reference valid AC numbers in the claim')
            require(check['proofs'], f'{cid}: missing proof')
            covered.update(ids)
        require(covered == set(plan['criteria']), f'missing check for AC {sorted(set(plan["criteria"])-covered)}')
        return []
    except (ValueError, OSError, TypeError, KeyError) as exc:
        return [str(exc)]


def frozen(directory):
    """Freeze approval and all numbered check claims/proofs, ignoring progress metadata."""
    from validate_checks import parse_checks, strip_fences
    lines = (directory / 'checks.md').read_text(encoding='utf-8').splitlines()
    checks, _ = parse_checks(strip_fences(lines))
    claims = {k: [v['claim'], v['proofs']] for k, v in checks.items()}
    commands = [line.strip() for line in lines if re.match(r'^\**(Run\s+\S+|Build)\**\s*:', line.strip(), re.I)]
    approved = [line for line in (directory / 'plan.md').read_text(encoding='utf-8').splitlines()
                if line.strip().lower().startswith(('**approved**:', '**request**:'))]
    require(len(approved) == 1, 'expected a recorded request or a legacy plan marker')
    return dict(claims=claims, commands=commands, approval=approved[0],
                graph=digest((directory / 'parallel.json').read_bytes()))


def honest_review(text, ids):
    """A global PASS cannot contradict a failed or missing individual judgment."""
    from validate_verification import find_tables, strip_fences, _section
    body = strip_fences(text)
    require(re.findall(r'^\*\*Verdict\*\*\s*:\s*(\w+)', '\n'.join(body), re.M) == ['PASS'],
            'expected one explicit independent PASS')
    require('self-verified' not in text.casefold(), 'an independent review is required')
    judged = set()
    for header, rows in find_tables(_section(body, 'Checks')):
        if not {'check','holds','test'} <= set(header):
            continue
        for row in rows:
            require(len(row) >= len(header), 'incomplete review row')
            cid = row[header.index('check')].strip('*' + chr(96) + ' ')
            require(cid not in judged, 'duplicate review row')
            require(re.match(r'^yes\b', row[header.index('holds')].lower()), f'{cid}: review did not confirm the proof')
            require(row[header.index('test')].strip() not in ('', '-'), 'missing test reference')
            judged.add(cid)
    require(judged == set(ids), 'review must judge every original and appended check')


def verify_receipts(directory, root, plan, data):
    """Bind CLI evidence to accepted files and the checked graph. Corrections require a tracked integration."""
    if plan.get('version') != 'tlc-auto-1':
        return []
    try:
        require(data.get('engine') == 'tlc-auto-1', 'missing automatic execution record')
        from measure import measure
        measured = measure(directory)
        require(data.get('recoveries', {}) == measured['recoveries'], 'recovery evidence changed')
        policy = read_json(root / '.tlc.json')
        require(measured['attempts'] <= policy['max_sessions'], 'session ceiling exceeded')
        require(not data.get('failed') and not data.get('blocked'), 'failed or blocked deliveries remain')
        for review in data.get('reviews', []):
            report = directory/'verification.md'
            honest_review(report.read_text(encoding='utf-8'), frozen(directory)['claims'])
            require(review['evidence'] == report.relative_to(root).as_posix()
                    and review['sha256'] == digest(report.read_bytes()), 'review was replaced or modified')
        current, before = frozen(directory), data['frozen']
        for k in ('approval', 'graph'):
            require(current[k] == before[k], f'{k} changed after dispatch')
        require(set(before['commands']) <= set(current['commands']), 'proof commands changed')
        require(all(current['claims'].get(k) == v for k, v in before['claims'].items()),
                'existing claims or proof selectors changed')
        owners = {f['id']: f for f in plan['fronts']}
        require(len(data['runs']) == len(owners), 'expected one accepted receipt per front')
        for run in data['runs']:
            fid = run['front']
            path = directory / 'receipts' / (fid + '.json')
            require(fid in owners and not path.is_symlink() and path.resolve().parent == directory / 'receipts',
                    'invalid receipt path')
            require(run['evidence'] == path.relative_to(root).as_posix(), f'{fid}: wrong receipt path')
            receipt = read_json(path)
            require(receipt == run and run['accepted'] is True and run['exit_code'] == 0
                    and run['source'] == 'codex-exec' and run['measurement'] == 'observer'
                    and run['turn'] == 'completed' and run['graph'] == before['graph'],
                    f'{fid}: inconsistent CLI receipt')
            require(set(run['files']) == set(owners[fid]['writes']), f'{fid}: output list differs from plan')
            require(all(re.fullmatch('[0-9a-f]{64}', v) for v in run['files'].values()), 'bad file hash')
        require('integrated_files' in data, 'missing integrated artifact hashes')
        expected = {name for f in plan['fronts'] for name in f['writes']}
        require(set(data['integrated_files']) == expected, 'missing integrated files')
        for name, h in data['integrated_files'].items():
            path = root / checked_path(name)
            require(path.resolve() == path and digest(path.read_bytes()) == h, f'{name}: review updated integration')
        return []
    except (KeyError, TypeError, ValueError, OSError, AttributeError) as exc:
        return [f'automatic evidence: {exc}']
