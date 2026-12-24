import contextlib,copy,hashlib,io,json,shutil,subprocess,sys,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
LAB=Path(__file__).resolve().parents[1]/'engine_lab';sys.path.insert(0,str(LAB))
import rank_global_patch as gp,rank_patch as rp,rank_global_report as gr,build_candidate as bc,text_parity as tp,native_duel as nd,mission_lab as m,cache_ab as ab,hybrid_lab as h,memory_lab as ml
from test_native_duel import LOG
from test_hybrid_lab import row
import test_memory_lab as tml

class GlobalRankTests(unittest.TestCase):
    def test_exact_blob(self):
        raw=(LAB/'upstream'/'tier_rank.hpp').read_bytes();s=gp.checked(raw);t=gp.transform(s);self.assertEqual(rp.blob(raw),gp.BLOB);self.assertIn('last_across_quiet_',t);self.assertIn('once_bar',t);self.assertEqual(s[s.index('    bool by_layer'):s.index('\nprivate:\n    struct Entry')],t[t.index('    bool by_layer'):t.index('\nprivate:\n    struct Entry')]);self.assertRaises(ValueError,gp.checked,raw+b'\n')
    @unittest.skipUnless(shutil.which('git'),'git unavailable')
    def test_patch_exact(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)/'source';f=root/gp.SOURCE;f.parent.mkdir(parents=True);original=(LAB/'upstream'/'tier_rank.hpp').read_bytes();f.write_bytes(original);patchfile=Path(d)/'rank.patch';patchfile.write_text(gp.generate(root),encoding='utf-8',newline='\n');subprocess.run(['git','apply','--check',str(patchfile)],cwd=root,check=True);subprocess.run(['git','apply',str(patchfile)],cwd=root,check=True);self.assertEqual(f.read_text(),gp.transform(original.decode()));self.assertRaises(ValueError,gp.generate,root)
    @unittest.skipUnless(shutil.which('git'),'git unavailable')
    def test_isolated_global_candidate(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)/'source';f=root/gp.SOURCE;f.parent.mkdir(parents=True);original=(LAB/'upstream'/'tier_rank.hpp').read_bytes();f.write_bytes(original)
            for cmd in (['git','init','-q'],['git','-c','core.autocrlf=false','add','.'],['git','-c','user.name=Fixture','-c','user.email=fixture@example.invalid','commit','-qm','fixture'],['git','tag','v0.11.0']):subprocess.run(cmd,cwd=root,check=True)
            target=Path(d)/'candidate';r=bc.prepare(root,target,'rank-global');self.assertTrue(r['complete']);self.assertFalse(r['built']);self.assertEqual(f.read_bytes(),original);self.assertEqual((target/'source'/gp.SOURCE).read_text(),gp.transform(original.decode()))
    def test_report_escape(self):
        s=gr.render([{'complete':False,'compiler':'<script>','error':'<img>'}]);self.assertIn('&lt;script&gt;',s);self.assertNotIn('<script>',s);self.assertIn('Синтетические',s)

class ParityTests(unittest.TestCase):
    def probe(self,answer='unique raw answer',finish='stop'):
        return tp.capture(8080,requester=lambda port,prompt,cap:{'answer':answer,'finish':finish})
    def test_capture_no_raw_text(self):
        r=self.probe();self.assertTrue(r['complete']);self.assertEqual(len(r['rows']),6);self.assertNotIn('unique raw answer',json.dumps(r));self.assertEqual(r['rows'][0]['text_sha256'],hashlib.sha256(b'unique raw answer').hexdigest());self.assertTrue(tp.compare([r]*4)['passed'])
    def test_mismatch_and_unstable_baseline(self):
        a=self.probe('A');b=self.probe('B');self.assertFalse(tp.compare([a,b,b,a])['passed']);self.assertFalse(tp.compare([a,a,a,b])['passed'])
    def test_incomplete(self):
        a=self.probe();b=self.probe(finish='length');self.assertFalse(b['complete']);self.assertFalse(tp.compare([a,b,b,a])['passed']);self.assertFalse(tp.compare([a]*3)['passed']);b=copy.deepcopy(a);b['rows'][0]['text_sha256']='x'*64;self.assertFalse(tp.compare([a,b,b,a])['passed'])
    def test_coverage(self):
        a=self.probe();b=copy.deepcopy(a);b['rows'][1]=b['rows'][0];self.assertFalse(tp.compare([a,b,b,a])['passed'])
    def duel(self,d,mutate=False):
        root=Path(d).resolve();a=root/'a';b=root/'b';p=root/'pack';a.write_bytes(b'AAA');b.write_bytes(b'BBB');p.write_bytes(b'pack');calls=[]
        def runner(exe,pack,variant,port,out,**kw):
            calls.append(kw);(out/'auto.log').write_text(LOG);r=row({},.8 if exe==b else 1);r['diagnostics']=kw['after_workload'](port,out,requester=lambda *x:{'answer':'different' if mutate and exe==b else 'same','finish':'stop'});return r
        with patch.object(nd.m.lab,'snapshot',return_value={'gpu':'fixture'}),contextlib.redirect_stdout(io.StringIO()):r=nd.run(a,b,p,100,root/'out',runner=runner,check=lambda:[],delay=0,origin='test fixture',text_parity=True)
        self.assertEqual(len(calls),4);self.assertFalse(r['installed']);self.assertEqual(json.loads((root/'out'/'summary.json').read_text()),r);return r
    def test_duel_parity_pass(self):
        with tempfile.TemporaryDirectory() as d:r=self.duel(d);self.assertTrue(r['decision']['accepted']);self.assertTrue(r['text_parity']['passed']);self.assertIn('видимого текста: PASS',nd.render(r))
    def test_duel_parity_veto(self):
        with tempfile.TemporaryDirectory() as d:r=self.duel(d,True);self.assertTrue(r['complete']);self.assertFalse(r['decision']['accepted']);self.assertFalse(r['text_parity']['passed']);self.assertEqual(len(r['text_parity']['mismatches']),6)

