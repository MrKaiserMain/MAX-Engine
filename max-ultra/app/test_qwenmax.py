import copy, http.client, json, queue, socket, tempfile, threading, time, unittest
from unittest.mock import patch
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from qwenmax import prepare, POLICY, VERSION, config, install_config, State, GatewayServer, MAX_REJECT_WORKERS, server, dump
from backend_config import make_config
from benchmark import grade, CASES, run, TOOL

class Mock(BaseHTTPRequestHandler):
    seen=[]
    def log_message(self,*a):pass
    def reply(self,status,data,ct='application/json'):
        raw=data if isinstance(data,bytes) else dump(data)
        self.send_response(status);self.send_header('Content-Type',ct);self.send_header('Content-Length',str(len(raw)));self.end_headers();self.wfile.write(raw)
    def do_GET(self):self.reply(200,{'status':'ok','max_context':16384,'model':'mock'})
    def do_POST(self):
        data=json.loads(self.rfile.read(int(self.headers['Content-Length'])));self.seen.append(data)
        last=data['messages'][-1].get('content','')
        if last=='error':return self.reply(422,{'error':{'message':'mock error'}})
        if last=='wait':time.sleep(.45)
        if data.get('stream'):
            lines=[{'choices':[{'delta':{'role':'assistant','reasoning_content':'analysis'},'finish_reason':None}]},{'choices':[{'delta':{'tool_calls':[{'index':0,'id':'x','type':'function','function':{'name':'lookup_price','arguments':'{"id":"A17"}'}}]} ,'finish_reason':None}]},{'choices':[{'delta':{},'finish_reason':'tool_calls'}]}] if data.get('tools') else [{'choices':[{'delta':{'content':'Привет'},'finish_reason':None}]},{'choices':[{'delta':{},'finish_reason':'stop'}]}]
            return self.reply(200,b''.join(b'data: '+dump(x)+b'\n\n' for x in lines)+b'data: [DONE]\n\n','text/event-stream')
        m={'role':'assistant','content':'4969'}; finish='stop'
        if data.get('tools'):m.update(content=None,tool_calls=[{'id':'x','type':'function','function':{'name':'lookup_price','arguments':'{"id":"A17"}'}}]);finish='tool_calls'
        self.reply(200,{'model':'mock','choices':[{'message':m,'finish_reason':finish}],'usage':{'completion_tokens':2}})

def serve(s):
    threading.Thread(target=s.serve_forever,daemon=True).start();return s

