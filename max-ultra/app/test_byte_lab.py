import hashlib,itertools,json,random,struct,sys,tempfile,unittest
from array import array
from pathlib import Path
LAB=Path(__file__).resolve().parents[1]/'engine_lab';sys.path.insert(0,str(LAB))
import pack_layout as pl
import byte_prefetch as bp
import byte_native_lab as bn
import prefetch_lab as pf
from cache_planner import Trace

RAW=b'# experts v8: (n_expert 3, total 21)\n0 192 192 0 5 192\ne 0 0 192 192 192 2\ne 0 1 192 192 192 5\ne 0 2 192 192 192 2\n1 192 192 9 4 192\n'

def fixture(path,raw=RAW,experts_size=21,wrong_hash=False,overlap=False,version=2):
    start=pl.ALIGN;second=start if overlap else 2*start;length=second+len(raw)
    header=pl.HEADER.pack(b'BASALTMF',version,2,length,0,0,b'\0'*6,b'\0'*32)
    a=pl.SECTION.pack(b'experts',start,experts_size,b'\0'*32,0,b'\0'*15)
    b=pl.SECTION.pack(b'experts.layout',second,len(raw),b'\0'*32 if wrong_hash else hashlib.sha256(raw).digest(),0,b'\0'*15)
    with path.open('wb') as f:f.write((header+a+b).ljust(pl.HEADER_BYTES,b'\0'));f.seek(second);f.write(raw)

