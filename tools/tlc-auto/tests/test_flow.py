"""Offline delivery tests. No remote, live product, or agent sessions."""
import io
from itertools import product
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import zipfile

from test_paths import SKILLS
sys.path.insert(0, str(SKILLS/'tlc-implement/scripts'))
import flow
import hml_receipt
from autogate import digest
from compose import compile_dir, read_json, store


def job(file, needs=(), cost=1):
    return dict(writes={file}, inputs=set(), needs=set(needs), cost=cost)


class Admission(unittest.TestCase):
    def test_inferred_dependencies_skip_independent_plans_and_keep_explicit_contracts(self):
        jobs = dict(A=job('shared/a'), B=job('other', ['A']), C=job('docs'),
                    D=job('shared/a'))
        jobs['D']['inputs'].add('other')
        self.assertEqual(flow.predecessors(jobs, 'D', ['C']), ['B', 'C'])
        self.assertEqual(flow.predecessors(jobs, 'D', []), ['B'])
        jobs['D']['needs'] = {'B'}
        jobs['E'] = job('result')
        jobs['E']['inputs'].add('shared/a')
        self.assertEqual(flow.predecessors(jobs, 'E', []), ['D'])
        jobs['E']['inputs'] = {'unrelated'}
        jobs['A']['inputs'] = {'unrelated'}
        self.assertEqual(flow.predecessors(jobs, 'E', []), [])
        jobs['A']['inputs'].add('result/nested')
        self.assertEqual(flow.predecessors(jobs, 'E', []), ['A'])
        for bad in ['E', 'missing']:
            with self.assertRaises(ValueError):
                flow.predecessors(jobs, 'E', [bad])

    def test_default_window_refills_after_confirmation_and_respects_slots(self):
        jobs = {key:job(key, cost=2) for key in 'ABCD'}
        data = {key:dict(phase=phase) for key,phase in zip('ABC', ('landed','staged','admitted'))}
        self.assertEqual(flow.select(jobs, data, 6, 3)[0], [])
        data['A']['phase'] = 'healthy'
        self.assertEqual(flow.select(jobs, data, 1, 3)[0], [])
        self.assertEqual(flow.select(jobs, data, 2, 3)[0], ['D'])

    def test_chain_reserves_one_slot_and_fork_reserves_two(self):
        graph = dict(C=dict(depends_on=['B']), B=dict(depends_on=['A']), A=dict(depends_on=[]))
        self.assertEqual(flow.width(graph), 1)
        graph['D'] = dict(depends_on=['A'])
        self.assertEqual(flow.width(graph), 2)

    def test_cumulative_fix_has_room_even_when_release_window_is_full(self):
        data = dict(A=dict(phase='landed', sha='old', order=1))
        self.assertEqual(flow.select(self.jobs, data, 2, 1, repair='B')[0], ['B'])
        with self.assertRaises(ValueError):
            flow.select(self.jobs, data, 2, 1, repair='C')
        data['A'].update(phase='superseded', replaced_by='new')
        data['B'] = dict(phase='landed', sha='new', order=2)
        spec = dict(plans=dict(A={}, B={}))
        self.assertFalse(flow.complete('new', spec, data))
        data['B'].update(phase='healthy', receipt=dict(sha='new'))
        self.assertTrue(flow.complete('new', spec, data))
        data['A']['replaced_by'] = 'other'
        self.assertFalse(flow.complete('new', spec, data))

    def test_small_dags_obey_slots_dependencies_conflicts_and_backfill(self):
        # Exhaust the finite domain. Reconstruct eligible owners independently for ordered DAGs.
        for edges, paths, costs, state, seats in product(product([0,1], repeat=3), product('xy', repeat=3),
                product((1,2), repeat=3), ('absent','staged','landed','healthy'), range(4)):
            jobs = {k:job(p, cost=c) for k,p,c in zip('ABC',paths,costs)}
            for present, (a,b) in zip(edges, ('AB','AC','BC')):
                if present:
                    jobs[b]['needs'].add(a)
            ledger = {} if state=='absent' else {'A':dict(phase=state)}
            chosen, blocked = flow.select(jobs, ledger, seats, 2)
            self.assertEqual(set('ABC') - ledger.keys(), set(chosen) | set(blocked))
            self.assertEqual(len({paths['ABC'.index(k)] for k in chosen}), len(chosen))
            left = seats - sum(jobs[k]['cost'] for k in chosen)
            room = 2 - len(chosen) - (state in ('staged','landed'))
            self.assertGreaterEqual(min(left,room), 0)
            ordered = {'AB':edges[0], 'AC':edges[1] or (edges[0] and edges[2]), 'BC':edges[2]}
            for k in set('ABC') - ledger.keys():
                eligible = all(a=='A' and state in ('landed','healthy')
                               for (a,b), on in ordered.items() if b==k and on)
                eligible &= all(on or k not in pair or paths['ABC'.index(pair[0])]!=paths['ABC'.index(pair[1])]
                                for pair,on in ordered.items())
                if k in chosen:
                    self.assertTrue(eligible)
                elif eligible and room:
                    self.assertGreater(jobs[k]['cost'], left)

    def setUp(self):
        self.jobs = dict(A=job('api/orders.rs'), B=job('api/orders.rs', ['A']),
                         C=job('app/screen.ts'), D=job('api/tests.rs', ['C']))

    def test_one_writer_and_independent_refill(self):
        ready, reasons = flow.select(self.jobs, {}, 3, 3)
        self.assertEqual(ready, ['A', 'C'])
        self.assertIn('B', reasons)
        self.assertIn('D', reasons)
        for phase in ['admitted', 'staged', 'partial', 'verified']:
            ready, _ = flow.select(self.jobs, {'A':dict(phase=phase)}, 3, 3)
            self.assertEqual(ready, ['C'])
        ready, _ = flow.select(self.jobs, {'A':dict(phase='landed')}, 3, 3)
        self.assertEqual(ready, ['B', 'C'])

    def test_hml_backlog_counts_verified_and_landed_until_confirmed(self):
        ledger = {'A':dict(phase='landed'), 'C':dict(phase='verified')}
        self.assertFalse(flow.select(self.jobs, ledger, 4, 2)[0])
        ledger['A']['phase'] = 'healthy'
        self.assertEqual(flow.select(self.jobs, ledger, 4, 2)[0], ['B'])

    def test_ambiguous_writer_conflict_and_read_after_write(self):
        self.jobs['B']['needs'].clear()
        self.assertEqual(flow.select(self.jobs, {}, 4, 4)[0], ['C'])
        self.jobs['B']['needs'].add('A')
        self.jobs['C']['inputs'].add('api/orders.rs')
        self.assertEqual(flow.select(self.jobs, {}, 4, 4)[0], ['A'])

    def test_late_writer_cannot_invalidate_an_active_reader(self):
        jobs = dict(reader=job('result'), writer=job('input'))
        jobs['reader']['inputs'].add('input')
        active = dict(reader=dict(phase='admitted'))
        self.assertFalse(flow.select(jobs, active, 2, 2)[0])

    def test_skip_oversized_without_blocking_smaller_owner(self):
        self.jobs['A']['cost'] = 3
        self.assertEqual(flow.select(self.jobs, {}, 2, 3)[0], ['C'])
        self.assertEqual(flow.select(self.jobs, {}, 3, 3)[0], ['A'])

    def test_transitive_handoff_does_not_block_predecessor(self):
        self.jobs['E'] = job('api/orders.rs', ['B'])
        self.assertEqual(flow.select(self.jobs, {}, 5, 5)[0], ['A', 'C'])
        self.jobs['A']['needs'].add('E')
        with self.assertRaises(ValueError):
            flow.select(self.jobs, {}, 5, 5)