class ConnectionLimitTests(unittest.TestCase):
    def test_limit_and_recovery(self):
        started=queue.Queue();release=threading.Event()
        class H(BaseHTTPRequestHandler):
            def log_message(self,*a):pass
            def do_GET(self):
                started.put(True)
                if not release.wait(10):raise RuntimeError('fixture timed out')
                self.send_response(200);self.send_header('Content-Length','0');self.end_headers()
        srv=GatewayServer(('127.0.0.1',0),H,max_connections=2)
        thread=threading.Thread(target=srv.serve_forever,daemon=True);thread.start()
        def conn():return http.client.HTTPConnection('127.0.0.1',srv.server_port,timeout=10)
        clients=[conn(),conn()]
        try:
            for c in clients:c.request('GET','/')
            for _ in clients:started.get(timeout=10)
            c=conn()
            try:
                c.request('GET','/');r=c.getresponse()
                self.assertEqual(r.status,503);self.assertEqual(r.getheader('Retry-After'),'1')
                self.assertEqual(json.loads(r.read())['error']['message'],'Gateway connection limit reached')
                self.assertTrue(started.empty())
            finally:c.close()
            release.set()
            for c in clients:
                r=c.getresponse();self.assertEqual(r.status,200);r.read()
            self.assertTrue(srv._connection_slots.acquire(timeout=10));srv._connection_slots.release()
            c=conn()
            try:c.request('GET','/');r=c.getresponse();self.assertEqual(r.status,200);r.read()
            finally:c.close()
        finally:
            release.set()
            for c in clients:c.close()
            srv.shutdown();srv.server_close();thread.join(timeout=10)
    def test_rejection_budget_is_bounded(self):
        with GatewayServer(('127.0.0.1',0),BaseHTTPRequestHandler,max_connections=1) as srv:
            srv._connection_slots.acquire()
            for _ in range(MAX_REJECT_WORKERS):srv._rejection_slots.acquire()
            a,b=socket.socketpair()
            try:
                b.settimeout(5)
                with patch.object(threading,'Thread') as start:
                    srv.process_request(a,('127.0.0.1',1))
                    start.assert_not_called()
                self.assertEqual(b.recv(1),b'')
            finally:
                a.close();b.close()
                for _ in range(MAX_REJECT_WORKERS):srv._rejection_slots.release()
                srv._connection_slots.release()
    def test_exclusive_listener(self):
        with GatewayServer(('127.0.0.1',0),BaseHTTPRequestHandler) as srv:
            with self.assertRaises(OSError):
                with GatewayServer(('127.0.0.1',srv.server_port),BaseHTTPRequestHandler):pass
    def test_invalid_limit(self):
        for n in (0,-1,True,1.5):
            with self.assertRaises(ValueError):GatewayServer(('127.0.0.1',0),BaseHTTPRequestHandler,max_connections=n)
    def test_thread_start_failure_releases_slot(self):
        with GatewayServer(('127.0.0.1',0),BaseHTTPRequestHandler,max_connections=1) as srv:
            with patch.object(ThreadingHTTPServer,'process_request',side_effect=RuntimeError('fixture')):
                with self.assertRaises(RuntimeError):srv.process_request(None,('127.0.0.1',1))
            self.assertTrue(srv._connection_slots.acquire(blocking=False))
            srv._connection_slots.release()


class GatewayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.backend=serve(ThreadingHTTPServer(('127.0.0.1',0),Mock))
        cls.gw=serve(server(State(cls.backend.server_port,'strata',16384,'secret'),0)); cls.port=cls.gw.server_port
    @classmethod
    def tearDownClass(cls):
        for s in (cls.gw,cls.backend):s.shutdown();s.server_close()
    def req(self,method,path,body=None,headers=None):
        h={'Authorization':'Bearer secret','Content-Type':'application/json'};h.update(headers or {});c=http.client.HTTPConnection('127.0.0.1',self.port,timeout=5)
        try:c.request(method,path,body=dump(body) if body is not None else None,headers=h);r=c.getresponse();return r.status,r.read(),r.getheader('Content-Type')
        finally:c.close()
    def body(self,**kwargs):return dict(model='qwen-max',messages=[{'role':'user','content':'audit'}],**kwargs)
    def test_baseline_transparent(self):
        b={'model':'qwen-base','messages':[{'role':'system','content':'test'},{'role':'user','content':'x'}],'tools':[TOOL],'temperature':0};before=copy.deepcopy(b);r,e=prepare(b,'strata');self.assertEqual(b,before);self.assertEqual(r,{**b,'model':'strata'});self.assertEqual(e,'base')
    def test_adaptive(self):
        for text,effort in [('привет','low'),('аудит архитектуры','xhigh'),('напиши функцию','high')]:
            r,_=prepare({'model':'qwen-max','messages':[{'role':'user','content':text}]},'strata');self.assertEqual(r['reasoning_effort'],effort)
    def test_tools_not_fast_routed(self):
        r,_=prepare({'model':'qwen-max','messages':[{'role':'user','content':'привет'}],'tools':[TOOL]},'strata');self.assertEqual(r['reasoning_effort'],'high')
    def test_client_settings_preserved(self):
        b=self.body(reasoning_effort='off',temperature=.2,max_tokens=99,tools=[TOOL]);r,_=prepare(b,'strata');self.assertEqual(r['reasoning_effort'],'off');self.assertEqual(r['temperature'],.2);self.assertEqual(r['max_tokens'],99);self.assertEqual(r['tools'],[TOOL])
    def test_structured_system_preserved(self):
        messages=[{'role':'system','content':[{'type':'text','text':'existing'}]},{'role':'user','content':'test'}];r,_=prepare({'model':'qwen-max','messages':messages},'strata');self.assertEqual(r['messages'],messages)
    def test_system_append_once_and_tool_history(self):
        messages=[{'role':'system','content':'existing'},{'role':'user','content':'test'},{'role':'assistant','content':None,'tool_calls':[{'id':'1'}]},{'role':'tool','tool_call_id':'1','content':'42'}];r,_=prepare({'model':'qwen-max','messages':messages},'strata');self.assertEqual(r['messages'][1:],messages[1:]);self.assertEqual(r['messages'][0]['content'],'existing\n\n'+POLICY)
        r['model']='qwen-max';r2,_=prepare(r,'strata');self.assertEqual(r2['messages'][0]['content'].count(POLICY),1)
    def test_health(self):
        d=json.loads(self.req('GET','/health')[1])
        self.assertEqual((d['status'],d['version'],d['gateway_port'],d['backend_port']),('ok',VERSION,self.port,self.backend.server_port))
    def test_models(self):self.assertEqual(len(json.loads(self.req('GET','/v1/models')[1])['data']),4)
    def test_dashboard(self):self.assertIn(b'Qwen MAX',self.req('GET','/')[1])
    def test_auth(self):self.assertEqual(self.req('POST','/v1/chat/completions',self.body(),{'Authorization':'Bearer wrong'})[0],401)
    def test_non_ascii_auth(self):
        for method,path,body in [('GET','/v1/models',None),('POST','/v1/chat/completions',self.body())]:
            with self.subTest(method=method):
                status,raw,_=self.req(method,path,body,{'Authorization':'Bearer caf\xe9'})
                self.assertEqual(status,401)
                self.assertEqual(json.loads(raw)['error']['message'],'Bearer token required')
        self.assertEqual(self.req('GET','/v1/models')[0],200)
    def test_duplicate_auth(self):
        for values in [('Bearer secret','Bearer wrong'),('Bearer wrong','Bearer secret'),('Bearer secret','Bearer secret')]:
            with self.subTest(values=values):
                c=http.client.HTTPConnection('127.0.0.1',self.port,timeout=5)
                try:
                    c.putrequest('GET','/v1/models')
                    for value in values:c.putheader('Authorization',value)
                    c.endheaders()
                    r=c.getresponse();self.assertEqual(r.status,401);r.read()
                finally:c.close()
        self.assertEqual(self.req('GET','/v1/models')[0],200)
    def test_early_rejection_with_large_body(self):
        body=self.body();body['messages'][-1]['content']='x'*270000
        self.assertEqual(self.req('POST','/v1/chat/completions',body,{'Authorization':'Bearer wrong'})[0],401)
        self.assertEqual(self.req('GET','/v1/models')[0],200)
    def test_origin(self):self.assertEqual(self.req('POST','/v1/chat/completions',self.body(),{'Origin':'https://external.test'})[0],403)
    def test_host(self):self.assertEqual(self.req('GET','/health',headers={'Host':'external.test'})[0],403)
    def test_bad_path(self):self.assertEqual(self.req('GET','/admin')[0],404)
    def test_bad_model(self):
        for model in ('bad',[],None):
            b=self.body();b['model']=model;self.assertEqual(self.req('POST','/v1/chat/completions',b)[0],400)
    def test_bad_messages(self):self.assertEqual(self.req('POST','/v1/chat/completions',{'model':'qwen-max','messages':[]})[0],400)
    def test_json_content(self):self.assertEqual(self.req('POST','/v1/chat/completions',self.body(),{'Content-Type':'text/plain'})[0],415)
    def test_chat(self):
        status,raw,_=self.req('POST','/v1/chat/completions',self.body());self.assertEqual(status,200);self.assertEqual(json.loads(raw)['choices'][0]['message']['content'],'4969')
    def test_stream(self):
        status,raw,ct=self.req('POST','/v1/chat/completions',self.body(stream=True));self.assertEqual(status,200);self.assertIn('text/event-stream',ct);self.assertIn('Привет'.encode(),raw);self.assertTrue(raw.endswith(b'data: [DONE]\n\n'))
    def test_stream_tools_and_reasoning(self):
        status,raw,_=self.req('POST','/v1/chat/completions',self.body(stream=True,tools=[TOOL]));self.assertEqual(status,200);self.assertIn(b'tool_calls',raw);self.assertIn(b'reasoning_content',raw);self.assertIn(b'A17',raw)
    def test_nonstream_tools(self):
        status,raw,_=self.req('POST','/v1/chat/completions',self.body(tools=[TOOL]));self.assertEqual(status,200);self.assertEqual(json.loads(raw)['choices'][0]['message']['tool_calls'][0]['function']['name'],'lookup_price')
    def test_upstream_error(self):
        b=self.body();b['messages'][-1]['content']='error';self.assertEqual(self.req('POST','/v1/chat/completions',b)[0],422)
    def test_busy(self):
        self.assertTrue(self.gw.state.gate.acquire(timeout=1))
        try:self.assertEqual(self.req('POST','/v1/chat/completions',self.body())[0],429)
        finally:self.gw.state.gate.release()
    def test_benchmark_mock(self):
        self.assertTrue(run(self.port,'qwen-max',CASES[0],'secret')['correct']);self.assertTrue(run(self.port,'qwen-max',('tool','tool',''),'secret')['correct'])
    def test_completed_response_validation_and_recovery(self):
        bad={
            'bad-json':b'{',
            'duplicate':b'{"choices":[],"choices":[{"message":{},"finish_reason":"stop"}]}',
            'nonfinite':b'{"choices":[{"message":{},"finish_reason":"stop"}],"usage":{"total_tokens":NaN}}',
            'overflow':b'{"choices":[{"message":{},"finish_reason":"stop"}],"timings":{"prompt_ms":1e999}}',
            'invalid-utf8':b'{"choices":[{"message":{"content":"\xff"},"finish_reason":"stop"}]}',
            'array':b'[]',
            'no-choices':b'{}',
            'bad-choice':b'{"choices":[null]}',
            'bad-message':b'{"choices":[{"message":null,"finish_reason":"stop"}]}',
            'missing-finish':b'{"choices":[{"message":{}}]}',
            'error-200':b'{"error":{"message":"private fixture"}}',
        }
        good=' {"choices":[{"message":{"content":"Привет"},"finish_reason":"stop"}]} \n'.encode()
        mixed=b'{"choices":[{"message":{},"finish_reason":"stop"},{"message":{},"finish_reason":"length"}]}'
        error=b'{"error":{"message":"fixture"}}'
        class H(BaseHTTPRequestHandler):
            def log_message(self,*a):pass
            def do_POST(self):
                req=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                name=req['messages'][-1]['content']
                status=422 if name=='upstream-error' else 200
                ct='text/plain' if name=='wrong-type' else 'application/json'
                raw=bad.get(name,{'mixed':mixed,'upstream-error':error}.get(name,good))
                self.send_response(status);self.send_header('Content-Type',ct)
                self.send_header('Content-Length',str(len(raw)));self.end_headers();self.wfile.write(raw)
        backend=serve(ThreadingHTTPServer(('127.0.0.1',0),H))
        gw=serve(server(State(backend.server_port),0))
        def ask(name):
            c=http.client.HTTPConnection('127.0.0.1',gw.server_port,timeout=5)
            try:
                c.request('POST','/v1/chat/completions',dump({'model':'qwen-base','messages':[{'role':'user','content':name}]}),{'Content-Type':'application/json'})
                r=c.getresponse();return r.status,r.read()
            finally:c.close()
        try:
            for name in (*bad,'wrong-type'):
                with self.subTest(name=name):
                    status,raw=ask(name);self.assertEqual(status,502)
                    self.assertEqual(json.loads(raw)['error']['message'],'Invalid final completion from local engine')
            self.assertEqual(ask('upstream-error'),(422,error))
            self.assertEqual(ask('valid'),(200,good))
            self.assertEqual(ask('mixed'),(200,mixed))
            self.assertTrue(gw.state.gate.acquire(timeout=5))
            try:
                summary=gw.state.history.summary()
                self.assertEqual(summary['successes'],2)
                self.assertEqual(summary['window'],len(bad)+4)
                self.assertEqual(summary['last']['finish'],'mixed')
            finally:gw.state.gate.release()
            with patch.object(gw.state,'connect',side_effect=OSError('fixture')):
                self.assertEqual(ask('valid')[0],502)
                self.assertTrue(gw.state.gate.acquire(timeout=5))
                gw.state.gate.release()
            self.assertFalse(gw.state.generating.is_set())
            self.assertEqual(ask('valid'),(200,good))
        finally:
            for s in (gw,backend):s.shutdown();s.server_close()
    def test_offline(self):
        s=serve(server(State(1),0));c=http.client.HTTPConnection('127.0.0.1',s.server_port,timeout=5)
        try:c.request('POST','/v1/chat/completions',dump(self.body()),{'Content-Type':'application/json'});r=c.getresponse();self.assertEqual(r.status,502);r.read()
        finally:c.close();s.shutdown();s.server_close()

