"""Exercise admission against the real selector. No live environment."""
import sys
import unittest
from test_paths import SKILLS
sys.path.insert(0, str(SKILLS/'tlc-implement/scripts'))
import flow


def jobs():
    return {k: dict(needs=set(), writes={k+'.py'}, inputs=set(), cost=1) for k in 'ABCDE'}


class Development(unittest.TestCase):
    def test_deferred_tip_frees_exactly_one_slot_without_creating_a_receipt(self):
        sha = 'a'*40
        data = {'A': dict(phase='landed', sha=sha)}
        self.assertEqual(flow.select(jobs(), data, 9, 3)[0], ['B','C'])
        self.assertEqual(flow.select(jobs(), data, 9, 3, deferred=sha)[0], ['B','C','D'])
        self.assertEqual(data, {'A': dict(phase='landed', sha=sha)})
        for invalid in ('a', 'b'*40):
            with self.assertRaises(ValueError):
                flow.select(jobs(), data, 9, 3, deferred=invalid)
        data['B'] = dict(phase='partial')
        data['C'] = dict(phase='staged')
        self.assertEqual(flow.select(jobs(), data, 9, 3, deferred=sha)[0], ['D'])
        data['B'] = dict(phase='landed', sha='b'*40)
        with self.assertRaises(ValueError):
            flow.select(jobs(), data, 9, 3, deferred=sha)

    def test_shared_admission_uses_available_slots_without_bypassing_conflicts(self):
        spec = jobs()
        spec['A']['cost'] = 9
        spec['B']['needs'].add('A')
        self.assertEqual(flow.select(spec, {}, 8, 3, shared=True)[0], ['A'])
        self.assertEqual(flow.select(spec, {}, 0, 3, shared=True)[0], [])
        spec['A']['inputs'].add('C.py')
        self.assertNotIn('A', flow.select(spec, {}, 8, 3, shared=True)[0])
        self.assertNotIn('B', flow.select(spec, {}, 8, 3, shared=True)[0])

    def test_unknown_and_failed_release_cannot_be_marked_deferred(self):
        sha='3'*40
        row=dict(phase='landed',sha=sha)
        with self.assertRaises(ValueError):
            flow.deferred_tip({'A':row},'2'*40,sha)
        with self.assertRaises(ValueError):
            flow.deferred_tip({'A':dict(row,failed=True)},sha,sha)
        self.assertEqual(flow.deferred_tip({'A':row},sha,sha),sha)
