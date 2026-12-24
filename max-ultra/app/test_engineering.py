"""5.4 tests: framing, transport, coverage, diagnostics and retrieval. No GPU."""
import copy
import hashlib
import http.client
import io
import json
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
import deep_benchmark as b
import memory_lab as m
import first_run_test
import support_report as sr
from compare_deep import compare
from evidence_pack import pack,MAX_CHARS
from stream_guard import events,event_batches,strict_json,StreamError
from qwenmax import State,server
from performance import RequestMetrics
from benchmark_ultra import grade

class Chunks:
    def __init__(self,*parts):self.parts=iter(parts)
    def read1(self,n):return next(self.parts,b'')

class FramingTests(unittest.TestCase):
    def test_fragmented_crlf_and_multiline(self):
        raw=b':keep\r\n\r\ndata: {"choices":\r\ndata: []}\r\n\r\ndata: [DONE]\r\n\r\n'
        result=list(events(Chunks(*[raw[i:i+1] for i in range(len(raw))])))
        self.assertEqual(b''.join(x[0] for x in result),raw);self.assertEqual(result[0][1],None)
        self.assertEqual(strict_json(result[1][1]),{'choices':[]});self.assertEqual(result[-1][1],b'[DONE]')
    def test_one_chunk_batch(self):
        frame=b'data: {}\n\n';r=list(event_batches(io.BytesIO(frame*256)))
        self.assertEqual(len(r),1);self.assertEqual(len(r[0]),256);self.assertEqual(b''.join(x[0] for x in r[0]),frame*256)
    def test_incomplete_event(self):
        for raw in (b'data: [DONE]\n',b'data: [DONE]',b': incomplete\n'):
            with self.assertRaises(StreamError):list(events(io.BytesIO(raw)))
    def test_event_and_total_caps(self):
        with self.assertRaises(StreamError):list(events(io.BytesIO(b'data: '+b'x'*50+b'\n\n'),event_limit=32))
        with self.assertRaises(StreamError):list(events(io.BytesIO(b'data: {}\n\n'*10),total_limit=32))
    def test_wall_limit(self):
        with self.assertRaises(StreamError):list(events(io.BytesIO(b'data: {}\n\n'),deadline=0,clock=lambda:1))
    def test_strict_json(self):
        for raw in ('{"a":1,"a":2}','{"a":NaN}','Infinity'):
            with self.assertRaises(ValueError):strict_json(raw)
        self.assertFalse(grade('{"ok":false,"ok":true}',{'ok':True}))
    def test_first_generated_separate_from_visible(self):
        clock=[0];r=RequestMetrics(clock=lambda:clock[0]);clock[0]=1;r.observe_payload(b'{"choices":[{"delta":{"reasoning_content":"r"}}]}');clock[0]=3;r.observe_payload(b'{"choices":[{"delta":{"content":"x"}}]}');self.assertEqual(r.first_generated,1);self.assertEqual(r.first_visible,3)
    def test_malformed_after_visible(self):
        r=RequestMetrics();r.observe_payload(b'{"choices":[{"delta":{"content":"x"}}]}');r.observe_payload(b'invalid');self.assertTrue(r.stream_error)
    def test_conflicting_finish(self):
        r=RequestMetrics();r.observe_payload(b'{"choices":[{"finish_reason":"stop"}]}');r.observe_payload(b'{"choices":[{"finish_reason":"length"}]}');self.assertTrue(r.stream_error)

