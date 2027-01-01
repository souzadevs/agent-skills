"""One coordinator's FIFO author reservations, shared by its active checkouts."""
from contextlib import contextmanager
from datetime import datetime
import re
from threading import Condition

from autogate import require
from tlc_session import now


class AuthorSlots:
    def __init__(self, limit):
        require(type(limit) is int and limit > 0, 'invalid shared author limit')
        self.limit = limit
        self.changed = Condition()
        self.held = {}
        self.waiting = []
        self.pending = {}

    def free(self):
        with self.changed:
            return self.limit - len(self.held)

    @contextmanager
    def member(self, name):
        with self.changed:
            require(name not in self.pending, 'duplicate plan in author pool')
            self.pending[name] = [[stamp, owner, fid, 'reserve']
                                  for (owner, fid), stamp in self.held.items()]
        try:
            yield
        finally:
            # The executor drains first, even on a submit or journal error.
            with self.changed:
                del self.pending[name]
                if name in self.waiting:
                    self.waiting.remove(name)
                for owner, fid in list(self.held):
                    if owner == name:
                        self.release(name, fid, now())
                self.changed.notify_all()

    def evidence(self, name):
        changes = self.pending[name]
        self.pending[name] = []
        return dict(limit=self.limit, changes=changes)

    def record(self, name, fid, at, action):
        for other, changes in self.pending.items():
            if other != name:
                changes.append([at, name, fid, action])

    def release(self, name, fid, at):
        del self.held[name, fid]
        self.record(name, fid, at, 'release')
        self.changed.notify_all()

    def supply(self, name, demand):
        # Called under changed, through logging and booking. Give an earlier
        # waiter first access to newly free slots, then offer the remainder.
        if demand:
            if name not in self.waiting:
                self.waiting.append(name)
            self.changed.wait_for(lambda: not self.free() or self.waiting[0] == name)
        return self.free()

    def book(self, name, ids, at, demand):
        for fid in ids:
            self.held[name, fid] = at
            self.record(name, fid, at, 'reserve')
        if ids:
            self.waiting.remove(name)
            if len(ids) < demand:
                self.waiting.append(name)
            self.changed.notify_all()

    def wake(self, future):
        with self.changed:
            self.changed.notify_all()

    def wait(self, name, active):
        with self.changed:
            self.changed.wait_for(lambda: any(f.done() for f in active) or
                                  (self.free() and self.waiting and self.waiting[0] == name))
            return [f for f in active if f.done()]


def available(state, limit, occupied):
    """Transient measured supply. Preserve the approved plan and persisted state."""
    pools = dict(state['pools'])
    pool = pools['codex-exec']
    pools['codex-exec'] = dict(pool, capacity=limit, occupied=occupied)
    return dict(state, pools=pools)


class Replay:
    """Reconstruct foreign reservations between local admissions and releases."""
    def __init__(self, name, ceiling):
        self.name, self.ceiling = name, ceiling
        self.intervals = []
        self.reset()

    def reset(self):
        self.foreign = set()
        self.previous = self.limit = None

    def advance(self, stamp):
        if self.previous is not None:
            require(self.previous <= stamp, 'out of order shared reservation')
            if self.previous < stamp:
                self.intervals.append((self.previous, stamp, self.effective()))
        self.previous = stamp

    def effective(self):
        return min(self.ceiling, self.limit - len(self.foreign)) if self.limit else self.ceiling

    def observe(self, event, running, stamp):
        shared = event.get('shared')
        if self.previous is None:
            self.limit = shared['limit'] if shared is not None else None
        if shared is not None:
            require(type(shared['limit']) is int and shared['limit'] == self.limit and self.limit > 0
                    and isinstance(shared['changes'], list), 'invalid shared author limit')
            for at, owner, fid, action in shared['changes']:
                t = datetime.fromisoformat(at)
                require(t.utcoffset() is not None and t.timestamp() <= stamp and owner != self.name
                        and re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]*', owner)
                        and re.fullmatch(r'F[0-9]+', fid), 'invalid shared reservation')
                if self.previous is not None:
                    self.advance(t.timestamp())
                key = owner, fid
                if action == 'reserve':
                    require(key not in self.foreign, 'duplicate shared reservation')
                    self.foreign.add(key)
                else:
                    require(action == 'release' and key in self.foreign, 'unknown shared release')
                    self.foreign.remove(key)
                require(running <= self.effective(), 'shared author limit exceeded')
        else:
            require(self.limit is None, 'missing shared author evidence')
        self.advance(stamp)
        return self.effective()
