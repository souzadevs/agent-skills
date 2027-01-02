"""Portable, recoverable worker imports for one cooperating coordinator.

Existing replacements have a final check/replace race with uncooperative editors.
The transaction is recoverable, not atomic across all destination files.
"""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import secrets
import stat

from autogate import checked_path, digest, read_json, require


def _file(root, name):
    path = root / checked_path(name)
    require(path.resolve() == path, f'moved linked path {name}')
    if path.exists():
        info = path.stat()
        require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1,
                f'moved unsupported file {name}')
    return path


def _content(root, name):
    path = _file(root, name)
    try:
        return path.read_bytes()
    except FileNotFoundError:
        return None
    except NotADirectoryError as exc:
        raise ValueError(f'moved parent directory {name}') from exc


def _hash(blob):
    return None if blob is None else digest(blob)


def _sync(directory):
    # Windows does not offer directory fsync through Python's portable file API.
    if os.name == 'nt':
        return
    fd = os.open(directory, os.O_RDONLY | getattr(os, 'O_DIRECTORY', 0))
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _temporary(path, token):
    suffix = digest(str(path).encode('utf-8'))[:20]
    return path.parent / f'.tlc-import-{token}-{suffix}'


def _recover(path, token):
    """Remove only transaction-owned staging names, including interrupted links."""
    temp = _temporary(path, token)
    if not temp.exists() and not temp.is_symlink():
        return
    require(not temp.is_symlink() and temp.is_file(), 'moved import temporary')
    require(path.resolve() == path, 'moved import destination')
    if path.exists() and os.path.samefile(temp, path):
        require(temp.stat().st_nlink == 2, 'moved import temporary links')
    else:
        require(temp.stat().st_nlink == 1, 'moved import temporary links')
    temp.unlink()
    _sync(temp.parent)


@contextmanager
def _lock(path):
    require(not path.is_symlink(), 'moved import lock')
    fd = os.open(path, os.O_CREAT | os.O_RDWR | getattr(os, 'O_NOFOLLOW', 0), 0o600)
    with os.fdopen(fd, 'r+b') as guard:
        require(os.fstat(guard.fileno()).st_nlink == 1, 'moved import lock')
        if os.name == 'nt':
            import msvcrt
            # Windows can lock beyond EOF. Writing a sentinel before locking
            # races the first owner when several processes create the lock.
            guard.seek(0)
            msvcrt.locking(guard.fileno(), msvcrt.LK_LOCK, 1)
            try:
                yield
            finally:
                guard.seek(0)
                msvcrt.locking(guard.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            fcntl.flock(guard.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(guard.fileno(), fcntl.LOCK_UN)


def _publish(path, blob, mode=0o600, replace=False, before=None, token=None):
    """Atomically publish complete bytes, using exclusive links for new files.

    The journal owns the staging name, allowing recovery if the process stops
    between link creation and staging-name removal. Unsupported filesystems fail
    closed instead of falling back to a clobbering rename.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = _temporary(path, token)
    with temporary.open('xb') as stream:
        stream.write(blob)
        stream.flush()
        os.chmod(temporary, mode)
        os.fsync(stream.fileno())
    try:
        if before is not None:
            before()
        if replace:
            os.replace(temporary, path)
        else:
            os.link(temporary, path)
        _sync(path.parent)
    finally:
        if temporary.exists():
            temporary.unlink()
            _sync(path.parent)


def import_files(root: Path, private: Path, base: dict, blobs: dict[str, bytes]):
    """Validate all frozen paths, back up originals, and resumably import bytes.

    Keep private/import-journal.json and import-backup. Identical retries resume;
    already-correct outputs are accepted. Uses stdlib POSIX/Windows advisory locks
    and requires filesystem hard-link support. Windows directory fsync is omitted.
    """
    root, private = Path(root).absolute(), Path(private).absolute()
    require(root.resolve() == root and root.is_dir(), 'moved project root')
    require(private.resolve() == private, 'moved private directory')
    require(isinstance(base, dict) and isinstance(blobs, dict) and set(blobs) <= set(base),
            'outputs must belong to the original base')
    for name, value in base.items():
        checked_path(name)
        require(value is None or isinstance(value, str) and re.fullmatch('[0-9a-f]{64}', value),
                f'invalid base digest {name}')
    require(len({n.casefold() for n in base}) == len(base), 'duplicate base paths')
    require(all(isinstance(b, bytes) for b in blobs.values()), 'outputs must be bytes')
    outputs = {name: digest(blob) for name, blob in blobs.items()}

    def check():
        current = {}
        for name, expected in base.items():
            actual = _hash(_content(root, name))
            require(actual == expected or name in outputs and actual == outputs[name],
                    f'moved project file {name}')
            current[name] = actual
        return current

    private.mkdir(parents=True, exist_ok=True)
    require(private.is_dir() and private.resolve() == private, 'moved private directory')
    with _lock(private/'import.lock'):
        journal = private/'import-journal.json'
        backup = private/'import-backup'
        require(not journal.is_symlink(), 'moved import journal')
        require(backup.resolve() == backup, 'moved backup directory')
        identity = dict(version=2, root=str(root), base=base, outputs=outputs)
        if journal.exists():
            require(journal.is_file(), 'moved import journal')
            record = read_json(journal)
            require(isinstance(record, dict) and all(record.get(k) == v for k, v in identity.items()),
                    'moved import transaction')
            token, originals = record.get('token'), record.get('originals')
            require(isinstance(token, str) and re.fullmatch('[0-9a-f]{32}', token),
                    'moved import journal token')
            require(isinstance(originals, list) and all(isinstance(n, str) for n in originals)
                    and len(set(originals)) == len(originals)
                    and all(n in outputs and base[n] is not None for n in originals),
                    'moved import journal originals')
            _recover(journal, token)
            require(journal.stat().st_nlink == 1, 'moved import journal links')
            for name in outputs:
                _recover(root/name, token)
            for name in originals:
                _recover(backup/name, token)
            current = check()
        else:
            current = check()  # Integral preflight precedes journal/backups/project writes.
            originals = [n for n in sorted(outputs) if base[n] is not None and current[n] != outputs[n]]
            token = secrets.token_hex(16)
            record = dict(identity, originals=originals, token=token)
            _publish(journal, (json.dumps(record, sort_keys=True, ensure_ascii=False) + '\n').encode('utf-8'),
                     token=token)
        for name in originals:
            saved = _content(backup, name)
            if saved is None:
                old = _content(root, name)
                require(_hash(old) == base[name], f'moved original before backup {name}')
                _publish(_file(backup, name), old, token=token)
            else:
                require(digest(saved) == base[name], f'moved backup {name}')
        check()
        for name in sorted(blobs):
            current = check()
            if current[name] == outputs[name]:
                continue
            path = _file(root, name)
            mode = stat.S_IMODE(path.stat().st_mode) if current[name] is not None else 0o644
            def before():
                check()
                require(_hash(_content(root, name)) == base[name], f'moved before import {name}')
            try:
                _publish(path, blobs[name], mode, replace=base[name] is not None, before=before, token=token)
            except FileExistsError as exc:
                raise ValueError(f'moved new output {name}') from exc
        final = check()
        require(all(final[name] == expected for name, expected in outputs.items()),
                'moved output during import')