class HttpFramingTests(unittest.TestCase):
    def setUp(self):
        self.release=threading.Event();self.first_sent=threading.Event();outer=self
        class H(BaseHTTPRequestHandler):
            def log_message(self,*a):pass
            def do_POST(self):
                body=json.loads(self.rfile.read(int(self.headers['Content-Length'])));prompt=body['messages'][-1]['content']
                self.send_response(200)
                if prompt=='jsonerror':
                    self.send_header('Content-Type','application/json');self.end_headers();self.wfile.write(b'{"error":{"message":"fixture"}}');return
                self.send_header('Content-Type','text/event-stream');self.end_headers()
                first=b'data: {"choices":\ndata: [{"delta":{"content":"42"}}]}\n\n'
                self.wfile.write(first);self.wfile.flush();outer.first_sent.set()
                if prompt=='delayed':outer.release.wait(3)
                finish=b'data: {"choices":[{"delta":{},"finish_reason":"stop"}]}\n\n'
                if prompt=='bad':self.wfile.write(b'data: {invalid}\n\n')
                self.wfile.write(finish+b'data: [DONE]\n\n')
        self.backend=ThreadingHTTPServer(('127.0.0.1',0),H);self.gw=server(State(self.backend.server_port),0);self.threads=[]
        for srv in (self.backend,self.gw):
            t=threading.Thread(target=srv.serve_forever,daemon=True);t.start();self.threads.append(t)
    def tearDown(self):
        self.release.set()
        for srv,t in zip((self.gw,self.backend),reversed(self.threads)):srv.shutdown();srv.server_close();t.join(3)
    def connection(self,prompt,stream=True):
        c=http.client.HTTPConnection('127.0.0.1',self.gw.server_port,timeout=2);c.request('POST','/v1/chat/completions',json.dumps({'model':'qwen-base','messages':[{'role':'user','content':prompt}],'stream':stream}),{'Content-Type':'application/json'});return c
    def test_multiline_actual_http(self):
        r=b.stream(self.gw.server_port,{'model':'qwen-base','messages':[{'role':'user','content':'valid'}]},'test');self.assertEqual(r['answer'],'42')
    def test_first_event_not_delayed_for_later_tokens(self):
        c=self.connection('delayed')
        try:
            r=c.getresponse();first=r.readline();second=r.readline();blank=r.readline()
            self.assertIn(b'choices',first);self.assertIn(b'42',second);self.assertEqual(blank,b'\n');self.assertFalse(self.release.is_set());self.release.set();self.assertIn(b'[DONE]',r.read())
        finally:self.release.set();c.close()
    def test_bad_frame_never_receives_done(self):
        c=self.connection('bad')
        try:r=c.getresponse();self.assertNotIn(b'[DONE]',r.read())
        finally:c.close()
    def test_nonstream_error_not_counted_as_success(self):
        c=self.connection('jsonerror',False)
        try:r=c.getresponse();r.read()
        finally:c.close()
        end=time.monotonic()+1
        while time.monotonic()<end and not self.gw.state.count:time.sleep(.01)
        self.assertEqual(self.gw.state.history.summary()['successes'],0);self.assertEqual(self.gw.state.count,1)
    def test_duplicate_client_json_refused(self):
        c=http.client.HTTPConnection('127.0.0.1',self.gw.server_port,timeout=2)
        try:c.request('POST','/v1/chat/completions',b'{"model":"qwen-base","model":"qwen-max","messages":[{"role":"user","content":"x"}]}',{'Content-Type':'application/json'});r=c.getresponse();self.assertEqual(r.status,400);r.read()
        finally:c.close()

class BenchmarkTests(unittest.TestCase):
    def fixture(self):
        protocol={'protocol':b.VERSION,'repeat':2,'modes':['raw'],'cases':[['x','prompt',42]]};matrix=b.expected_matrix(protocol)
        health={'status':'ok','engine':'basalt','version':'5.4.0','context':8192,'upstream_model':'qwen4','instance_id':'a'*32}
        return {'protocol':protocol,'suite_sha256':hashlib.sha256(json.dumps(protocol,ensure_ascii=False,sort_keys=True).encode()).hexdigest(),'completed':True,'runtime_consistent':True,'health_before':dict(health),'health_after':dict(health),'hardware':{'gpu':'NVIDIA RTX 5060','driver':'580.0','ram_total_mib':16384,'vram_total_mib':8192},'results':[{'mode':'raw','repeat_index':rep,'phase':phase,'case':case,'correct':True,'wall_s':1,'error':None} for rep,phase,case in matrix['raw']]}
    def compare_obj(self,d):
        with tempfile.TemporaryDirectory() as root:
            p=Path(root)/'report.json';p.write_text(json.dumps(d));return compare([p])
    def test_coverage_accepts_full_matrix(self):self.assertEqual(len(self.compare_obj(self.fixture())['groups'][0]['eligible_ranked']),1)
    def test_duplicate_cannot_replace_missing(self):
        d=self.fixture();d['results'][-1]=dict(d['results'][0]);self.assertEqual(len(self.compare_obj(d)['excluded']),1)
    def test_runtime_switch_invalidates(self):
        d=self.fixture();d['health_after']['instance_id']='b'*32;self.assertEqual(len(self.compare_obj(d)['excluded']),1)
    def test_legacy_not_ranked(self):
        d=self.fixture();d['protocol']['protocol']=1;d['suite_sha256']=hashlib.sha256(json.dumps(d['protocol'],ensure_ascii=False,sort_keys=True).encode()).hexdigest();self.assertEqual(len(self.compare_obj(d)['excluded']),1)
    def test_bad_hardware_does_not_crash(self):
        d=self.fixture();d['hardware']=['invalid'];self.assertEqual(len(self.compare_obj(d)['excluded']),1)
    def test_nonfinite_calibration_time(self):
        row={'variant':'anchor','passed':len(m.CHECKS),'tool_call_passed':True,'workloads_completed':len(m.WORKLOAD),'workloads_passed':len(m.WORKLOAD),'memory':{'min_available_ram_mib':4000},'workload_seconds':float('inf')};self.assertFalse(m.eligible(row))