class PackTests(unittest.TestCase):
    def test_v8(self):
        x=pl.parse_layout(RAW,2,3,21);self.assertEqual(x.sizes,((2,5,2),(4,4,4)));self.assertEqual(x.slot_bytes,(5,4));self.assertEqual(x.total,21)
    def test_v5_uniform(self):
        x=pl.parse_layout(b'# experts v5: (n_expert 2, total 10)\n0 1 1 0 2\n1 1 1 4 3\n',2,2,10);self.assertEqual(x.sizes,((2,2),(3,3)))
    def test_pack_v2_v3(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'fake.basalt'
            for version in (2,3):
                fixture(p,version=version);before=hashlib.sha256(p.read_bytes()).digest();x,meta=pl.inspect_pack(p,2,3);self.assertEqual(x.total,21);self.assertFalse(meta['full_weight_hash_checked']);self.assertEqual(meta['pack_version'],version);self.assertEqual(hashlib.sha256(p.read_bytes()).digest(),before)
    def test_bad_layout(self):
        cases=[RAW.replace(b'n_expert 3',b'n_expert 4'),RAW.replace(b'v8',b'v9'),RAW.replace(b'9 4',b'8 4'),RAW.replace(b'total 21',b'total 22'),RAW.replace(b'e 0 2',b'e 0 1'),RAW.replace(b'e 0 2 192 192 192 2\n',b''),RAW.replace(b'0 5 192',b'0 6 192'),RAW.replace(b'192 2\n',b'192 -2\n'),RAW.replace(b'1 192 192 9 4 192\n',b'')]
        for raw in cases:
            with self.subTest(raw=raw),self.assertRaises(ValueError):pl.parse_layout(raw,2,3,21)
    def test_bad_pack(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'fake.basalt'
            for kw in ({'wrong_hash':True},{'overlap':True},{'experts_size':20},{'version':4}):
                fixture(p,**kw)
                with self.assertRaises(ValueError):pl.inspect_pack(p,2,3)
            fixture(p);p.write_bytes(p.read_bytes()[:-1]);
            with self.assertRaises(ValueError):pl.inspect_pack(p,2,3)

class ByteTests(unittest.TestCase):
    def test_choose_reference(self):
        r=random.Random(600)
        for _ in range(600):
            c=[]
            for i in range(r.randrange(9)):
                b=r.randrange(1,100);c.append(bp.Candidate(i,r.randrange(65536),b,b+r.randrange(20),r.randrange(1,100)))
            credit,stage,idle,slots=r.randrange(300),r.randrange(300),r.randrange(300),r.randrange(9)
            valid=[]
            for mask in range(1<<len(c)):
                picked=[x for i,x in enumerate(c) if mask>>i&1];b=sum(x.size for x in picked);s=sum(x.stage for x in picked);t=sum(x.ns for x in picked)
                if len(picked)<=slots and b<=credit and s<=stage and t<=idle:valid.append((sum(x.probability*x.ns for x in picked),-b,-t,-mask))
            self.assertEqual(bp.choose(c,credit,stage,idle,slots),-max(valid)[3])
    def test_limits(self):
        c=[bp.Candidate(0,65535,10,16,30),bp.Candidate(1,65535,3,8,7)]
        self.assertEqual(bp.choose(c,3,8,7,2),2);self.assertEqual(bp.choose(c,13,24,0,2),0);self.assertEqual(bp.choose(c,13,24,37,2),3);self.assertEqual(bp.choose(c,0,24,37,2),0)
        with self.assertRaises(ValueError):bp.choose(c+c,50,50,50,2)
    def test_link(self):
        l=bp.Link(10_000_000_000,3000,180_000,2**21,256);self.assertEqual(l.duration(10000),4000);self.assertEqual(l.allocation(257),512)
        with self.assertRaises(ValueError):bp.Link(0,1,1,1)
    def test_prefix_guard_and_accounting(self):
        t=pf.synthetic(23,100,.9,geometry=(1,32,8));m=pf.fit_trace(t);s=[[1+i*3 for i in range(32)]];link=bp.Link(1000000000,1,2000,2048,16)
        for n in range(1,101):
            x=Trace(1,32,8,[array('H',t.data[0][:n*8])],'t');r=bp.evaluate(x,m,[set()],s,2,link,'previous',0)
            self.assertLessEqual(r['extra_bytes'],r['baseline_bytes']//20);self.assertEqual(r['issued_bytes'],r['extra_bytes']+r['useful_bytes']);self.assertEqual(r['total_bytes'],r['baseline_bytes']+r['extra_bytes']);self.assertLessEqual(r['peak_stage_bytes_per_layer'],link.stage_bytes)
    def test_deadline_zero(self):
        t=pf.synthetic(1,80,geometry=(1,32,8));r=bp.evaluate(t,pf.fit_trace(t),[set()],[[1]*32],2,bp.Link(1000,1,0,32),'previous',0);self.assertEqual(r['issued_bytes'],0)
    def test_gate_and_report(self):
        r=json.loads((LAB/'evidence/byte_demo_6.0.json').read_text());self.assertTrue(r['cases']['persistent']['proxy_gate_pass']);self.assertFalse(r['cases']['unpredictable']['proxy_gate_pass']);self.assertFalse(r['cases']['domain_shift']['proxy_gate_pass']);self.assertTrue(all(x['traffic_increase']<=.05 for c in r['cases'].values() for x in c['holdouts']));self.assertTrue(any(x['count_guard']['traffic_increase']>.05 for x in r['cases']['unpredictable']['holdouts']));r['source']='<script>bad</script>';self.assertNotIn('<script>',bp.render(r))
    def test_holdout_independence(self):
        g=(1,32,8);t=pf.synthetic(11,80,geometry=g);a=pf.synthetic(12,80,geometry=g);b=pf.synthetic(13,80,geometry=g);c=pf.synthetic(14,80,0,geometry=g);o=list(itertools.product(range(1),range(32)));s=[[100]*32];l=bp.Link(1000000000,1,1000,1000)
        x=bp.analyze(t,[a,b],o,5,s,l);y=bp.analyze(t,[c,b],o,5,s,l);self.assertEqual(x['selection'],y['selection'])
        with self.assertRaises(ValueError):bp.analyze(t,[a,a],o,5,s,l)
    def test_native_reports(self):
        for cc in ('gcc','clang'):bn.validate(json.loads((LAB/'evidence'/f'byte_{cc}.json').read_text()))
