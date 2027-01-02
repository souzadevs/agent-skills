"""Private final-proof history for a single coordinator. Never an acceptance record.

One sample per revision, one outcome per distinct Run command. Preserve the first
complete observation, including failures. Do not let retries train on themselves.
"""
from pathlib import Path
import re
import shutil
import subprocess

from autogate import digest, read_json, require
from compose import store
from predictive_model import evaluate, predict
from tlc_import import _file, _lock


LIMIT = 256


def _hex(value, size=64):
    return isinstance(value, str) and re.fullmatch('[0-9a-f]{%d}' % size, value)


def _path(pivot):
    folder = pivot/'.git'
    require(folder.is_absolute() and folder.is_dir() and folder.resolve() == folder,
            'expected ordinary coordinator checkout')
    return _file(folder, 'tlc-predictive.json')


def _load(pivot):
    path = _path(pivot)
    rows = read_json(path) if path.exists() else []
    require(isinstance(rows, list) and len(rows) <= LIMIT, 'invalid predictive history')
    seen = set()
    for row in rows:
        require(isinstance(row, dict) and set(row) == {'revision', 'changed', 'results'}
                and _hex(row['revision'], 40) and row['revision'] not in seen
                and isinstance(row['changed'], list) and all(_hex(k) for k in row['changed'])
                and isinstance(row['results'], dict) and row['results']
                and all(_hex(k) and type(v) is bool for k, v in row['results'].items()),
                'invalid predictive observation')
        seen.add(row['revision'])
    return rows


def report(pivot):
    """Walk-forward performance of the model, not production latency or acceptance."""
    return evaluate(_load(pivot))


def _git(root, *args):
    git = shutil.which('git')
    require(git, 'Git is required for prediction')
    try:
        proc = subprocess.run([git, '--no-replace-objects', *args], cwd=root,
                              capture_output=True, timeout=30)
    except subprocess.TimeoutExpired:
        raise ValueError('Git timed out while reading the candidate') from None
    require(proc.returncode == 0, 'cannot read predictive candidate')
    return proc.stdout


def _current(root, sha):
    require(_git(root, 'rev-parse', '--verify', 'HEAD').strip() == sha.encode('ascii')
            and not _git(root, 'status', '--porcelain', '--', '.', ':(exclude).specs/**'),
            'prediction requires a clean candidate at the requested revision')


class _Session:
    def __init__(self, context, root, pivot, sha, changed, names, ids, plan):
        self.context, self.root, self.pivot = context, root, pivot
        self.sha, self.changed = sha, changed
        self.names, self.ids, self.cold = names, ids, plan['cold']
        self.selected = set(plan['selected'])
        self.priority = {name for name, key in ids.items() if key in self.selected}

    def finish(self, passed):
        """Observe exit status AND required proof markers for every Run, after completion."""
        require(isinstance(passed, dict) and passed.keys() == self.names
                and all(type(v) is bool for v in passed.values()), 'incomplete Run outcomes')
        _current(self.root, self.sha)
        # Aliases share an invocation. Any missing marker fails the whole command.
        outcomes = {}
        for name, key in self.ids.items():
            outcomes[key] = outcomes.get(key, True) and passed[name]
        failed = {key for key, ok in outcomes.items() if not ok}
        summary = _file(self.context.parent, 'predictive-result.json')
        # Each plan runs check_proofs in a separate process. Atomic replacement
        # alone loses updates when two writers start from the same history.
        with _lock(_file(_path(self.pivot).parent, 'tlc-predictive.lock')):
            rows = _load(self.pivot)
            duplicate = any(row['revision'] == self.sha for row in rows)
            if outcomes and not duplicate:
                rows.append(dict(revision=self.sha, changed=self.changed, results=outcomes))
                store(_path(self.pivot), rows[-LIMIT:])
        store(summary, dict(revision=self.sha, cold=self.cold, duplicate=duplicate,
                            tests=len(outcomes), selected=len(self.selected), failed=len(failed),
                            missed=len(failed - self.selected)))


def start(context, root, runs, used_runs, checks, build):
    """Use command identity across plans. Proof checks are evaluated by check_proofs."""
    require(context.is_absolute() and context.is_file() and context.resolve() == context
            and context.stat().st_nlink == 1, 'invalid prediction context path')
    cfg = read_json(context)
    require(isinstance(cfg, dict) and set(cfg) == {'pivot', 'base', 'sha', 'critical'}
            and isinstance(cfg['pivot'], str) and _hex(cfg['base'], 40) and _hex(cfg['sha'], 40)
            and isinstance(cfg['critical'], list)
            and all(isinstance(k, str) and k in used_runs for k in cfg['critical']),
            'invalid prediction context')
    pivot, sha, base = Path(cfg['pivot']), cfg['sha'], cfg['base']
    rows = _load(pivot)
    _current(root, sha)
    _git(root, 'merge-base', '--is-ancestor', base, sha)
    paths = _git(root, 'diff', '--no-renames', '--no-ext-diff', '--name-only', '-z', base, sha)
    changed = sorted({digest(path) for path in paths.split(b'\0') if path})
    # Build always runs in its own mandatory phase, never as a predicted group.
    ids = {name: digest(runs[name].encode('utf-8')) for name in used_runs if runs[name] not in build}
    critical = {ids[k] for k in cfg['critical'] if k in ids}
    for i, row in enumerate(rows):
        if row['revision'] == sha:
            rows = rows[:i]
            break
    plan = predict(rows, changed, set(ids.values()), critical)
    return _Session(context, root, pivot, sha, changed, set(used_runs), ids, plan)