class SupportAndEvidenceTests(unittest.TestCase):
    def test_health_probe_cache(self):
        state=State()
        with patch.object(state,'_probe_health',return_value=(True,8192)) as probe:
            self.assertEqual(state.health(),(True,8192));self.assertEqual(state.health(),(True,8192));self.assertEqual(probe.call_count,1)
            state.health_cache=(time.monotonic()-3,True,8192);state.health();self.assertEqual(probe.call_count,2)
    def test_offline_smoke_persists(self):
        with tempfile.TemporaryDirectory() as root:
            with self.assertRaises(RuntimeError):first_run_test.check(reports=Path(root),get=lambda *a,**k:(_ for _ in ()).throw(ConnectionRefusedError('private path')))
            d=json.loads(next(Path(root).glob('first-run-*.json')).read_text());self.assertFalse(d['passed']);self.assertFalse(d['completed']);self.assertNotIn('private path',json.dumps(d))
    def test_smoke_partial_persists(self):
        with tempfile.TemporaryDirectory() as root,patch.object(first_run_test,'trial',return_value={'case':'math','correct':True}),patch.object(first_run_test,'tool_trial',side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):first_run_test.check(reports=Path(root),get=lambda *a,**k:{'status':'ok','engine':'basalt'})
            d=json.loads(next(Path(root).glob('first-run-*.json')).read_text());self.assertFalse(d['completed']);self.assertEqual(len(d['checks']),1)
    def test_support_allowlist_and_partial_model(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);app=root/'app';app.mkdir();cfg=root/'config';cfg.mkdir();models=root/'models'/'Basalt';models.mkdir(parents=True);logs=root/'logs'/('a'*32);logs.mkdir(parents=True)
            (app/'basalt_manifest.json').write_text(json.dumps({'packs':{'2.00':{'name':'pack.basalt'}}}));(models/'pack.basalt.partial').write_bytes(b'x'*17)
            (root/'MAX_LAYOUT.json').write_text('{"version":"5.4.0"}');(cfg/'active.json').write_text(json.dumps({'id':'a'*32,'token':'SECRET'}));(logs/'status.json').write_text(json.dumps({'state':'failed','engine':'basalt','error':'out of memory C:/PRIVATE SECRET','heartbeat':time.time(),'command':['SECRET']}));(cfg/'task-status.json').write_text(json.dumps({'action':'InstallBasalt','state':'failed','message':'curl SECRET','log':'C:/PRIVATE'}));(logs/'engine.log').write_text('PROMPT SECRET')
            r=sr.snapshot(root,hw=lambda:{'gpu':'NVIDIA GeForce RTX 5060','driver':'580.1','serial':'SECRET','ram_total_mib':16384},port_check=lambda p:p==8080);text=json.dumps(r)
            self.assertNotIn('SECRET',text);self.assertNotIn('PRIVATE',text);self.assertNotIn(str(root),text);self.assertEqual(r['service']['error_category'],'memory_pressure');self.assertEqual(r['basalt_packs']['2.00']['partial_file']['bytes'],17);self.assertTrue(r['ports_occupied']['8080'])
    def test_pack_filters_partial_and_duplicates(self):
        def hit(source,match='all_terms',excerpt='text'):return {'source':source,'title':'source','match':match,'excerpt':excerpt}
        d=pack('Basalt memory',lookup=lambda q,n:[hit('a'),hit('a'),hit('partial','partial_terms'),hit('b','all_terms_with_prefix'),hit('c'),hit('d')]);self.assertEqual([x['source'] for x in d['sources']],['a','b','c']);self.assertLessEqual(d['chars'],MAX_CHARS);self.assertNotIn('partial',d['context']);self.assertIn('untrusted data',d['context'])
    def test_pack_budget_and_empty(self):
        d=pack('x',lookup=lambda q,n:[{'source':str(i),'title':'x'*180,'excerpt':'"'*950,'match':'all_terms'} for i in range(6)]);self.assertLessEqual(d['chars'],MAX_CHARS);self.assertLessEqual(len(d['sources']),3)
        self.assertEqual(pack('x',lookup=lambda q,n:[])['context'],'')
    def test_evidence_real_fts(self):
        from ultra_tools import search_knowledge
        with tempfile.TemporaryDirectory() as tmp:
            db=Path(tmp)/'kb';d=pack('Basalt memory',lookup=lambda q,n:search_knowledge(q,n,db));self.assertTrue(d['sources']);self.assertTrue(all(x['match'] in ('all_terms','all_terms_with_prefix') for x in d['sources']))

if __name__=='__main__':unittest.main()