class CalibrationTests(unittest.TestCase):
    def test_memory_winner_retention_and_identity(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);p=root/'pack';e=root/'exe';f=root/'winner';p.write_bytes(b'pack');e.write_bytes(b'engine');hw={'gpu':'fixture'};f.write_text('old');r={'release':ml.RELEASE,'pack':str(p.resolve()),'pack_size':p.stat().st_size,'pack_mtime_ns':p.stat().st_mtime_ns,'winner':'anchor','selection_min_runs':2,'sweep_completed':True,'results':[tml.Lab().row('anchor'),tml.Lab().row('anchor')],'runtime_identity':ml.memory_identity(p,e,hw)};bad={**r,'sweep_completed':False};self.assertFalse(ml.publish_winner(f,bad,p,e,hw));self.assertEqual(f.read_text(),'old');self.assertTrue(ml.publish_winner(f,r,p,e,hw));self.assertEqual(json.loads(f.read_text()),r);e.write_bytes(b'changed');self.assertFalse(ml.publish_winner(f,r,p,e,hw));self.assertRaises(ValueError,ml.validate_winner,r,p,e,hw);self.assertEqual(json.loads(f.read_text()),r)
    def test_mission_nonce_and_identity(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);e=root/'e';p=root/'p';e.write_bytes(b'engine');p.write_bytes(b'pack');calls=[]
            def run(exe,pack,v,port,out,**kw):
                calls.append(kw['fixture_nonce']);(out/'auto.log').write_text('100 in the GPU cache');return row({},.8 if kw['config_override']['models'][0]['spec']==8 else 1)
            with patch.object(m.lab,'snapshot',return_value={'gpu':'fixture'}),contextlib.redirect_stdout(io.StringIO()):r=m.experiment(e,p,100,root/'out','spec',runner=run,check=lambda:[],delay=0)
            self.assertTrue(r['complete']);self.assertGreater(len(calls),1);self.assertEqual(len(set(calls)),1);self.assertEqual(r['fixture_nonce_sha256'],hashlib.sha256(calls[0].encode()).hexdigest());self.assertNotIn(calls[0],json.dumps(r))
    def test_mission_changed_binary_stops(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);e=root/'e';p=root/'p';e.write_bytes(b'engine');p.write_bytes(b'pack')
            def run(*a,**kw):e.write_bytes(b'new');return row({})
            with patch.object(m.lab,'snapshot',return_value={'gpu':'fixture'}),contextlib.redirect_stdout(io.StringIO()):r=m.experiment(e,p,100,root/'out','spec',runner=run,check=lambda:[],delay=0)
            self.assertFalse(r['complete']);self.assertIn('identity changed during run',r['error']);self.assertFalse(r['installed'])
    def test_hybrid_shared_nonce(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);e=root/'e';p=root/'p';e.write_bytes(b'engine');p.write_bytes(b'pack');seen=[]
            def run(*a,**kw):seen.append(kw['fixture_nonce']);return row({})
            with patch.object(ml,'snapshot',return_value={'gpu':'fixture'}),contextlib.redirect_stdout(io.StringIO()):r=h.tune(e,p,root/'out',runner=run,check=lambda:[],delay=0,install=False)
            self.assertTrue(r['complete']);self.assertEqual(len(set(seen)),1);self.assertGreater(len(seen),1);self.assertEqual(r['fixture_nonce_sha256'],hashlib.sha256(seen[0].encode()).hexdigest())
    def test_cache_ab_shared_nonce(self):
        from test_cache_lab import CacheABTests
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);plan,_=CacheABTests().fixture(d);e=root/'e';p=root/'p';e.write_bytes(b'engine');p.write_bytes(b'pack');seen=[]
            def run(exe,pack,v,port,out,**kw):seen.append(kw['fixture_nonce']);(out/'auto.log').write_text('2048 in the GPU cache');return row({},.8 if Path(kw['config_override']['models'][0]['expert-profile']).name=='candidate.prof' else 1)
            with patch.object(ab.lab,'snapshot',return_value={'gpu':'fixture'}),contextlib.redirect_stdout(io.StringIO()):r=ab.run_ab(e,p,plan,root/'out',runner=run,check=lambda:[],delay=0)
            self.assertTrue(r['complete']);self.assertTrue(r['decision']['passed']);self.assertEqual(len(set(seen)),1);self.assertEqual(len(seen),4)
    def test_cache_ab_changed_profile_stops(self):
        from test_cache_lab import CacheABTests
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);plan,_=CacheABTests().fixture(d);e=root/'e';p=root/'p';e.write_bytes(b'engine');p.write_bytes(b'pack')
            def run(exe,pack,v,port,out,**kw):Path(kw['config_override']['models'][0]['expert-profile']).write_bytes(b'tampered');return row({})
            with patch.object(ab.lab,'snapshot',return_value={'gpu':'fixture'}),contextlib.redirect_stdout(io.StringIO()):r=ab.run_ab(e,p,plan,root/'out',runner=run,check=lambda:[],delay=0)
            self.assertFalse(r['complete']);self.assertIn('profile changed',r['error'])
if __name__=='__main__':unittest.main()
