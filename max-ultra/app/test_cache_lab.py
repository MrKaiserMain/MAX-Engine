"""CPU/offline correctness and mock-runner protocol tests, not GPU tests."""
import contextlib
import io
import itertools
import json
from pathlib import Path
import random
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch

LAB=Path(__file__).resolve().parents[1]/'engine_lab'
sys.path.insert(0,str(LAB))
import cache_planner as p
import cache_ab as ab
import cache_report as cr
from test_hybrid_lab import row

class CachePlannerTests(unittest.TestCase):
    def test_exact_dp_against_enumeration(self):
        rng=random.Random(22)
        for _ in range(60):
            curves=[]
            for i in range(3):
                delta=[rng.randrange(10) for _ in range(4)]
                curves.append([sum(delta[j:]) for j in range(5)])
            for slots in range(13):
                alloc=p.allocate(curves,slots)
                self.assertEqual(sum(alloc),slots)
                self.assertEqual(sum(c[k] for c,k in zip(curves,alloc)),min(sum(c[k] for c,k in zip(curves,a)) for a in itertools.product(range(5),repeat=3) if sum(a)==slots))
    def test_prefix_model_against_direct_replay(self):
        t=p.synthetic(11,70,geometry=(4,32,8));base=list(itertools.product(range(4),range(32)));ranks,_=p.rank_layers(t,base)
        for mw,sw in ((0,1),(1,2)):
            curves=p.prefix_curves(t,ranks,2,[1,2,3,4],miss_weight=mw,stall_weight=sw)
            for counts in ([0]*4,[32]*4,[1,7,18,30]):
                a=p.replay(t,p.reorder(ranks,counts,base),sum(counts),2,[1,2,3,4]);self.assertEqual(sum(curves[l][k] for l,k in enumerate(counts)),sw*a['stall_proxy']+mw*a['misses'])
    def test_frequency_optimum(self):
        t=p.synthetic(1,70,geometry=(2,16,4));base=list(itertools.product(range(2),range(16)));ranks,freq=p.rank_layers(t,base)
        curves=p.prefix_curves(t,ranks,0);count=p.allocate(curves,10)
        self.assertEqual(p.replay(t,freq,10,0)['misses'],p.replay(t,p.reorder(ranks,count,base),10,0)['misses'])
    def test_trace_roundtrip(self):
        with tempfile.TemporaryDirectory() as d:
            f=Path(d)/'trace';t=p.synthetic(3,70,geometry=(3,24,4));p.write_trace(f,t);r=p.read_trace(f,(3,24,4));self.assertEqual(r.data,t.data);self.assertEqual(r.routing_sha256,t.routing_sha256)
    def test_invalid_records(self):
        with tempfile.TemporaryDirectory() as d:
            f=Path(d)/'trace';t=p.synthetic(3,70,geometry=(3,24,4));p.write_trace(f,t);raw=f.read_bytes()
            for invalid in (raw[:-1],b'',struct.pack('<i',3)+raw[4:],raw[:8]+struct.pack('<i',25)+raw[12:],raw[:12]+raw[8:12]+raw[16:],raw[:24]+struct.pack('<f',float('nan'))+raw[28:]):
                f.write_bytes(invalid)
                with self.assertRaises(ValueError):p.read_trace(f,(3,24,4))
    def test_uneven_layer_coverage(self):
        with tempfile.TemporaryDirectory() as d:
            f=Path(d)/'trace';p.write_trace(f,p.synthetic(3,70,geometry=(3,24,4)));f.write_bytes(f.read_bytes()[:-40]);self.assertRaises(ValueError,p.read_trace,f,(3,24,4))
    def test_profile_binary_roundtrip(self):
        with tempfile.TemporaryDirectory() as d:
            f=Path(d)/'p';order=list(itertools.product(range(3),range(24)));random.Random(3).shuffle(order);raw=p.profile_bytes(order,3,24);f.write_bytes(raw);self.assertEqual(p.read_profile(f,3,24),order)
            self.assertEqual(struct.unpack_from('<5I',raw),(1,3,24,72,72));table=struct.unpack_from('<72i',raw,20+72*4);self.assertTrue(all(table[l*24+e]==i for i,(l,e) in enumerate(order)))
            f.write_bytes(raw[:20+72*4]);self.assertEqual(p.read_profile(f,3,24),order)
    def test_invalid_profile(self):
        with tempfile.TemporaryDirectory() as d:
            f=Path(d)/'p';raw=p.profile_bytes(list(itertools.product(range(2),range(16))),2,16)
            for data in (raw[:-1],struct.pack('<I',2)+raw[4:],raw[:24]+raw[20:24]+raw[28:]):
                f.write_bytes(data);self.assertRaises(ValueError,p.read_profile,f,2,16)
    def test_no_train_leakage(self):
        t=p.synthetic(1,70,geometry=(2,16,4));base=list(itertools.product(range(2),range(16)))
        with self.assertRaises(ValueError):p.plan(t,[t],base,10)
        q=p.Trace(t.layers,t.experts,t.topk,t.data,'different-file-hash')
        with self.assertRaises(ValueError):p.plan(t,[q],base,10)
    def test_selection_not_using_holdout(self):
        t=p.synthetic(3,100,geometry=(4,32,4));base=list(itertools.product(range(4),range(32)))
        a,oa=p.plan(t,[p.synthetic(4,100,geometry=(4,32,4))],base,30)
        b,ob=p.plan(t,[p.synthetic(5,100,shift=12,geometry=(4,32,4))],base,30)
        self.assertEqual(a['selected_from_training'],b['selected_from_training']);self.assertEqual(oa,ob)
    def test_demo_evidence_reject_and_accept(self):
        r=json.loads((LAB/'evidence'/'cache_demo_5.8.json').read_text());self.assertFalse(r['proxy_gate_pass']);self.assertFalse(r['domain_shift_stress']['proxy_gate_pass']);self.assertTrue(r['stale_prior_stress']['proxy_gate_pass']);self.assertFalse(r['candidate_exported']);self.assertFalse(r['hardware_validated'])
        self.assertTrue(all(sum(x['slots'] for x in q['layers'])==r['slots'] for q in r['training'].values()))
    def test_html_safe(self):
        r=json.loads((LAB/'evidence'/'cache_demo_5.8.json').read_text());r['source']='<script>alert(1)</script>';html=cr.render(r);self.assertNotIn('<script>',html);self.assertIn('&lt;script&gt;',html);self.assertIn('Аппаратная проверка',html)