class ConfigTests(unittest.TestCase):
    def test_versions(self):
        for ver,key in [(1,'provider'),(2,'providers')]:
            c=config(ver,8090,16384,'');self.assertIn('qwenmax',c[key]);self.assertEqual(c[key]['qwenmax']['models']['qwen-max']['limit']['context'],16384);self.assertNotIn('model',c)
    def test_new_config_and_idempotent(self):
        with tempfile.TemporaryDirectory() as d:
            p,b=install_config(d,2,8090,16384,'');self.assertTrue(p.exists());self.assertIsNone(b);p2,b2=install_config(d,2,8090,16384,'');self.assertEqual(p,p2);self.assertIsNone(b2)
    def test_merge_backup(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'opencode.json';orig=b'{"model":"other/test","providers":{"other":{}},"custom":42}';p.write_bytes(orig);p,b=install_config(d,2,8090,16384,'');self.assertEqual(b.read_bytes(),orig);c=json.loads(p.read_bytes());self.assertEqual(c['model'],'other/test');self.assertEqual(c['custom'],42);self.assertIn('other',c['providers'])
    def test_jsonc_no_overwrite(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'opencode.jsonc';p.write_text('// comment\n{}');with_error=lambda:install_config(d,2,8090,16384,'');self.assertRaises(ValueError,with_error);self.assertFalse((Path(d)/'opencode.json').exists())
    def test_invalid_or_mismatched_no_overwrite(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'opencode.json';p.write_text('{"provider":{}}');self.assertRaises(ValueError,install_config,d,2,8090,16384,'');self.assertEqual(p.read_text(),'{"provider":{}}')
    def test_engine_copy(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'original.json';q=Path(d)/'new.json';orig={'args':['--model','foo.gguf','--kv','q8_0','--ple-mmap'],'host':'0.0.0.0','custom':1};p.write_text(json.dumps(orig));r=make_config(p,q,'direct');self.assertEqual(json.loads(p.read_text()),orig);self.assertEqual(r['args'],['--model','foo.gguf','--kv','q8_0','--ple-direct']);self.assertEqual(r['host'],'127.0.0.1');self.assertEqual(r['custom'],1);self.assertRaises(ValueError,make_config,p,p)
    def test_engine_mapped(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'original.json';q=Path(d)/'new.json';p.write_text(json.dumps({'args':['--model','foo','--ple-direct']}));r=make_config(p,q,'mapped');self.assertNotIn('--ple-direct',r['args'])
    def test_grade(self):self.assertTrue(grade('[1, 9]','[1,9]'));self.assertFalse(grade('true','1'));self.assertFalse(grade('wrong','6'))
if __name__=='__main__':unittest.main(verbosity=2)
