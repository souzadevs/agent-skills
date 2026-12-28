#!/usr/bin/env python3
"""Parallel flow customization tests. Original attribution and CC-BY-4.0 retained."""
import copy
import json
import os
import shutil
import subprocess
import sys
import tempfile
from parallel_plan import validate, validate_file


def example():
    return {'capacity': 2, 'fronts': [
        {'id': 'SERVER', 'module': 'catalog', 'split': 'Server assertions are independently authored against stable fixtures without browser file ownership', 'deliverable': 'Server contract assertions', 'contract': 'HTTP v1 examples', 'depends_on': [], 'writes': ['tests/server/'], 'why': ''},
        {'id': 'BROWSER', 'module': 'catalog', 'split': 'Browser gestures are independently authored against stable fixtures without server file ownership', 'deliverable': 'Browser contract assertions', 'contract': 'HTTP v1 examples', 'depends_on': [], 'writes': ['tests/browser/'], 'why': ''}]}


def run():
    base = example()
    cases = [('same module concurrent authoring', base, False)]
    def case(name, mutate, failure=True):
        data = copy.deepcopy(base)
        mutate(data)
        cases.append((name, data, failure))
    case('different modules', lambda d: d['fronts'][1].update(module='billing'), False)
    case('cycle', lambda d: (d['fronts'][0].update(depends_on=['BROWSER'], why='Browser binary is required to run the assertions'), d['fronts'][1].update(depends_on=['SERVER'], why='Server binary is required to run the assertions')))
    case('child ownership', lambda d: (d['fronts'][0].update(writes=['src/catalog']), d['fronts'][1].update(writes=['src/catalog/routes.py'])))
    case('parent ownership', lambda d: (d['fronts'][0].update(writes=['src/catalog/routes.py']), d['fronts'][1].update(writes=['src/catalog/'])))
    case('shared resource', lambda d: (d['fronts'][0].update(writes=['@browser']), d['fronts'][1].update(writes=['@browser'])))
    case('boolean capacity', lambda d: d.update(capacity=True))
    case('zero capacity', lambda d: d.update(capacity=0))
    case('capacity one without evidence', lambda d: d.update(capacity=1))
    case('serialization without evidence', lambda d: d['fronts'][1].update(depends_on=['SERVER']))
    case('unknown dependency', lambda d: d['fronts'][1].update(depends_on=['X'], why='Execution needs an externally produced binary before assertions can run'))
    case('duplicate id', lambda d: d['fronts'][1].update(id='SERVER'))
    case('outside root', lambda d: d['fronts'][1].update(writes=['../outside']))
    case('missing contract', lambda d: d['fronts'][1].pop('contract'))
    case('missing module', lambda d: d['fronts'][1].pop('module'))
    case('missing split', lambda d: d['fronts'][1].pop('split'))
    case('generic split', lambda d: d['fronts'][1].update(split='one feature'))
    case('single front without evidence', lambda d: d.update(fronts=d['fronts'][:1]))
    for reason in ('same module', 'one feature', 'same feature', 'because same module', 'atomic', 'same module therefore these workers must execute sequentially'):
        case('generic reason ' + reason, lambda d, reason=reason: d['fronts'][1].update(depends_on=['SERVER'], why=reason))
    case('runtime dependency with specific artifact', lambda d: d['fronts'][1].update(depends_on=['SERVER'], why='Runtime assertions require the server binary emitted by SERVER before execution'), False)
    case('atomic edit with evidence', lambda d: (d.update(fronts=d['fronts'][:1]), d['fronts'][0].update(why='The single expression replacement has no independently verifiable intermediate artifact')), False)
    case('observed capacity limit', lambda d: d.update(capacity=1, capacity_reason='The observed environment provides one isolated worker instance'), False)
    wide = copy.deepcopy(base)
    wide['fronts'].append(dict(wide['fronts'][0], id='DATA', module='fixtures', writes=['fixtures/']))
    cases.append(('two slots below three ready fronts', copy.deepcopy(wide), True))
    wide['capacity_reason'] = 'The runtime lists two worker slots besides the coordinator'
    cases.append(('two slots with documented evidence', wide, False))
    multi = copy.deepcopy(base)
    multi['fronts'].append({'id': 'RUN', 'module': 'catalog', 'split': 'Execution consumes independent authoring outputs and cannot evaluate absent test files', 'deliverable': 'Executed results', 'contract': 'Server and browser runner contract', 'depends_on': ['SERVER', 'BROWSER'], 'writes': ['reports/'], 'why': 'Execution needs both authored test suites to produce complete results', 'dependency_evidence': {'SERVER': 'The server test file must exist before the runner can load it', 'BROWSER': 'The browser test file must exist before the runner can load it'}})
    cases.append(('multiple dependency evidence', multi, False))
    for mutation, name in ((lambda f: f.pop('dependency_evidence'), 'missing'), (lambda f: f.update(dependency_evidence={'SERVER': 'same module'}), 'wrong keys'), (lambda f: f['dependency_evidence'].update(SERVER='same module'), 'generic')):
        data = copy.deepcopy(multi)
        mutation(data['fronts'][-1])
        cases.append(('multiple evidence ' + name, data, True))
    for value in (None, [], {}, 1, True, '', {'fronts': [None]}, {'fronts': [{'depends_on': [{}]}]}, {'fronts': [{'writes': [{}]}]}):
        cases.append(('malformed JSON ' + repr(value), value, True))
    ok = True
    for name, value, failure in cases:
        errors = validate(value)
        if bool(errors) != failure or not isinstance(errors, list) or not all(isinstance(e, str) for e in errors):
            ok = False
            print('BROKEN parallel_plan ' + name + ' ' + repr(errors))
    here = os.path.dirname(os.path.abspath(__file__))
    with tempfile.TemporaryDirectory() as directory:
        path = os.path.join(directory, 'plan.md')
        shutil.copyfile(os.path.join(here, 'fixtures', 'plan.md'), path)
        companion = os.path.join(directory, 'parallel.json')
        if not validate_file(companion):
            ok = False
        for name, content, want in [('missing', None, 1), ('invalid', '{', 1), ('valid', json.dumps(base), 0)]:
            if content is not None:
                with open(companion, 'w', encoding='utf-8') as stream:
                    stream.write(content)
            result = subprocess.run([sys.executable, os.path.join(here, 'validate_plan.py'), path], capture_output=True, encoding='utf-8', env=dict(os.environ, PYTHONIOENCODING='utf-8'))
            if result.returncode != want or (want and 'parallel.json' not in result.stdout):
                ok = False
                print('BROKEN companion gate ' + name + ' ' + result.stdout)
    print('parallel_plan ' + str(len(cases) + 4) + ' cases ' + ('ok' if ok else 'BROKEN'))
    return ok


if __name__ == '__main__':
    raise SystemExit(0 if run() else 1)
