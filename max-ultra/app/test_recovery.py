import http.client,json,tempfile,threading,unittest
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
import deep_benchmark as b
import memory_lab as m
import performance as p
from backend_config import make_config
from qwenmax import server,State,install_config

class ConfigTests(unittest.TestCase):
    def test_upstream_default(self):
        with tempfile.TemporaryDirectory() as d:
            src=Path(d)/'original.json'; dst=Path(d)/'runtime.json'; args=['--model','model.gguf','--kv','q8_0']
            src.write_text(json.dumps({'args':args,'host':'0.0.0.0'})); r=make_config(src,dst)
            self.assertEqual(r['args'],args);self.assertEqual(r['host'],'127.0.0.1');self.assertEqual(json.loads(src.read_text())['host'],'0.0.0.0')
    def test_explicit_ple_modes(self):
        with tempfile.TemporaryDirectory() as d:
            src=Path(d)/'src.json';dst=Path(d)/'dst.json';src.write_text(json.dumps({'args':['--model','x','--ple-direct','--ple-mmap']}))
            self.assertEqual(make_config(src,dst,'mapped')['args'],['--model','x']);self.assertEqual(make_config(src,dst,'direct')['args'],['--model','x','--ple-direct'])
    def test_authenticated_backend_refused(self):
        with tempfile.TemporaryDirectory() as d:
            src=Path(d)/'src.json';dst=Path(d)/'dst.json';src.write_text(json.dumps({'args':['--model','x'],'api_key':'secret'}));dst.write_text('preserve')
            with self.assertRaises(ValueError):make_config(src,dst)
            self.assertEqual(dst.read_text(),'preserve')
    def test_config_symlink(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);target=root/'real';target.write_text('{}')
            try:(root/'opencode.json').symlink_to(target)
            except OSError:self.skipTest('Symlink unavailable')
            with self.assertRaises(ValueError):install_config(root,2,8090,8192,'')
            self.assertEqual(target.read_text(),'{}')
    def test_cpu_candidates(self):
        for name,value in [('cpu0',0),('cpu03',.3),('cpu06',.6)]:
            self.assertEqual(m.configuration('x',name)['models'][0]['prefill-cpu-share'],value)
        self.assertEqual(m.configuration('x','dmtp8')['models'][0]['spec'],8)
    def test_history_quantile(self):
        h=p.History()
        for n in range(1,21):h.add({'ok':True,'seconds':n,'first_visible_s':n/10})
        self.assertEqual(h.summary()['p95_wall_s'],19);self.assertEqual(h.summary()['p95_visible_s'],1.9)
    def test_stream_error_metrics(self):
        x=p.RequestMetrics();x.observe(b'data: {"choices":[{"delta":{"content":"ok"}}]}\n');x.observe(b'data: {"error":{"message":"fail"}}\n');self.assertTrue(x.stream_error)

class Fake(BaseHTTPRequestHandler):
    def log_message(self,*a):pass
    def do_GET(self):
        raw=b'{"status":"ok","loaded":true,"max_context":8192}';self.send_response(200);self.send_header('Content-Type','application/json');self.end_headers();self.wfile.write(raw)
    def do_POST(self):
        req=json.loads(self.rfile.read(int(self.headers['Content-Length']))); last=req['messages'][-1];prompt=last.get('content') or ''
        def delta(d,finish=None):return {'choices':[{'index':0,'delta':d,'finish_reason':finish}]}
        frames=[delta({'role':'assistant'}),delta({'reasoning_content':'thinking'})]
        if 'lookup_record' in prompt and req.get('tool_choice')!='none':
            frames+= [delta({'tool_calls':[{'index':0,'id':'call_1','type':'function','function':{'name':'lookup_record','arguments':'{"id":'}}]}),delta({'tool_calls':[{'index':0,'function':{'arguments':'"A17"}'}}]}),delta({},'tool_calls')]
        else:
            result=json.loads(prompt)['value'] if last['role']=='tool' else '42'
            frames+=[delta({'content':result}),delta({},'stop')]
        if prompt=='stream_error':frames.append({'error':{'message':'fixture'}})
        frames.append({'choices':[],'usage':{'completion_tokens':3,'prompt_tokens':10},'timings':{'predicted_per_second':42}})
        self.send_response(200);self.send_header('Content-Type','text/event-stream');self.end_headers()
        try:
            for frame in frames:self.wfile.write(('data: '+json.dumps(frame)+'\n\n').encode())
            if prompt!='truncated':self.wfile.write(b'data: [DONE]\n\n')
        except (ConnectionResetError,BrokenPipeError):
            if prompt!='stream_error':raise  # The gateway intentionally closes an error stream early.

class HTTPTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.backend=ThreadingHTTPServer(('127.0.0.1',0),Fake);cls.gw=server(State(cls.backend.server_port),0)
        cls.threads=[]
        for s in (cls.backend,cls.gw):
            t=threading.Thread(target=s.serve_forever,daemon=True);t.start();cls.threads.append(t)
    @classmethod
    def tearDownClass(cls):
        for s,t in zip((cls.backend,cls.gw),cls.threads):s.shutdown();s.server_close();t.join()
    def ask(self,prompt):return b.stream(self.gw.server_port,{'model':'qwen-base','messages':[{'role':'user','content':prompt}]},'test')
    def test_stream_through_gateway(self):
        r=self.ask('regular');self.assertEqual(r['answer'],'42');self.assertEqual(r['completion_tokens'],3);self.assertEqual(r['native_decode_tps'],42);self.assertGreaterEqual(r['first_visible_s'],r['first_generated_s']-.001)
    def test_truncated_rejected(self):
        with self.assertRaises(RuntimeError):self.ask('truncated')
    def test_stream_error_rejected(self):
        with self.assertRaises(RuntimeError):self.ask('stream_error')
    def test_tool_roundtrip_actual_http(self):
        r=b.tool_trial(self.gw.server_port,'qwen-base','tool','',secret_value='731927');self.assertTrue(r['correct'],r);self.assertEqual(len(r['rounds']),2);self.assertNotIn('731927',json.dumps(r))
    def test_memory_lab_truncated_rejected(self):
        with self.assertRaises(RuntimeError):m.ask(self.backend.server_port,'truncated')
    def test_http_framing(self):
        c=http.client.HTTPConnection('127.0.0.1',self.gw.server_port,timeout=5)
        try:
            c.putrequest('POST','/v1/chat/completions');c.putheader('Content-Type','application/json');c.putheader('Content-Length','2');c.putheader('Content-Length','2');c.endheaders(b'{}');r=c.getresponse();self.assertEqual(r.status,400);r.read()
        finally:c.close()

class ScoringTests(unittest.TestCase):
    def test_duplicate_tool_key(self):
        result={'finish':'tool_calls','answer':'','tool_calls':[{'id':'x','type':'function','function':{'name':'lookup_record','arguments':'{"id":"A17","id":"A17"}'}}]};self.assertFalse(b.tool_valid(result,'A17'))
    def test_quality_gate(self):
        rows=[{'mode':'raw','correct':True,'wall_s':5,'error':None},{'mode':'fast','correct':False,'wall_s':1,'error':None}]
        self.assertEqual(b.summarize(rows,{'raw':1,'fast':1})['winner'],'raw');self.assertIsNone(b.summarize(rows,{'raw':2,'fast':1})['winner'])
    def test_quality_gate_error_and_nonfinite(self):
        for v in [float('nan'),float('inf'),0,-1,None]:self.assertIsNone(b.summarize([{'mode':'raw','correct':True,'wall_s':v}],{'raw':1})['winner'])
    def test_wrong_finish(self):
        def request(*args):return {'finish':'length','answer':'42','tool_calls':[],'wall_s':.1}
        self.assertFalse(b.trial(1,'raw',('x','prompt',42),'x','',requester=request)['correct'])
    def test_wrong_tool_result(self):
        def request(port,body,*args):
            if body.get('tool_choice')=='none':return {'finish':'stop','answer':'0','tool_calls':[]}
            return {'finish':'tool_calls','answer':'','tool_calls':[{'id':'x','type':'function','function':{'name':'lookup_record','arguments':'{"id":"A17"}'}}]}
        self.assertFalse(b.tool_trial(1,'raw','session','',requester=request)['correct'])
    def test_distribution(self):self.assertEqual(b.distribution([1,2,3,None,True]),{'n':3,'p50':2,'p95':3})

class CompareTests(unittest.TestCase):
    def fixture(self,correct=True,complete=True,hardware=True):
        import hashlib
        protocol={'protocol':b.VERSION,'repeat':1,'cases':[['x','prompt',42]],'modes':['raw']}
        digest=hashlib.sha256(json.dumps(protocol,ensure_ascii=False,sort_keys=True).encode()).hexdigest()
        health={'status':'ok','engine':'basalt','version':'test','context':8192,'upstream_model':'qwen4','instance_id':'fixture'}
        return {'protocol':protocol,'suite_sha256':digest,'completed':complete,'runtime_consistent':True,'health_before':health,'health_after':health,'hardware':{'gpu':'fixture','driver':'fixture','ram_total_mib':16384,'vram_total_mib':8192} if hardware else {},'results':[{'mode':'raw','correct':correct,'wall_s':1,'error':None,'repeat_index':rep,'phase':phase,'case':case} for rep,phase,case in b.expected_matrix(protocol)['raw']]}
    def test_compare_quality(self):
        from compare_deep import compare
        with tempfile.TemporaryDirectory() as d:
            paths=[]
            for i,correct in enumerate((True,False)):
                p=Path(d)/str(i);p.write_text(json.dumps(self.fixture(correct)));paths.append(p)
            r=compare(paths);self.assertEqual(len(r['groups']),1);self.assertEqual(len(r['groups'][0]['eligible_ranked']),1);self.assertEqual(len(r['groups'][0]['ineligible']),1)
    def test_compare_refuses_partial_and_unknown_hardware(self):
        from compare_deep import compare
        with tempfile.TemporaryDirectory() as d:
            paths=[]
            for i,obj in enumerate((self.fixture(complete=False),self.fixture(hardware=False))):
                p=Path(d)/str(i);p.write_text(json.dumps(obj));paths.append(p)
            r=compare(paths);self.assertEqual(r['groups'],[]);self.assertEqual(len(r['excluded']),2)
