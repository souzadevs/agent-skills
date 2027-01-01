"""Private, unaccepted work. Restore only an author's own outputs on the frozen base."""
import re

from autogate import digest, require
from tlc_session import safe, snapshot, write_new


def save(host, fid, meta, src, base):
    # Keep failed attempts outside the checkout and outside staged deliveries.
    current = snapshot(src)
    changed = {name for name in current.keys() | base.keys() if current.get(name) != base.get(name)}
    require(changed <= set(host.fronts[fid]['writes']), 'out-of-scope edit in interrupted attempt')
    files = {}
    for name in sorted(changed & current.keys()):
        blob = safe(src, name).read_bytes()
        require(digest(blob) == current[name], 'draft changed while saving')
        write_new(meta/'draft', name, blob)
        files[name] = current[name]
    if files:
        row = dict(attempt=meta.name, files=files)
        host.emit('draft', front=fid, **row)
        host.drafts[fid] = row
    elif fid in host.drafts:
        # The author reverted all draft edits. Keep the archive but never resurrect it.
        host.emit('draft', front=fid, attempt=meta.name, files={})
        del host.drafts[fid]


def load(host, fid, row):
    require(re.fullmatch(re.escape(fid) + r'-[0-9]+(?:-resumed)?(?:-retry[0-9]*)?', row['attempt'])
            and row['files'] and set(row['files']) <= set(host.fronts[fid]['writes']),
            'invalid draft scope')
    folder = host.private/row['attempt']/'draft'
    require(folder.resolve() == folder and snapshot(folder) == row['files'], 'changed draft')
    blobs = {}
    for name, expected in row['files'].items():
        blob = safe(folder, name).read_bytes()
        require(digest(blob) == expected, 'changed draft content')
        blobs[name] = blob
    return blobs


def restore(host, fid, src):
    if fid not in host.drafts:
        return ''
    for name, blob in load(host, fid, host.drafts[fid]).items():
        path = safe(src, name)
        if path.exists():
            path.write_bytes(blob)
        else:
            write_new(src, name, blob)
    return ('\nThis is a continuation. Your own unverified draft files are present. '
            'Inspect, complete and check them under the original contract. '
            'Do not treat a draft as an accepted delivery.\n')
