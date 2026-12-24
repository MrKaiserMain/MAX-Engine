import itertools,json,random,sys,unittest
from array import array
from pathlib import Path
LAB=Path(__file__).resolve().parents[1]/'engine_lab';sys.path.insert(0,str(LAB))
import prefetch_lab as p
import prefetch_report as report
import prefetch_native_lab as native
from cache_planner import Trace

class PrefetchTests(unittest.TestCase):
    def test_merge_oracle(self):
        rng=random.Random(590)
        for _ in range(500):
            e=32;a=tuple(rng.randrange(16) for _ in range(e));b=tuple(rng.randrange(16) for _ in range(e));model=p.LayerModel(a,a,b,tuple(sorted(range(e),key=lambda x:(-b[x],x))))
            prev=set(rng.sample(range(e),8));resident=set(rng.sample(range(e),10));budget=rng.randrange(9);threshold=rng.randrange(17);score=lambda x:a[x] if x in prev else b[x]
            expected=tuple(sorted((x for x in range(e) if x not in resident and score(x)>=threshold),key=lambda x:(-score(x),x))[:budget]);self.assertEqual(p.predict(model,prev,resident,budget,threshold,'conditional'),expected)
    def test_guard_prefix(self):
        train=p.synthetic(11,100,.96,geometry=(1,32,8));test=p.synthetic(12,100,0,geometry=(1,32,8));m=p.fit_trace(train)
        for n in range(1,101):
            t=Trace(1,32,8,[array('H',test.data[0][:n*8])],'test');r=p.evaluate(t,m,[set()],'previous',8,0,10);self.assertLessEqual(r['wasted'],r['baseline_cold']//20);self.assertEqual(r['total_bytes'],r['baseline_bytes']+r['extra_bytes']);self.assertEqual(r['issued'],r['useful']+r['wasted']);self.assertEqual(r['remaining_demand'],r['baseline_cold']-r['useful'])
    def test_first_row(self):
        t=Trace(1,8,2,[array('H',[0,1])],'x');m=p.fit([[0,1],[0,1]],8);r=p.evaluate(t,[m],[set()],'conditional',2,0,1);self.assertEqual(r['issued'],0)
    def test_no_resident_copy(self):
        m=p.fit([[0,1],[0,1]],8);self.assertEqual(p.predict(m,{0,1},set(range(8)),2,0,'conditional'),())
    def test_training_not_holdouts(self):
        g=(2,32,4);t=p.synthetic(1,128,.96,geometry=g);a=p.synthetic(2,128,.96,geometry=g);b=p.synthetic(3,128,0,geometry=g);c=p.synthetic(4,128,.96,geometry=g);order=list(itertools.product(range(2),range(32)))
        r=p.analyze(t,[a,c],order,8,2);s=p.analyze(t,[b,c],order,8,2);self.assertEqual(r['selection'],s['selection'])
    def test_duplicate_rejected(self):
        g=(2,32,4);t=p.synthetic(1,80,geometry=g);a=p.synthetic(2,80,geometry=g)
        with self.assertRaises(ValueError):p.analyze(t,[a,a],list(itertools.product(range(2),range(32))),4)
    def test_demo_evidence(self):
        r=json.loads((LAB/'evidence/prefetch_demo_5.9.json').read_text());self.assertTrue(r['cases']['persistent']['proxy_gate_pass']);self.assertFalse(r['cases']['unpredictable']['proxy_gate_pass']);self.assertFalse(r['cases']['domain_shift']['proxy_gate_pass']);self.assertTrue(all(x['traffic_increase']<=.05 for c in r['cases'].values() for x in c['holdouts']))
    def test_html_escape(self):
        r=json.loads((LAB/'evidence/prefetch_demo_5.9.json').read_text());r['source']='<script>alert(1)</script>';h=report.render(r);self.assertNotIn('<script>',h);self.assertIn('&lt;script&gt;',h)
    def test_native_results(self):
        for f in ('prefetch_gcc.json','prefetch_clang.json'):native.validate(json.loads((LAB/'evidence'/f).read_text()))
    def test_native_reject_bad(self):
        with self.assertRaises(ValueError):native.validate({'pass':False,'comparisons':36864})