class Receipt(unittest.TestCase):
    def setUp(self):
        self.sha = 'a'*40
        self.run = dict(id=42, run_attempt=2, run_number=13, status='completed', conclusion='success',
                        path='.github/workflows/tlc-hml.yml', head_branch='develop-mix', head_sha=self.sha,
                        head_repository={'full_name':'org/project'}, event='push')
        self.receipt = dict(schema=1, sha=self.sha, environment='homologacao', status='success',
                            run_id='42', run_attempt='2', health=True, smoke=True,
                            api_image='sha256:'+'1'*64, app_image='sha256:'+'2'*64)
        self.tip = self.sha
        self.expired = False

    def read(self, endpoint):
        if endpoint.endswith('/zip'):
            z = io.BytesIO()
            with zipfile.ZipFile(z, 'w') as stream:
                stream.writestr('receipt.json', json.dumps(self.receipt))
            return z.getvalue()
        if 'tlc-hml.yml/runs?' in endpoint:
            data = dict(workflow_runs=[self.run])
        elif endpoint.endswith('artifacts'):
            data = dict(artifacts=[dict(id=3, name='tlc-hml-'+self.sha, expired=self.expired)])
        elif '/git/ref/heads/' in endpoint:
            data = dict(object=dict(sha=self.tip))
        else:
            data = self.run
        return json.dumps(data).encode()

    def check(self):
        return hml_receipt.confirm('org/project', self.sha, '42', self.read)

    def test_healthy_exact_revision(self):
        self.assertEqual(self.check(), self.receipt)

    def test_observe_considers_only_the_latest_run_for_this_commit(self):
        runs = [dict(id=33,status='completed',conclusion='success',run_number=1,head_sha=self.sha),
                dict(id=42,status='in_progress',conclusion=None,run_number=2,head_sha=self.sha)]
        def read(url):
            self.assertIn('tlc-hml.yml/runs?', url)
            self.assertIn('head_sha='+self.sha, url)
            return json.dumps(dict(workflow_runs=runs))
        self.assertIsNone(hml_receipt.latest('org/project', self.sha, read))
        runs[1].update(status='completed', conclusion='success')
        self.assertEqual(hml_receipt.latest('org/project', self.sha, read), '42')

    def test_follow_skips_unreviewed_candidates_and_never_skips_a_pending_release(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            hosts = {'A':type('Work', (), dict(execution=root/'execution.json'))()}
            data = dict(A=dict(phase='staged'))
            spec = dict(repository='org/project')
            with patch.object(flow,'finish') as finish:
                flow.follow(root, spec, hosts, data, self.sha, True, False)
                self.assertFalse(finish.called)
                store(hosts['A'].execution, dict(reviews=[dict()]))
                flow.follow(root, spec, hosts, data, self.sha, True, False)
                self.assertEqual(finish.call_args.args[1].land, 'A')
                data['B'] = dict(phase='landed', sha=self.sha)
                flow.follow(root, spec, hosts, data, self.sha, True, False)
                finish.assert_called_once()
                with patch.object(flow, 'latest', return_value='42'):
                    flow.follow(root, spec, hosts, data, self.sha, True, True)
                    self.assertEqual(finish.call_args.args[1].confirm, '42')

    def test_stale_run_failed_smoke_and_wrong_job_are_not_homologation(self):
        for obj, fields in [(self.run, dict(head_sha='b'*40, path='untrusted', event='pull_request',
                                           conclusion='failure', head_branch='main', run_attempt=3,
                                           head_repository={'full_name':'elsewhere/project'})),
                            (self.receipt, dict(sha='c'*40, run_id='1', health=1, smoke=False,
                                                environment='production', app_image='latest', status='failed',
                                                schema=True, extra='unexpected', api_image=self.receipt['app_image']))]:
            for k, value in fields.items():
                with self.subTest(k=k), patch.dict(obj, {k:value}), self.assertRaises(ValueError):
                    self.check()
        self.expired = True
        with self.assertRaises(ValueError):
            self.check()
        self.expired = False
        self.tip = 'd'*40
        with self.assertRaises(ValueError):
            self.check()


class Landing(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()/'pivot'
        self.source = self.root.parent/'worker'
        self.root.mkdir()
        self.git(self.root, 'init', '-q', '-b', 'develop-mix')
        self.commit(self.root, 'base')
        self.git(self.root, 'clone', '-q', str(self.root), str(self.source))
        self.head = self.commit(self.source, 'first')
        self.outputs = {'orders.rs':digest(b'first')}

    def git(self, root, *args):
        return subprocess.check_output([shutil.which('git'), '-c', 'user.name=Fixture',
            '-c', 'user.email=dev@example.invalid', '-c', 'commit.gpgsign=false', '-c',
            'core.hooksPath=.git/disabled', *args], cwd=root, encoding='utf-8').strip()

    def commit(self, root, data):
        (root/'orders.rs').write_bytes(data.encode())
        self.git(root, 'add', 'orders.rs')
        self.git(root, 'commit', '-qm', 'fixture')
        return self.git(root, 'rev-parse', 'HEAD')

    def test_local_fast_forward_and_hash_handoff(self):
        flow.advance(self.root, self.source, self.head, self.outputs, 'A')
        self.assertEqual(self.git(self.root, 'rev-parse', 'HEAD'), self.head)
        flow.check_base(self.source, self.head, self.outputs)
        (self.source/'orders.rs').write_bytes(b'changed')
        with self.assertRaises(ValueError):
            flow.check_base(self.source, self.head, self.outputs)
        with self.assertRaises(ValueError):
            flow.check_base(self.root, self.head, {'orders.rs':'0'*64})

    def test_no_stale_success_after_unreviewed_pivot_advance(self):
        initial = flow.pivot(self.root)
        spec = dict(plans={'A':{}})
        data = dict(A=dict(phase='healthy', sha=initial, order=1, receipt=dict(sha=initial)))
        self.assertTrue(flow.complete(initial, spec, data))
        self.assertFalse(flow.complete(self.head, spec, data))
        self.assertFalse(flow.complete(initial, dict(plans=dict(A={}, B={})), data))

    def test_enqueue_preview_and_bad_input_do_not_mutate_private_files(self):
        policy = dict(slots=4, max_sessions=6, timeout=12,
                      reason='Two isolated writers and two independent test sessions.')
        store(self.root/'.tlc.json', policy)
        self.git(self.root, 'add', '.tlc.json')
        self.git(self.root, 'commit', '-qm', 'policy')
        path = self.root/'.git/tlc-flow.json'
        store(path, dict(slots=4, repository='org/project', max_pending=1, plans={}, open=False))
        original = path.read_bytes()
        name = 'demo'
        checkout = self.root.parent/name
        self.git(self.root, 'clone', '-q', str(self.root), str(checkout))
        d = checkout/'.specs/features'/name
        d.mkdir(parents=True)
        for doc in ('plan.md', 'checks.md'):
            shutil.copyfile(SKILLS/'tlc-implement/scripts/fixtures'/doc, d/doc)
        parts = [dict(module='order', file=role+'.py', role=role, size='normal',
                      job='Implement order and retry tests.', split=policy['reason'],
                      ac=list(range(1,8))) for role in ('build','test')]
        store(d/'work.json', dict(contract='Shared order state and retry cases.', inputs=[], parts=parts))
        store(d/'parallel.json', compile_dir(d))
        result = flow.enqueue(self.root, name, checkout, dry_run=True)
        self.assertEqual((result['needs'],result['max_pending']), ([],1))
        with self.assertRaises(ValueError):
            flow.enqueue(self.root, name, checkout, ['missing'])
        self.assertEqual(path.read_bytes(), original)
        self.assertFalse((self.root/'.git/tlc-flow-state.json').exists())
        flow.enqueue(self.root, name, checkout)
        self.assertEqual(flow.inventory(self.root)['max_pending'], 1)
        with self.assertRaisesRegex(ValueError, 'already'):
            flow.enqueue(self.root, name, checkout)

    def test_stale_review_must_be_renewed_after_another_plan_lands(self):
        tip = flow.head(self.root)
        legacy = dict(delivery='Reviewed integrated behavior, checks and independent examples at '+tip[:8])
        flow.check_reviews(self.root, [legacy], tip)
        flow.check_reviews(self.root, [dict(revision=tip)], tip)
        for row in (legacy, dict(revision=tip), dict(delivery='no revision')):
            with self.assertRaisesRegex(ValueError, 'review'):
                flow.check_reviews(self.source, [row], self.head)

    def test_coordinator_can_include_only_the_reviewed_runner_and_exact_policy(self):
        policy = Path('AGENTS.md')
        runner = Path('.agents/skills/tlc-implement/scripts/flow.py')
        (self.root/runner).parent.mkdir(parents=True)
        for path in (policy, runner):
            (self.root/path).write_bytes(b'old')
        self.git(self.root, 'add', '.')
        self.git(self.root, 'commit', '-qm', 'original tool')
        base = flow.head(self.root)
        approved = self.root.parent/'upgrade'
        self.git(self.root, 'clone', '-q', str(self.root), str(approved))
        for path in (policy, runner):
            (approved/path).write_bytes(b'new')
        self.git(approved, 'commit', '-qam', 'reviewed tooling only')
        release = base+'..'+flow.head(approved)
        self.git(self.source, 'fetch', '-q', str(approved), flow.head(approved))
        self.git(self.source, 'switch', '-q', '--detach', 'FETCH_HEAD')
        candidate = self.commit(self.source, 'first')
        with self.assertRaisesRegex(ValueError, 'outside reviewed'):
            flow.advance(self.root, self.source, candidate, self.outputs, 'A')
        report = self.source/'.specs/features/A/verification.md'
        report.parent.mkdir(parents=True)
        report.write_text('not reviewed', encoding='utf-8')
        with patch.object(flow, '__file__', str(approved/runner)):
            with self.assertRaisesRegex(ValueError, 'review'):
                flow.advance(self.root, self.source, candidate, self.outputs, 'A', release)
            for example in ('```\n**TLC**: '+release+'\n```', '**TLC**: other\n**TLC**: '+release):
                report.write_text(example, encoding='utf-8')
                with self.assertRaisesRegex(ValueError, 'review'):
                    flow.tooling_manifest(self.root, base, self.source, candidate, 'A', release)
            report.write_text('**TLC**: '+release+'\n', encoding='utf-8')
            with self.assertRaisesRegex(ValueError, 'runner'):
                flow.advance(self.root, self.source, candidate, self.outputs, 'A', base+'..'+candidate)
            (self.source/policy).write_bytes(b'unreviewed')
            self.git(self.source, 'commit', '-qam', 'policy changed')
            with self.assertRaisesRegex(ValueError, 'tooling'):
                flow.advance(self.root, self.source, flow.head(self.source), self.outputs, 'A', release)
            self.assertEqual(flow.head(self.root), base)
            self.git(self.source, 'switch', '-q', '--detach', candidate)
            flow.advance(self.root, self.source, candidate, self.outputs, 'A', release)
        self.assertEqual(flow.head(self.root), candidate)
        self.assertEqual((self.root/runner).read_bytes(), b'new')

    def test_attach_test_intent_only_to_its_sole_reader_at_exact_pivot(self):
        name = 'app/tests/order.test.mjs'
        (self.root/name).parent.mkdir(parents=True)
        (self.root/name).write_bytes(b'old')
        self.git(self.root, 'add', name)
        self.git(self.root, 'commit', '-qm', 'existing regression')
        tip = flow.head(self.root)
        ticket = self.root.parent/'check'
        self.git(self.root, 'clone', '-q', str(self.root), str(ticket))
        (ticket/name).write_bytes(b'new')
        self.git(ticket, 'commit', '-qam', 'reviewed test change')
        revision = flow.head(ticket)
        d = ticket/'.specs/features/regression'
        d.mkdir(parents=True)
        store(d/'parallel.json', {'fronts':[{'writes':[name]}]})
        for filename in ('checks.md', 'verification.md', 'proofs.md'):
            (d/filename).write_bytes(b'proof')
        receipt = dict(revision=revision, sha256=digest(b'proof'), evidence='.specs/features/regression/verification.md')
        store(d/'execution.json', dict(reviews=[receipt]))
        self.git(self.source, 'fetch', '-q', str(ticket), revision)
        self.git(self.source, 'switch', '-q', '--detach', 'FETCH_HEAD')
        candidate = self.commit(self.source, 'first')
        directory = self.source/'.specs/features/A'
        directory.mkdir(parents=True)
        report = directory/'verification.md'
        host = SimpleNamespace(root=self.source, directory=directory, plan={'inputs':[name]})
        jobs = {'A':job('orders.rs'), 'B':job('b.rs')}
        jobs['A']['inputs'].add(name)
        def check(base=tip, sha=candidate):
            return flow.test_intent(d, base, sha, 'A', jobs, {}, {'A':host}, self.root)
        line = '**Test-Intent**: regression '+revision
        with patch('validate_checks.check_file', return_value=([], [])), \
             patch('validate_verification._check_feature', return_value=([], [])) as gate:
            for invalid in ('unreviewed', line+'\n'+line, chr(96)*3+'\n'+line+'\n'+chr(96)*3):
                report.write_text(invalid, encoding='utf-8')
                with self.assertRaisesRegex(ValueError, 'review'):
                    check()
            report.write_text(line, encoding='utf-8')
            jobs['B']['inputs'].add(name)
            with self.assertRaisesRegex(ValueError, 'overlap'):
                check()
            jobs['B']['inputs'].clear()
            with self.assertRaisesRegex(ValueError, 'pivot'):
                check(revision)
            gate.return_value = (['missing proof'], [])
            with self.assertRaisesRegex(ValueError, 'missing proof'):
                check()
            gate.return_value = ([], [])
            (d/'verification.md').write_bytes(b'changed')
            with self.assertRaisesRegex(ValueError, 'review'):
                check()
            (d/'verification.md').write_bytes(b'proof')
            host.plan['inputs'].clear()
            with self.assertRaisesRegex(ValueError, 'input'):
                check()
            host.plan['inputs'].append(name)
            approved = check()
            self.assertEqual((approved['path'], approved['sha'], approved['digest']),
                             (name, revision, digest(b'new')))
            (self.source/name).write_bytes(b'uncommitted')
            with self.assertRaisesRegex(ValueError, 'contents differ'):
                check()
            (self.source/name).write_bytes(b'other')
            self.git(self.source, 'commit', '-qam', 'changed again')
            with self.assertRaisesRegex(ValueError, 'blob'):
                check(sha=flow.head(self.source))
            self.git(self.source, 'switch', '-q', '--detach', candidate)
            with self.assertRaisesRegex(ValueError, 'outside reviewed'):
                flow.advance(self.root, self.source, candidate, self.outputs, 'A')
            flow.advance(self.root, self.source, candidate, {**self.outputs, name:approved['digest']}, 'A')
            self.assertEqual(flow.head(self.root), candidate)
            self.assertEqual((self.root/name).read_bytes(), b'new')

    def test_local_continuation_requires_explicit_tip_and_keeps_preview_unconfirmed(self):
        previous = flow.head(self.root)
        spec = dict(repository='org/project', plans={'prior':{}, 'next':{}})
        ledger = {key:dict(contract={}, graph='frozen', repository=spec['repository'],
                           phase='staged') for key in spec['plans']}
        ledger['prior'].update(phase='landed', order=1, sha=previous, outputs={})
        path = self.root/'.git/tlc-flow-state.json'
        store(path, ledger)
        execution = self.source/'.git/execution.json'
        store(execution, dict(applied=True, integration=True, frozen=dict(graph='frozen'),
                              reviews=[dict(revision=self.head)], integrated_files=self.outputs))
        host = SimpleNamespace(root=self.source, execution=execution)
        jobs = dict(prior=job('prior.rs'), next=job('orders.rs'))
        args = SimpleNamespace(land='next', confirm=None, replace_failed=None, defer_preview=None)
        with patch.object(flow, 'inventory', return_value=spec), \
             patch.object(flow, 'contracts', return_value=(jobs, {'next':host})), \
             patch.object(flow, 'report', return_value={'phase':'verified'}):
            for wrong in (None, '0'*40):
                args.defer_preview = wrong
                with self.assertRaises(ValueError):
                    flow.finish(self.root, args)
                self.assertEqual(read_json(path), ledger)
                self.assertEqual(flow.head(self.root), previous)
            args.defer_preview = previous
            flow.finish(self.root, args)
        history = read_json(path)
        self.assertEqual(flow.head(self.root), self.head)
        self.assertEqual(history['prior']['supersession'], 'preview-deferred')
        self.assertEqual(history['prior']['replaced_by'], self.head)
        self.assertEqual(history['next']['phase'], 'landed')
        self.assertFalse(any('receipt' in row for row in history.values()))
        self.assertFalse(flow.complete(self.head, spec, history))

    def test_real_queue_overlaps_disjoint_plans_and_keeps_failure_isolated(self):
        policy = dict(slots=4, max_sessions=6, timeout=12,
                      reason='Four isolated authors permitted for controlled integration tests.')
        store(self.root/'.tlc.json', policy)
        self.git(self.root, 'add', '.tlc.json')
        self.git(self.root, 'commit', '-qm', 'policy')
        spec = dict(slots=4, repository='org/project', max_pending=2, plans={}, open=False)
        for name in 'AB':
            work = self.root.parent/name
            self.git(self.root, 'clone', '-q', str(self.root), str(work))
            spec['plans'][name] = dict(checkout=str(work), needs=[])
            d = work/'.specs/features'/name
            d.mkdir(parents=True)
            for doc in ('plan.md', 'checks.md'):
                shutil.copyfile(SKILLS/'tlc-implement/scripts/fixtures'/doc, d/doc)
            parts = [dict(module='order', file=name+role+'.py', role=role, size='normal',
                          job='Implement the concrete order contract.', split=policy['reason'],
                          ac=list(range(1,8))) for role in ('build','test')]
            store(d/'work.json', dict(contract='Order state and retry truth table.', inputs=[], parts=parts))
            store(d/'parallel.json', compile_dir(d))
        store(self.root/'.git/tlc-flow.json', spec)
        barrier = threading.Barrier(2, timeout=8)
        seen = []
        def run(host, hook):
            seen.append(host.directory.name)
            barrier.wait()
            if host.directory.name == 'A':
                raise ValueError('controlled failure')
        with patch.object(flow.Delivery, 'launch', run):
            self.assertEqual(flow.coordinate(self.root, None), 1)
            self.assertEqual(flow.coordinate(self.root, None), 1)
        self.assertCountEqual(seen, ['A','B'])
        _, data = flow.ledger(self.root, spec)
        self.assertEqual({k:v['phase'] for k,v in data.items()}, {'A':'partial','B':'staged'})
        with patch.object(flow.Delivery, 'launch', autospec=True) as retry:
            self.assertEqual(flow.coordinate(self.root, None, retry='A'), 1)
            retry.assert_called_once()
            self.assertEqual(retry.call_args.args[0].directory.name, 'A')
        _, data = flow.ledger(self.root, spec)
        self.assertEqual(data['A']['phase'], 'staged')
        self.assertEqual(data['A']['interruptions'][0]['error'], 'controlled failure')
        graph = d/'parallel.json'
        graph.write_bytes(graph.read_bytes()+b' ')
        with self.assertRaisesRegex(ValueError, 'graph changed'):
            flow.coordinate(self.root, None)

    def test_dirty_unrelated_input_in_candidate_cannot_land(self):
        (self.source/'other.rs').write_bytes(b'dirty')
        with self.assertRaises(ValueError):
            flow.advance(self.root, self.source, self.head, self.outputs, 'A')
        self.assertNotEqual(flow.head(self.root), self.head)

    def test_transport_fixture_through_recovery_review_git_and_confirmation(self):
        # Same real importer, verifier, SHA checks and coordinator used by the CLI.
        # The author transport, example report, checks and GitHub response are offline fixtures.
        from test_runtime import Runtime
        import autobuild
        import record_review
        fixture = Runtime()
        self.addCleanup(fixture.doCleanups)
        fixture.setUp()
        work = fixture.root
        self.git(work, 'init', '-q', '-b', 'develop-mix')
        self.git(work, 'config', 'core.autocrlf', 'false')
        self.git(work, 'add', '.tlc.json')
        self.git(work, 'commit', '-qm', 'baseline')
        pivot = self.root.parent/'integration'
        self.git(work, 'clone', '-q', '-c', 'core.autocrlf=false', str(work), str(pivot))
        spec = dict(slots=2, repository='org/project', max_pending=1, open=False,
                    plans=dict(order=dict(checkout=str(work), needs=[])))
        store(pivot/'.git/tlc-flow.json', spec)
        original = autobuild.Delivery.single
        def once(host, fid, number):
            host.no_retry.add(fid)
            return original(host, fid, number)
        with fixture.interrupt(reason='local_io'), patch.object(autobuild.Delivery, 'single', once):
            self.assertEqual(flow.coordinate(pivot, None), 1)
        self.assertEqual(flow.ledger(pivot, spec)[1]['order']['phase'], 'partial')
        fixture.started.clear()
        self.assertEqual(flow.coordinate(pivot, None, retry='order'), 1)
        self.assertEqual(fixture.started, ['F003'])
        host = autobuild.Delivery(work, 'order')
        host.apply()
        self.git(work, 'add', 'model.py', 'test_model.py', 'hooks.py')
        self.git(work, 'commit', '-qm', 'fixture outputs')
        sha = flow.head(work)
        d = host.directory
        log = d/'fixture.txt'
        log.write_text('offline fixture')
        host.integrate(log, 'fixture-host')
        args = SimpleNamespace(land='order', confirm=None, replace_failed=None)
        with self.assertRaisesRegex(ValueError, 'proofs'):
            flow.finish(pivot, args)
        start = flow.now()
        fixtures = SKILLS/'tlc-implement/scripts/fixtures'
        proofs = (fixtures/'proofs.md').read_text(encoding='utf-8').replace('e4f5a6b',sha)
        (d/'proofs.md').write_text(proofs, encoding='utf-8')
        review = (fixtures/'verification.md').read_text(encoding='utf-8').split('## Findings')[0]
        review = review.replace('e4f5a6b', sha).replace('FAIL','PASS').replace('no - asserts the status changed, not the value','yes')
        (d/'verification.md').write_text(review+'## Findings\n\nNone - offline example only.\n', encoding='utf-8')
        time.sleep(.02)
        record_review.attach(work, d, 'subagent', 'fixture-reviewer', start, flow.now())
        self.assertEqual(flow.coordinate(pivot, None, auto_land=True), 1)
        self.assertEqual(flow.head(pivot), sha)
        self.assertEqual(flow.ledger(pivot, spec)[1]['order']['phase'], 'landed')
        with patch.object(flow,'latest',return_value='42'), patch.object(flow,'confirm',return_value=dict(sha=sha)):
            self.assertEqual(flow.coordinate(pivot, None, observe=True), 0)

    def test_reject_unowned_drift_wrong_target_and_divergence(self):
        (self.source/'extra').write_bytes(b'x')
        self.git(self.source, 'add', 'extra')
        self.git(self.source, 'commit', '-qm', 'extra')
        extra = self.git(self.source, 'rev-parse', 'HEAD')
        with self.assertRaises(ValueError):
            flow.advance(self.root, self.source, extra, self.outputs, 'A')
        self.git(self.root, 'switch', '-qc', 'main')
        with self.assertRaises(ValueError):
            flow.advance(self.root, self.source, self.head, self.outputs, 'A')
        self.git(self.root, 'switch', '-q', 'develop-mix')
        newer = self.commit(self.root, 'other')
        with self.assertRaises(ValueError):
            flow.advance(self.root, self.source, self.head, self.outputs, 'A')
        self.assertEqual(self.git(self.root, 'rev-parse', 'HEAD'), newer)
