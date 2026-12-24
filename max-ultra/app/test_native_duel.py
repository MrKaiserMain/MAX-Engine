import contextlib,io,json,shutil,subprocess,sys,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'engine_lab'))
import rank_patch as rp,rank_lab as rl,placement_log as pl,native_duel as nd,build_candidate as bc
from test_hybrid_lab import row
from ultra_engine import hash_file
LOG='''12-24 12:00:00 basalt generate: slots: 1 slot sessions on CUDA0 (0.25 GiB in all); 4.25 GiB free
12-24 12:00:01 basalt generate: expert cache auto: 4.39 GiB free, 700 MiB reserved (+10 MiB for the draft head) -> 100 slots
12-24 12:00:01 basalt generate: expert cache 100 slots, 0.13 GiB of VRAM; policy is PROFILE
12-24 12:00:02 basalt generate: 100 in the GPU cache
12-24 12:00:03 basalt: FileExpertSource: page-locked complement bounded to 7.00 GiB: at most 45% of the 15.55 GiB total RAM
12-24 12:00:04 basalt generate: experts live in VRAM 0.1 GiB (1%), peer GPU 0.0 GiB (0%), RAM 7.1 GiB (93%), file (SSD) 0.4 GiB (6%); 7.6 GiB in all
'''
class NativeDuelTests(unittest.TestCase):
    def test_exact_upstream_blob(self):
        raw=(Path(rp.__file__).parent/'upstream'/'tier_rank.hpp').read_bytes();self.assertEqual(rp.blob(raw),rp.BLOB);s=rp.checked(raw);self.assertEqual(rp.transform(s).count(rp.EXTRA),1);self.assertIn('if (hottest->first < coldest->first + 1.5f) continue;',rp.transform(s));self.assertEqual(rp.checked(raw.replace(b'\n',b'\r\n')),s)
        with self.assertRaises(ValueError):rp.checked(raw+b'\n')
    @unittest.skipUnless(shutil.which('git'),'git unavailable')
    def test_actual_header_patch(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)/'repo';p=root/rp.SOURCE;p.parent.mkdir(parents=True);src=(Path(rp.__file__).parent/'upstream'/'tier_rank.hpp').read_bytes();p.write_bytes(src)
            q=Path(d)/'rank.patch';q.write_text(rp.generate(root),encoding='utf-8',newline='\n');subprocess.run(['git','apply','--check',str(q)],cwd=root,check=True);subprocess.run(['git','apply',str(q)],cwd=root,check=True);self.assertEqual(p.read_text(),rp.transform(src.decode()))
            with self.assertRaises(ValueError):rp.generate(root)
    @unittest.skipUnless(shutil.which('git'),'git unavailable')
    def test_isolated_stock_rank(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)/'repo';p=root/rp.SOURCE;p.parent.mkdir(parents=True);src=(Path(rp.__file__).parent/'upstream'/'tier_rank.hpp').read_bytes();p.write_bytes(src)
            for cmd in (['git','init','-q'],['git','-c','core.autocrlf=false','add','.'],['git','-c','user.name=Fixture','-c','user.email=fixture@example.invalid','commit','-qm','fixture'],['git','tag','v0.11.0']):subprocess.run(cmd,cwd=root,check=True)
            stock=bc.prepare(root,Path(d)/'stock','stock');candidate=bc.prepare(root,Path(d)/'rank','rank');self.assertTrue(stock['complete'] and candidate['complete']);self.assertEqual(stock['revision'],candidate['revision']);self.assertEqual(stock['commands'],candidate['commands']);self.assertEqual(p.read_bytes(),src);self.assertEqual((Path(d)/'stock'/'source'/rp.SOURCE).read_bytes(),src);self.assertIn(rp.EXTRA,(Path(d)/'rank'/'source'/rp.SOURCE).read_text())
    def log(self,folder,text=LOG):
        p=Path(folder)/'engine.log';p.write_text(text,encoding='utf-8');return pl.analyze(p)
    def test_placement(self):
        with tempfile.TemporaryDirectory() as d:
            r=self.log(d);self.assertTrue(r['available']);self.assertEqual(r['records']['allocated_slots'],100);self.assertEqual(r['records']['pinned_percent'],45);self.assertEqual(r['records']['precache_session_free_gib'],4.25);self.assertTrue(pl.compatible([r]*4,100));self.assertNotIn('private',json.dumps(self.log(d,LOG+'private path C:/private\n')))
    def test_placement_gates(self):
        with tempfile.TemporaryDirectory() as d:
            a=self.log(d);self.assertFalse(pl.compatible([a,self.log(d,LOG.replace('0.13 GiB of VRAM','0.14 GiB of VRAM'))],100));self.assertFalse(pl.compatible([a,self.log(d,LOG+'trying a smaller expert cache\n')],100));self.assertFalse(pl.compatible([self.log(d,LOG+'expert cache 101 slots, 0.14 GiB of VRAM\n')],100));self.assertFalse(pl.compatible([self.log(d,'100 in the GPU cache\n')],100));self.assertFalse(pl.compatible([None],100));self.assertFalse(pl.compatible([self.log(d,LOG.replace('0.13 GiB of VRAM','9'*400+' GiB of VRAM'))],100))
    def test_placement_delta(self):
        with tempfile.TemporaryDirectory() as d:
            a=self.log(d);b=self.log(d,LOG.replace('4.25 GiB free','3.25 GiB free'));self.assertEqual(pl.compare(a,b)['candidate_minus_baseline']['precache_session_free_gib'],-1);self.assertFalse(pl.compare(a,{'available':False})['comparable'])
    def fixture(self,d,mutate=None):
        root=Path(d).resolve();a=root/'a';b=root/'b';p=root/'pack';a.write_bytes(b'AAA');b.write_bytes(b'BBB');p.write_bytes(b'pack');calls=[]
        def runner(exe,pack,variant,port,out,**kw):
            calls.append((exe,kw));(out/'auto.log').write_text(LOG if not mutate or mutate!='placement' or exe==a else LOG.replace('0.13 GiB of VRAM','0.14 GiB of VRAM'))
            r=row({},.8 if exe==b else 1.)
            if mutate=='quality' and exe==b:r['hybrid_tool']['correct']=False
            if mutate=='identity' and exe==b:a.write_bytes(b'altered')
            return r
        with patch.object(nd.m.lab,'snapshot',return_value={'gpu':'fixture'}),contextlib.redirect_stdout(io.StringIO()):r=nd.run(a,b,p,100,root/'out',runner=runner,check=lambda:[],delay=0,origin='test fixture')
        self.assertEqual(json.loads((root/'out'/'summary.json').read_text()),r);self.assertFalse(r['installed']);return r,calls
    def test_duel_same_fixture(self):
        with tempfile.TemporaryDirectory() as d:
            r,calls=self.fixture(d);self.assertTrue(r['complete']);self.assertTrue(r['decision']['accepted']);self.assertEqual([x[0].name for x in calls],list('abba'));self.assertEqual(len({x[1]['fixture_nonce'] for x in calls}),1);self.assertTrue(all(x[1]['config_override']==calls[0][1]['config_override'] for x in calls));self.assertTrue(all('BASALT_MAX_SWAP_MIB' not in x[1]['launch_env'] for x in calls));self.assertNotIn(calls[0][1]['fixture_nonce'],json.dumps(r));self.assertFalse(nd.decision(r['rows'],{'A':'x','B':'y'},100)['accepted']);self.assertFalse(nd.decision(r['rows'][:3],r['hashes'],100)['accepted'])
    def test_duel_placement_rejected(self):
        with tempfile.TemporaryDirectory() as d:r,_=self.fixture(d,'placement');self.assertTrue(r['complete']);self.assertFalse(r['decision']['accepted'])
    def test_duel_quality_abort(self):
        with tempfile.TemporaryDirectory() as d:r,calls=self.fixture(d,'quality');self.assertFalse(r['complete']);self.assertEqual(len(calls),2)
    def test_duel_changed_binary_abort(self):
        with tempfile.TemporaryDirectory() as d:r,calls=self.fixture(d,'identity');self.assertFalse(r['complete']);self.assertEqual(len(calls),2)
    def test_duel_same_binary_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'a';p.write_bytes(b'a');out=Path(d)/'out'
            with self.assertRaises(ValueError):nd.run(p,p,p,100,out)
            self.assertFalse(out.exists())
    def test_missing_compiler(self):
        with tempfile.TemporaryDirectory() as d,patch.object(rl.shutil,'which',return_value=None):r=rl.run(Path(d)/'out');self.assertFalse(r['complete']);self.assertFalse(r['inference_measured'])
    def test_html_safe(self):
        h=nd.render({'origin':'<script>bad</script>','rows':[]});self.assertNotIn('<script>',h);self.assertIn('&lt;script&gt;',h)
if __name__=='__main__':unittest.main()
