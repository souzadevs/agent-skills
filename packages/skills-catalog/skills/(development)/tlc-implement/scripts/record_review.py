#!/usr/bin/env python3
"""Attach one real verifier's report. Refuse failed, incomplete or stale reviews."""
import argparse
from pathlib import Path
import re
import sys

from autogate import digest, read_json, require, verify_receipts
from compose import store
from parallel_run import validate
from validate_verification import _git_head, _check_with_proofs, strip_fences


def attach(root, directory, source, instance, start, end):
    require(directory.resolve().parent == root/'.specs/features', 'feature outside repository')
    data = read_json(directory/'execution.json')
    plan = read_json(directory/'parallel.json')
    path = directory/'verification.md'
    require(path.resolve() == path, 'linked review report')
    text = path.read_text(encoding='utf-8')
    require(re.search(r'^\*\*Verdict\*\*\s*:\s*PASS\s*$', text, re.M), 'independent review not green')
    current = _git_head(str(root))
    require(current and current in text, 'review must identify the integrated Git revision')
    issues = _check_with_proofs(str(directory), directory.name, strip_fences(text),
                                strip_fences((directory/'checks.md').read_text(encoding='utf-8')))[0]
    require(not issues, ' / '.join(issues))
    require(not data.get('reviews'), 'review already attached. Archive it before a new integration')
    data['reviews'] = [dict(instance=instance, source=source, start=start, end=end, revision=current,
        delivery='Reviewed integrated behavior, checks and independent examples at ' + current,
        measurement='worker-reported', evidence=path.relative_to(root).as_posix(),
        sha256=digest(path.read_bytes()))]
    issues = validate(plan, data, root, True) + verify_receipts(directory, root, plan, data)
    require(not issues, ' / '.join(issues))
    store(directory/'execution.json', data)


if __name__ == '__main__':
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8', errors='replace')
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('feature')
    p.add_argument('--source', required=True, choices=['codex-exec','subagent'])
    for key in ['instance','start','end']:
        p.add_argument('--'+key, required=True)
    a = p.parse_args()
    try:
        root = Path.cwd().resolve()
        attach(root, root/'.specs/features'/a.feature, a.source, a.instance, a.start, a.end)
        print('Review receipt attached. Run validate_verification.py for the final decision.')
    except (ValueError, TypeError, OSError, KeyError) as exc:
        sys.exit(f'review: {exc}')
