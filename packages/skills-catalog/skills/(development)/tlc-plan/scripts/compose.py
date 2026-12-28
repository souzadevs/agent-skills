#!/usr/bin/env python3
"""Compile the planner's artifact inventory into one TLC execution graph."""
import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import sys
from collections import defaultdict
from tempfile import NamedTemporaryFile

from parallel_plan import validate, _specific


def require(condition, message):
    if not condition:
        raise ValueError(message)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def read_json(path):
    def pairs(items):
        result = {}
        for key, value in items:
            require(key not in result, f'duplicate JSON key {key}')
            result[key] = value
        return result
    return json.loads(Path(path).read_text(encoding='utf-8'), object_pairs_hook=pairs)


def store(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile('w', encoding='utf-8', dir=path.parent, delete=False) as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
        f.write('\n')
    os.replace(f.name, path)


def checked_path(name):
    require(isinstance(name, str) and bool(name), 'expected a project-relative file')
    path = PurePosixPath(name)
    require(not path.is_absolute() and path.parts and str(path) == name
            and not re.search(r'[\\:*?"<>|\x00-\x1f]', name), f'unsafe path {name!r}')
    for piece in path.parts:
        low = piece.casefold()
        require(not low.startswith(('.', '~')) and low not in
                ('node_modules', 'agents.md', 'credentials', 'id_rsa', 'id_ed25519')
                and not low.endswith(('.pem', '.key', '.p12', '.env', '.pfx', '.sqlite', '.db')),
                f'restricted path {name!r}')
    return name


def criteria(text):
    active = False
    fenced = False
    found = {}
    for line in text.splitlines():
        if line.lstrip().startswith(('~~~', chr(96) * 3)):
            fenced = not fenced
        if fenced:
            continue
        if re.match(r'^##\s+', line):
            active = bool(re.match(r'^##\s+(Criteria|User Stories)\s*$', line, re.I))
        match = re.match(r'^\s*(\d+)\.\s+(.+)$', line)
        if active and match:
            number = int(match[1])
            require(number > 0 and number not in found, 'use positive global AC numbers once per plan')
            require(re.search(r'\bSHALL\b', match[2], re.I), f'AC {number} must contain SHALL')
            found[number] = match[2]
    require(found, 'list numbered requirements in ## Criteria')
    require(list(found) == list(range(1, len(found) + 1)), 'AC numbers must be consecutive from 1')
    return found


def compile_map(inventory, ac, policy):
    require(isinstance(inventory, dict) and set(inventory) == {'contract', 'inputs', 'parts'},
            'work.json requires only contract, inputs and parts')
    capacity = policy['slots']
    require(type(capacity) is int and capacity >= 1 and _specific(policy['reason']),
            'configure slots and a concrete project allocation reason')
    contract = inventory['contract']
    require(isinstance(contract, str) and contract.strip(), 'missing shared contract')
    inputs = inventory['inputs']
    require(isinstance(inputs, list) and len({checked_path(p).casefold() for p in inputs}) == len(inputs),
            'inputs must be a list of distinct, safe source files')
    parts = inventory['parts']
    require(isinstance(parts, list) and parts, 'missing product artifacts')
    by_file, buckets = {}, defaultdict(list)
    coverage = {'build': set(), 'test': set()}
    for p in parts:
        fields = {'module', 'role', 'file', 'size', 'ac', 'job', 'split'}
        require(isinstance(p, dict) and fields <= set(p) <= fields | {'needs', 'bind', 'risk'},
                'each part needs module, role, file, size, ac, job, split and optional needs/bind')
        name = checked_path(p['file'])
        require(name.casefold() not in by_file, f'duplicate file {name}, use one owner')
        by_file[name.casefold()] = name
        role = p['role']
        require(role in ('build', 'test', 'both'), f'{name}: invalid role')
        require(p['size'] in ('tiny', 'normal', 'large'), f'{name}: invalid size')
        require(isinstance(p['module'], str) and p['module'].strip()
                and isinstance(p['job'], str) and p['job'].strip() and _specific(p['split']),
                f'{name}: specify module, job and a concrete split justification')
        numbers = p['ac']
        require(isinstance(numbers, list) and numbers
                and all(type(n) is int and n in ac for n in numbers)
                and len(numbers) == len(set(numbers)), f'{name}: unknown or duplicate AC')
        for k in coverage:
            if role in (k, 'both'):
                coverage[k].update(numbers)
        needs = p.get('needs', {})
        require(isinstance(needs, dict) and all(_specific(v) for v in needs.values()),
                f'{name}: needs maps actual consumed artifacts to specific reasons')
        require(name not in needs, f'{name}: self dependency')
        require(p.get('risk', 'standard') in ('mechanical','standard','critical'),
                f'{name}: invalid risk level')
        if 'bind' in p:
            require(_specific(p['bind']), f'{name}: bind needs a specific inseparability reason')
        if p['size'] == 'tiny' and 'bind' not in p:
            buckets[p['module'], role, tuple(sorted(needs))].append(name)
    for role, covered in coverage.items():
        require(covered == set(ac), f'uncovered {role} criteria {sorted(set(ac) - covered)}')
    # Keep separate files separate unless coupling is explicit, or tiny siblings
    # have identical prerequisites and would otherwise oversubscribe the pool.
    bundles = {}
    for children in buckets.values():
        for i, name in enumerate(children):
            if len(children) > 1 and len(parts) > capacity:
                bundles[name] = ('tiny', children[0], i // 3)
    groups = defaultdict(list)
    for p in parts:
        key = ('bound', p['bind']) if 'bind' in p else bundles.get(p['file'], ('file', p['file']))
        groups[key].append(p)
    owners, units = {}, {}
    for i, group in enumerate(groups.values(), 1):
        fid = f'F{i:03}'
        units[fid] = group
        for p in group:
            owners[p['file']] = fid
    fronts = []
    for fid, group in units.items():
        reasons = defaultdict(list)
        for p in group:
            for file, why in p.get('needs', {}).items():
                require(file in owners, f'{p["file"]}: producer missing for {file}')
                require(owners[file] != fid, f'{file}: internal handoff cannot gate its owner')
                reasons[owners[file]].append(f'{file} {why}')
        reasons = {k: ' '.join(v) for k, v in reasons.items()}
        details = ' '.join(dict.fromkeys(x for p in group for x in [p['split'], p.get('bind', '')] if x))
        jobs = [f'{p["file"]} ({p["role"]}, AC {p["ac"]}) {p["job"]}' for p in group]
        fronts.append(dict(id=fid, module=', '.join(dict.fromkeys(p['module'] for p in group)),
                           writes=[p['file'] for p in group], depends_on=list(reasons),
                           why=' '.join(reasons.values()) or (details if len(units) == 1 else ''),
                           dependency_evidence=reasons, split=details, deliverable='\n'.join(jobs),
                           contract=contract, criteria=sorted({n for p in group for n in p['ac']}),
                           roles=sorted({p['role'] for p in group})))
    if 'models' in policy:
        models = policy['models']
        levels = ('mechanical','standard','critical')
        require(isinstance(models, dict) and set(models) == set(levels), 'configure all three model tiers')
        for values in models.values():
            require(isinstance(values, dict) and set(values) == {'model','effort'}
                    and re.fullmatch('[a-zA-Z0-9][a-zA-Z0-9._-]+', values['model'])
                    and values['effort'] in ('low','medium','high'), 'invalid model or effort')
        for f in fronts:
            group = units[f['id']]
            tier = max(levels.index(p.get('risk', 'standard')) for p in group)
            if f['depends_on'] or any(p['size'] == 'large' for p in group):
                tier = max(1, tier)
            f['risk'] = levels[tier]
            f['route'] = dict(models[f['risk']])
    plan = dict(version='tlc-auto-1', capacity=capacity, capacity_reason=policy['reason'],
                criteria=sorted(ac), inputs=inputs, fronts=fronts)
    errors = validate(plan)
    require(not errors, ' / '.join(errors))
    # Longest downstream chain first. An estimate affects priority only.
    rank = {}
    for _ in range(len(fronts)):
        for f in fronts[::-1]:
            children = [g['id'] for g in fronts if f['id'] in g['depends_on']]
            if f['id'] not in rank and all(c in rank for c in children):
                rank[f['id']] = max([rank[c] for c in children] or [0]) + max(
                    {'tiny': 1, 'normal': 2, 'large': 4}[p['size']] for p in units[f['id']])
        if len(rank) == len(fronts):
            break
    # Mix implementation and proof authors at a given rank. A plan with six
    # independent test artifacts must not serialize all code behind all tests.
    ordered = []
    for score in sorted(set(rank.values()), reverse=True):
        pending = [f for f in fronts if rank[f['id']] == score]
        wanted = 'build'
        while pending:
            previous = ordered[-1]['module'] if ordered and wanted == 'test' else None
            choice = min(pending, key=lambda f: (wanted not in f['roles'],
                                                  f['module'] != previous, f['id']))
            ordered.append(choice)
            pending.remove(choice)
            wanted = 'test' if wanted == 'build' else 'build'
    plan['fronts'] = ordered
    return plan


def compile_dir(directory):
    directory = Path(directory).resolve()
    policy = read_json(directory.parent.parent.parent / '.tlc.json')
    raw = (directory / 'plan.md').read_text(encoding='utf-8')
    ac = criteria(raw)
    inv = read_json(directory / 'work.json')
    plan = compile_map(inv, ac, policy)
    plan['source'] = digest(json.dumps([ac, inv, policy], ensure_ascii=False, sort_keys=True).encode())
    return plan


def verify(directory, plan):
    directory = Path(directory).resolve()
    if (directory / 'work.json').is_file() or (isinstance(plan, dict) and plan.get('version') == 'tlc-auto-1') or (
            (directory.parent.parent.parent / '.tlc.json').is_file() and (directory / 'plan.md').is_file()):
        try:
            require(compile_dir(directory) == plan, 'plan, policy or inventory changed. Recompose and review')
        except (KeyError, TypeError, ValueError, OSError, AttributeError) as e:
            return ['TLC composition: ' + str(e)]
    return []


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('feature', type=Path)
    parser.add_argument('--check', action='store_true')
    a = parser.parse_args()
    try:
        plan = compile_dir(a.feature)
        target = a.feature / 'parallel.json'
        if a.check:
            require(read_json(target) == plan, 'stale parallel.json')
        else:
            require(not (a.feature / 'execution.json').exists(), 'archive prior execution before replanning')
            store(target, plan)
        print(f"{len(plan['criteria'])} criteria, {len(plan['fronts'])} owners, "
              f"{sum(not f['depends_on'] for f in plan['fronts'])} initially ready, {plan['capacity']} slots")
    except (KeyError, ValueError, TypeError, OSError, AttributeError) as e:
        sys.exit(f'compose: {e}')


if __name__ == '__main__':
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8', errors='replace')
    main()
