import contextlib
import io
import itertools
import json
from pathlib import Path
import tempfile
import random
import unittest
from array import array
from cache_planner import Trace
import residency_replay as r


def trace(rows, experts=4, identity='fixture'):
    return Trace(1, experts, len(rows[0]), [array('H', itertools.chain.from_iterable(rows))], identity)


class ReplayTests(unittest.TestCase):
    def test_static_exact(self):
        t = trace([[0,1],[1,2],[0,3]])
        a = r.replay(t, [[10,20,30,40]], [{0}])
        self.assertEqual(a['cold_bytes'], 110)
        self.assertEqual(a['misses'], 4)
        self.assertEqual(a['promotion_bytes'], 0)
        self.assertEqual(a['total_payload_proxy'], a['baseline_cold_bytes'])

    def test_causal_promotion(self):
        t = trace([[1]]*32)
        a = r.replay(t, [[10]*4], [{0}], 'byte', 8, 1)
        # First 8 rows have insufficient copy credit; second 8 are still cold.
        self.assertEqual(a['cold_bytes'], 160)
        self.assertEqual(a['promotion_bytes'], 10)
        self.assertEqual(a['misses'], 16)
        self.assertEqual(a['promotions'], 1)

    def test_never_copy_unseen_or_exceed_credit(self):
        self.assertEqual(r.admission([0,20,99,10], [10]*4, {0}, {1,3}, 10, 2, 'byte'), [(1,0)])
        self.assertEqual(r.admission([0,20,99,10], [10]*4, {0}, {1,3}, 9, 2, 'byte'), [])

    def test_byte_vs_count(self):
        # Same victim, two incoming: more accesses vs larger actual payload.
        args = ([0,20,10], [10,10,40], {0}, {1,2}, 100, 1)
        self.assertEqual(r.admission(*args, 'count'), [(1,0)])
        self.assertEqual(r.admission(*args, 'byte'), [(2,0)])

    def test_break_even_and_ties(self):
        self.assertEqual(r.admission([0,2,2], [10]*3, {0}, {1,2}, 100, 1, 'byte'), [])
        self.assertEqual(r.admission([0,3,3], [10]*3, {0}, {2,1}, 100, 1, 'byte'), [(1,0)])

    def test_all_resident_and_empty(self):
        t = trace([[0,1],[2,3]]*16)
        for initial in (set(), set(range(4))):
            a = r.replay(t, [[10]*4], [initial], 'byte', 8)
            self.assertEqual(a['promotions'], 0)
            self.assertEqual(a['cold_bytes'], a['baseline_cold_bytes'])

    def test_no_future_rows_change_first_window(self):
        # Prefix of 16 rows has one promotion; a different suffix cannot change it.
        prefix = [[1]]*16
        a = r.replay(trace(prefix), [[10]*4], [{0}], 'byte', 8)
        b = r.replay(trace(prefix+[[2]]*7), [[10]*4], [{0}], 'byte', 8)
        self.assertEqual(a['promotion_bytes'], b['promotion_bytes'])
        self.assertEqual(b['cold_bytes']-a['cold_bytes'], 70)

    def test_random_budget_invariants(self):
        rng = random.Random(5060)
        for _ in range(80):
            t = trace([rng.sample(range(16), 4) for _ in range(257)], 16)
            sizes = [[rng.randrange(1,1000) for _ in range(16)]]
            initial = [set(rng.sample(range(16), 6))]
            for mode in r.POLICIES:
                a = r.replay(t, sizes, initial, mode, 8, 2)
                self.assertLessEqual(a['promotion_bytes'], a['baseline_cold_bytes']//10)
                self.assertEqual(a['total_payload_proxy'], a['cold_bytes']+a['promotion_bytes'])
                self.assertLessEqual(a['layers'][0]['peak_round_copy_bytes'], 2*max(sizes[0]))
                self.assertEqual(a['layers'][0]['slots'], 6)

    def test_selection_frozen_and_shift_rejected(self):
        # Training and both favorable holdouts repeatedly need nonresident expert 1.
        # Distinct ordering/length makes routing data independently distinguishable.
        train = trace([[1]]*512, identity='train')
        h1 = trace([[1]]*520, identity='h1'); h2 = trace([[1]]*528, identity='h2')
        shifted = trace([[0]]*520, identity='shift')
        args = ([(0,e) for e in range(4)], 1, [[10]*4])
        good = r.analyze(train,[h1,h2],*args)
        bad = r.analyze(train,[h1,shifted],*args)
        self.assertTrue(good['proxy_gate_pass'])
        self.assertFalse(bad['proxy_gate_pass'])
        self.assertEqual(good['selection'], bad['selection'])
        self.assertFalse(good['hardware_validated'])

    def test_reject_duplicate_and_incomplete(self):
        t = trace([[1]]*512)
        with self.assertRaises(ValueError):
            r.analyze(t,[t,t],[(0,e) for e in range(4)],1,[[10]*4])
        with self.assertRaises(ValueError):
            r.replay(t,[[10]*3],[{0}])
        with self.assertRaises(ValueError):
            r.replay(trace([[1,1]]),[[10]*4],[{0}])
        with self.assertRaises(ValueError):
            r.replay(t,[[10]*4],[{4}])
        with self.assertRaises(ValueError):
            r.replay(t,[[10]*4],[{0}],window=0)

    def test_demo_cli_and_non_overwrite(self):
        with tempfile.TemporaryDirectory() as d, contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            out = Path(d)/'report.json'
            self.assertEqual(r.main(['--demo','--out',str(out)]),0)
            before = out.read_bytes(); report = json.loads(before)
            self.assertEqual([x['passed'] for x in report['holdouts']], [True,True,False,False])
            self.assertFalse(report['proxy_gate_pass'])
            self.assertFalse(report['hardware_validated'])
            self.assertEqual(r.main(['--demo','--slots','640','--out',str(out)]),1)
            self.assertEqual(r.main(['--demo','--out',str(out)]),1)
            self.assertEqual(out.read_bytes(),before)

    def test_gate_boundary(self):
        self.assertTrue(r.gate(dict(baseline_cold_bytes=100,total_payload_proxy=95,promotion_bytes=10)))
        self.assertFalse(r.gate(dict(baseline_cold_bytes=100,total_payload_proxy=96,promotion_bytes=0)))
        self.assertFalse(r.gate(dict(baseline_cold_bytes=100,total_payload_proxy=95,promotion_bytes=11)))


if __name__ == '__main__':
    unittest.main()
