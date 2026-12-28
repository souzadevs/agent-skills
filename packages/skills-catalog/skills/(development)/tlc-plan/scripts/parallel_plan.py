#!/usr/bin/env python3
"""Parallel flow customization, 2026-12-28. Original TLC licensing retained.
Validate the companion scheduling contract. Standard library only.
"""
import json
import posixpath
import re


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def _specific(value):
    if not _text(value):
        return False
    normalized = re.sub(r'[^a-z0-9 ]', '', value.lower()).strip()
    generic = ('same module', 'one feature', 'same feature', 'single module',
               'one module', 'in order', 'sequential', 'depends on code', 'after code',
               'convenience', 'same file', 'one task', 'atomic', 'not applicable')
    return len(normalized.split()) >= 6 and not any(
        re.search(r'\b' + re.escape(phrase) + r'\b', normalized) for phrase in generic)


def _resource(value):
    if not _text(value):
        return None
    if value.startswith('@'):
        return value if re.fullmatch(r'@[A-Za-z0-9_.-]+', value) else None
    if '\\' in value or value.startswith('/') or ':' in value:
        return None
    parts = value.rstrip('/').split('/')
    if any(x in ('', '.', '..') for x in parts):
        return None
    return posixpath.normpath(value)


def _overlap(a, b):
    if a.startswith('@') or b.startswith('@'):
        return a == b
    return a == b or a.startswith(b + '/') or b.startswith(a + '/')


def validate(data):
    """Return errors for any JSON-compatible value, never raise on malformed input.

    Structural checks cannot establish whether prose describes a real dependency.
    Approval and independent review must assess that evidence.
    """
    if not isinstance(data, dict):
        return ['parallel.json must contain an object']
    errors = []
    capacity = data.get('capacity')
    if type(capacity) is not int or capacity < 1:
        errors.append('capacity must be a positive integer')
    fronts = data.get('fronts')
    if not isinstance(fronts, list) or not fronts:
        return errors + ['fronts must contain at least one front']
    ids, graph, resources = set(), {}, []
    for index, front in enumerate(fronts):
        label = 'front ' + str(index + 1)
        if not isinstance(front, dict):
            errors.append(label + ' must be an object')
            continue
        fid = front.get('id')
        if not isinstance(fid, str) or not re.fullmatch(r'[A-Za-z][A-Za-z0-9_-]*', fid):
            errors.append(label + ' has an invalid id')
            fid = label
        if fid in ids:
            errors.append(fid + ' has a duplicate id')
        ids.add(fid)
        for field in ('deliverable', 'contract', 'module', 'split'):
            if not _text(front.get(field)):
                errors.append(fid + ' requires ' + field)
        deps = front.get('depends_on')
        if not isinstance(deps, list) or any(not _text(d) for d in deps):
            errors.append(fid + ' requires depends_on as a list of IDs')
            deps = []
        if len(set(deps)) != len(deps):
            errors.append(fid + ' has a duplicate dependency')
        graph[fid] = deps
        if not _specific(front.get('split')):
            errors.append(fid + ' requires explicit recursive split analysis')
        if (deps or len(fronts) == 1) and not _specific(front.get('why')):
            errors.append(fid + ' requires specific why evidence for dependency or atomicity')
        if len(deps) > 1:
            evidence = front.get('dependency_evidence')
            if not isinstance(evidence, dict) or set(evidence) != set(deps):
                errors.append(fid + ' requires dependency_evidence keyed exactly by dependency IDs')
            elif any(not _specific(evidence[dep]) for dep in deps):
                errors.append(fid + ' requires specific evidence for every dependency')
        writes = front.get('writes')
        if not isinstance(writes, list) or not writes:
            errors.append(fid + ' requires writes with exclusive resources')
            continue
        own = []
        for value in writes:
            resource = _resource(value)
            if resource is None:
                errors.append(fid + ' has an invalid write resource')
                continue
            if any(_overlap(resource, existing) for existing in own):
                errors.append(fid + ' declares redundant resources')
            for owner, existing in resources:
                if _overlap(resource, existing):
                    errors.append(fid + ' has conflicting ownership with ' + owner + ' at ' + resource)
            own.append(resource)
        resources.extend((fid, resource) for resource in own)
    for fid, deps in graph.items():
        for dep in deps:
            if dep not in ids:
                errors.append(fid + ' depends on an unknown ID ' + dep)
    # Iterative topological elimination avoids recursion limits on untrusted maps.
    remaining = {fid: set(deps) & ids for fid, deps in graph.items()}
    peak_ready = 0
    while remaining:
        ready = {fid for fid, deps in remaining.items() if not deps}
        peak_ready = max(peak_ready, len(ready))
        if not ready:
            errors.append('dependency graph contains a cycle')
            break
        remaining = {fid: deps - ready for fid, deps in remaining.items() if fid not in ready}
    if (type(capacity) is int and (peak_ready > capacity or (capacity == 1 and len(fronts) > 1))
            and not _specific(data.get('capacity_reason'))):
        errors.append('capacity_reason must explain the available worker limit before dispatch')
    return errors


def validate_file(path):
    try:
        with open(path, encoding='utf-8') as stream:
            data = json.load(stream)
    except (OSError, ValueError) as exc:
        return ['parallel.json is missing or invalid ' + str(exc)]
    return validate(data)
