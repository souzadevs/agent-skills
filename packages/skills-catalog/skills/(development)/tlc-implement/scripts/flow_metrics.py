"""Plan-level timing observations for the local TLC coordinator."""
from contextlib import contextmanager
from datetime import datetime
import json
import os
from pathlib import Path
import re
import threading

from autogate import require
from tlc_import import _file, _lock
from tlc_session import now

STAGES = ('authorship', 'prepare', 'unit', 'tests', 'proofs', 'review', 'visual',
          'correction', 'land', 'technical', 'integration')
EVENTS = ('queued', 'started', 'passed', 'failed', 'stale')
_writers = threading.Lock()


def _check_plan(plan):
    require(isinstance(plan, str) and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]*', plan),
            'invalid timing plan')


def _check(plan, stage, event, revision, at):
    _check_plan(plan)
    require(stage in STAGES and event in EVENTS, 'invalid timing event')
    require(revision is None or isinstance(revision, str) and re.fullmatch('[a-f0-9]{40}', revision),
            'invalid timing revision')
    require(isinstance(at, str) and re.fullmatch(
        r'\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,6})?(?:Z|[+-]\d\d:[0-5]\d)', at, re.ASCII),
        'expected timing timestamp with UTC offset')
    datetime.fromisoformat(at)


@contextmanager
def _journal(root):
    git = Path(root).absolute()/'.git'
    require(git.is_dir() and git.resolve() == git, 'expected ordinary coordinator checkout')
    with _writers, _lock(_file(git, 'tlc-timing.lock')):
        yield _file(git, 'tlc-timing.jsonl')


def note(root, plan, stage, event, revision=None, *, at=None):
    """Write only typed observations. Never include command output or paths."""
    row = dict(plan=plan, stage=stage, event=event, revision=revision, at=now() if at is None else at)
    _check(**row)
    with _journal(root) as path:
        flags = os.O_RDWR | os.O_CREAT | os.O_APPEND | getattr(os, 'O_NOFOLLOW', 0)
        with os.fdopen(os.open(path, flags, 0o600), 'a+b') as log:
            require(os.fstat(log.fileno()).st_nlink == 1, 'linked timing log')
            # Keep a torn final record for diagnosis, isolated from this append.
            if log.seek(0, os.SEEK_END):
                log.seek(-1, os.SEEK_END)
                if log.read(1) != b'\n':
                    log.write(b'\n')
            log.write(json.dumps(row).encode('utf-8') + b'\n')
    return row


def _seconds(start, end):
    if start is not None:
        span = datetime.fromisoformat(end) - datetime.fromisoformat(start)
        if span.total_seconds() >= 0:
            return span.total_seconds()
    return None


def summary(root, plan=None):
    """Pair events by plan, stage and revision in append order, retaining incomplete attempts."""
    if plan is not None:
        _check_plan(plan)
    with _journal(root) as path:
        lines = path.read_bytes().splitlines() if path.exists() else []
    plans, pending, ignored = {}, {}, 0
    for line in lines:
        try:
            row = json.loads(line)
            _check(**row)
        except (ValueError, TypeError, RecursionError):
            ignored += 1
            pending.clear()  # No safe pairing across an unknown event.
            continue
        name, stage, revision = key = row['plan'], row['stage'], row['revision']
        if plan is not None and name != plan:
            continue
        event, at = row['event'], row['at']
        attempt = pending.pop(key, None)
        if attempt is None or event == 'queued' or event == 'started' and attempt['started_at']:
            attempt = dict(stage=stage, revision=revision, queued_at=None, started_at=None,
                           stopped_at=None, wait_s=None, run_s=None)
            plans.setdefault(name, []).append(attempt)
        attempt['event'] = event
        if event == 'queued':
            attempt['queued_at'] = at
            pending[key] = attempt
        elif event == 'started':
            attempt.update(started_at=at, wait_s=_seconds(attempt['queued_at'], at))
            pending[key] = attempt
        else:
            attempt.update(stopped_at=at, run_s=_seconds(attempt['started_at'], at))
    return dict(plans=plans, ignored_lines=ignored)