class CacheABTests(unittest.TestCase):
    def test_config_only_placement_diff(self):
        a=ab.configuration('x.basalt',2048,'a.prof',8080);b=ab.configuration('x.basalt',2048,'b.prof',8080);m=a['models'][0];self.assertEqual(m['expert-cache'],2048);self.assertEqual(m['adapt-swaps'],0);self.assertTrue(m['reproducible']);self.assertEqual(m['kv'],'int8');m['expert-profile']=b['models'][0]['expert-profile'];self.assertEqual(a,b);self.assertEqual(a['server']['host'],'127.0.0.1')
    def test_command_no_lossy(self):
        a=ab.capture_command('exe','model','ids','dump',2000,'baseline');self.assertEqual(a[a.index('--spec')+1],'0');self.assertEqual(a[a.index('--adapt-swaps')+1],'0');self.assertEqual(a[a.index('--kv')+1],'int8');self.assertIn('--dump-routing',a);self.assertRaises(ValueError,ab.capture_command,'e','m','i','d',10240,'b')
    def test_observed_slots(self):
        with tempfile.TemporaryDirectory() as d:
            f=Path(d)/'log';f.write_text('resident RAM mode: 5.2 GiB of experts in RAM, 2048 in the GPU cache');self.assertEqual(ab.observed_slots(f),2048);f.write_text('2048 in the GPU cache\n1234 in the GPU cache');self.assertIsNone(ab.observed_slots(f))
    def test_decision_no_missing_slots_or_quality(self):
        rows=[row({},v,arm=a,observed_slots=1000) for a,v in zip('ABBA',[1,.8,.82,1])];self.assertTrue(ab.decision(rows,1000)['passed']);rows[1]['observed_slots']=None;self.assertFalse(ab.decision(rows,1000)['passed']);rows[1]['observed_slots']=1000;rows[1]['hybrid_tool']['correct']=False;self.assertFalse(ab.decision(rows,1000)['passed'])
    def fixture(self,d):
        f=Path(d)/'plan';f.mkdir();L,E,K=p.QWEN;order=list(itertools.product(range(L),range(E)));a=p.profile_bytes(order,L,E);b=p.profile_bytes(order[::-1],L,E);(f/'baseline.prof').write_bytes(a);(f/'candidate.prof').write_bytes(b)
        r={'protocol':p.VERSION,'geometry':list(p.QWEN),'source':'USER-SUPPLIED Basalt dumps (model identity not encoded in trace)','proxy_gate_pass':True,'candidate_exported':True,'hardware_validated':False,'slots':2048,'baseline_profile_sha256':p.sha(a),'candidate_profile_sha256':p.sha(b)};(f/'report.json').write_text(json.dumps(r));return f,r
    def test_reject_synthetic_or_modified_profile(self):
        with tempfile.TemporaryDirectory() as d:
            f,r=self.fixture(d);ab.load_plan(f);r['source']='SYNTHETIC';(f/'report.json').write_text(json.dumps(r));self.assertRaises(ValueError,ab.load_plan,f);r['source']='USER-SUPPLIED Basalt dumps (model identity not encoded in trace)';(f/'report.json').write_text(json.dumps(r));(f/'candidate.prof').write_bytes((f/'baseline.prof').read_bytes());self.assertRaises(ValueError,ab.load_plan,f)
    def test_abba_runner_no_auto_install(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);f,r=self.fixture(d);exe=root/'engine';exe.write_bytes(b'engine');pack=root/'pack';pack.write_bytes(b'pack');seen=[]
            def run(e,pck,v,port,out,agent,config_override,extra_workloads,fixture_nonce=None):
                x=Path(config_override['models'][0]['expert-profile']);seen.append(x.name);(out/'auto.log').write_text('2048 in the GPU cache');return row({},.8 if x.name=='candidate.prof' else 1)
            with patch.object(ab.lab,'snapshot',return_value={'gpu':'fixture'}),contextlib.redirect_stdout(io.StringIO()):
                report=ab.run_ab(exe,pack,f,root/'out',runner=run,check=lambda:[],delay=0)
            self.assertEqual(seen,['baseline.prof','candidate.prof','candidate.prof','baseline.prof']);self.assertTrue(report['decision']['passed']);self.assertFalse(report['installed']);self.assertEqual(json.loads((root/'out'/'summary.json').read_text()),report)
    def test_abba_stops_on_pressure(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);f,_=self.fixture(d);exe=root/'engine';exe.touch();pack=root/'pack';pack.touch()
            def run(*a,**k):return row({},memory={'pressure_abort':True})
            with patch.object(ab.lab,'snapshot',return_value={'gpu':'fixture'}),contextlib.redirect_stdout(io.StringIO()):r=ab.run_ab(exe,pack,f,root/'out',runner=run,check=lambda:[],delay=0)
            self.assertFalse(r['complete']);self.assertEqual(len(r['rows']),1);self.assertFalse(r['installed'])

if __name__=='__main__':unittest.main()
