import copy, http.client, json, os, re, subprocess, sys, tempfile, threading, time, unittest
from pathlib import Path
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from unittest.mock import patch
import performance as p, compact_mcp as c, session_bench as b, ultra_connect as u, memory_lab as m
from qwenmax import server,State,dump
from ultra_tools import TOOLS

class MetricsTests(unittest.TestCase):
    def test_metrics_and_privacy(self):
        now=[0.0]; x=p.RequestMetrics(123,lambda:now[0]);now[0]=1
        x.observe(b'data: {"choices":[{"delta":{"reasoning_content":"private text"},"finish_reason":null}]}\n')
        self.assertIsNone(x.first_visible);now[0]=2
        x.observe(b'data: {"choices":[{"delta":{"content":"private answer"},"finish_reason":null}]}\n');now[0]=3
        x.observe(b'data: {"choices":[{"delta":{},"finish_reason":"stop"}],"usage":{"prompt_tokens":100,"completion_tokens":9,"prompt_tokens_details":{"cached_tokens":80}},"timings":{"predicted_per_second":45,"draft_n":10,"draft_n_accepted":8}}\n');r=x.result('high',True)
        self.assertEqual((r['first_event_s'],r['first_visible_s'],r['seconds'],r['cached_tokens']),(1,2,3,80));self.assertEqual(r['native']['predicted_per_second'],45);self.assertEqual(r['finish'],'stop');self.assertNotIn('private',json.dumps(r))
    def test_missing_counts_not_invented(self):
        x=p.RequestMetrics();x.observe(b'data: bad json\n');x.observe_json({'choices':[None],'usage':{'prompt_tokens':True,'completion_tokens':-1}});self.assertNotIn('prompt_tokens',x.result('base',False));self.assertNotIn('completion_tokens',x.result('base',False))
    def test_strict_stream_json(self):
        invalid=(b'{"choices":[],"choices":[{"finish_reason":"stop"}]}',
                 b'{"usage":{"completion_tokens":NaN}}',b'{"timings":{"prompt_ms":1e999}}',
                 b'{"text":"\xff"}',b'[]',b'null',b'bad json','{"choices":[]}'.encode('utf-16'))
        for payload in invalid:
            with self.subTest(payload=payload):
                x=p.RequestMetrics()
                self.assertFalse(x.observe_payload(payload))
                self.assertTrue(x.stream_error)
                self.assertIsNone(x.finish)
        x=p.RequestMetrics()
        self.assertTrue(x.observe_payload('{"choices":[{"delta":{"content":"Привет"},"finish_reason":"stop"}]}'.encode()))
        self.assertEqual(x.finish,'stop')
        self.assertFalse(x.stream_error)
        x=p.RequestMetrics()
        self.assertTrue(x.observe_payload(b'{"error":{"message":"fixture"}}'))
        self.assertTrue(x.stream_error)
    def test_gateway_does_not_relay_malformed_sse(self):
        prefix=b'data: {"choices":[{"delta":{"content":"ok"},"finish_reason":null}]}\n\n'
        finish=b'data: {"choices":[{"delta":{},"finish_reason":"stop"}]}\n\ndata: [DONE]\n\n'
        payloads={'duplicate':b'{"choices":[],"choices":[{"finish_reason":"stop"}]}',
                  'nan':b'{"usage":{"completion_tokens":NaN}}',
                  'overflow':b'{"timings":{"prompt_ms":1e999}}',
                  'encoding':b'{"text":"\xff"}','array':b'[]','syntax':b'bad json',
                  'upstream-error':b'{"error":{"message":"fixture"}}'}
        class H(BaseHTTPRequestHandler):
            def log_message(self,*a):pass
            def do_POST(self):
                req=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
                payload=payloads.get(req['messages'][-1]['content'])
                self.send_response(200);self.send_header('Content-Type','text/event-stream');self.end_headers()
                self.wfile.write(prefix+(b'data: '+payload+b'\n\n' if payload is not None else b'')+finish)
        backend=ThreadingHTTPServer(('127.0.0.1',0),H);gw=server(State(backend.server_port),0)
        threads=[threading.Thread(target=s.serve_forever,daemon=True) for s in (backend,gw)]
        for t in threads:t.start()
        def request(name):
            c=http.client.HTTPConnection('127.0.0.1',gw.server_port,timeout=5)
            try:
                c.request('POST','/v1/chat/completions',dump({'model':'qwen-base','stream':True,'messages':[{'role':'user','content':name}]}),headers={'Content-Type':'application/json'})
                r=c.getresponse();self.assertEqual(r.status,200);return r.read()
            finally:c.close()
        try:
            for name,payload in payloads.items():
                with self.subTest(name=name):
                    raw=request(name)
                    expected=prefix+(b'data: '+payload+b'\n\n' if name=='upstream-error' else b'')
                    self.assertEqual(raw,expected)
            self.assertEqual(request('valid'),prefix+finish)
            self.assertTrue(gw.state.gate.acquire(timeout=5))
            try:
                self.assertEqual(gw.state.history.summary()['successes'],1)
                self.assertEqual(gw.state.history.summary()['window'],len(payloads)+1)
            finally:gw.state.gate.release()
        finally:
            for s in (gw,backend):s.shutdown();s.server_close()
            for t in threads:t.join(timeout=5)
    def test_history_bounded(self):
        h=p.History();self.assertIsNone(h.summary()['median_wall_s'])
        for i in range(140):h.add({'ok':i%2==0,'seconds':i,'first_visible_s':None})
        self.assertEqual(h.summary()['window'],128);self.assertEqual(h.summary()['successes'],64)
    def test_non_stream(self):
        now=[0];x=p.RequestMetrics(clock=lambda:now[0]);now[0]=3;x.observe_json({'choices':[{'message':{'content':'x'},'finish_reason':'stop'}]});self.assertEqual(x.result('base',True)['first_visible_s'],3);self.assertIsNone(x.first_event)

class CompactTests(unittest.TestCase):
    def test_schema_reduction(self):
        r=b.schema_report();self.assertEqual(r['full_tools'],39);self.assertEqual(r['compact_tools'],9);self.assertGreater(r['reduction_percent'],75)
    def test_discovery_and_dispatch(self):
        d=json.loads(c.execute('find_tools',{'query':'память'}));self.assertTrue(any(x['name']=='memory_headroom' for x in d['tools']))
        r=json.loads(c.execute('run_tool',{'name':'integer_sequence','arguments_json':'{"start":2,"end":6,"step":2}'}));self.assertEqual(r['values'],[2,4,6]);self.assertEqual(json.loads(c.execute('calculate',{'expression':'6*7'}))['result'],42)
    def test_no_arbitrary_execution(self):
        for name,args in [('run_tool',{'name':'shell','arguments_json':'{}'}),('run_tool',{'name':'calculate','arguments_json':'{"expression":"__import__(\\"os\\")"}'}),('find_tools',{'query':'','bad':1})]:
            with self.assertRaises((ValueError,SyntaxError)):c.execute(name,args)
    def test_stdio(self):
        requests=[{'id':1,'method':'initialize'},{'id':2,'method':'tools/list'},{'id':3,'method':'tools/call','params':{'name':'run_tool','arguments':{'name':'sha256_text','arguments_json':'{"text":"abc"}'}}}]
        res=subprocess.run([sys.executable,str(Path(c.__file__))],input='\n'.join(map(json.dumps,requests))+'\n',text=True,capture_output=True,check=True,timeout=10);a=[json.loads(line) for line in res.stdout.splitlines()];self.assertEqual(len(a[1]['result']['tools']),9);self.assertIn('ba7816bf',a[2]['result']['content'][0]['text'])
    def test_all_full_tools_reachable(self):
        self.assertTrue(set(c.DIRECT)<=set(TOOLS));self.assertIn('run_tool',[x['name'] for x in c.catalog()]);self.assertEqual(len(TOOLS),39)
    def test_compact_new_and_full_restore(self):
        with tempfile.TemporaryDirectory() as d:
            r=u.integrate(d,compact=True);self.assertEqual(r['skills_added'],12);self.assertEqual(len(list(Path(d).glob('.opencode/skills/*/SKILL.md'))),12)
            r=u.integrate(d,compact=False);self.assertEqual(r['skills_added'],37);self.assertEqual(len(list(Path(d).glob('.opencode/skills/*/SKILL.md'))),49)
    def test_archive_only_exact_and_custom_preserved(self):
        with tempfile.TemporaryDirectory() as d:
            u.integrate(d);root=Path(d)/'.opencode/skills';custom=root/'max-python'/'SKILL.md';custom.write_text('custom instructions');r=u.integrate(d,compact=True);self.assertEqual(r['skills_archived'],36);self.assertEqual(custom.read_text(),'custom instructions');self.assertEqual(len(list(Path(r['skill_backup']).glob('*/SKILL.md'))),36);self.assertEqual(len(list(root.glob('*/SKILL.md'))),13);self.assertEqual(u.integrate(d,compact=True)['skills_archived'],0)
    def test_archive_rollback(self):
        with tempfile.TemporaryDirectory() as d:
            u.integrate(d);f=Path(d)/'opencode.json';before=f.read_bytes()
            with patch.object(u,'atomic',side_effect=OSError('fixture')):
                with self.assertRaises(OSError):u.integrate(d,compact=True)
            self.assertEqual(f.read_bytes(),before);self.assertEqual(len(list(Path(d).glob('.opencode/skills/*/SKILL.md'))),49)

class KnowledgeMigrationTests(unittest.TestCase):
    def test_v3_to_v4_retains_user_and_calibration(self):
        import ultra_tools as t
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'db';c=t.connect_db(path)
            with c:
                c.execute("INSERT INTO knowledge(title,body,source,kind) VALUES('private','keep me','explicit','user')")
                c.execute("INSERT INTO knowledge(title,body,source,kind) VALUES('trial','old result','report','calibration')")
                c.execute("INSERT INTO knowledge(title,body,source,kind) VALUES('old','replace me','bundle:old','bundled')")
                c.execute('PRAGMA user_version=3')
            c.close();t.ensure_seed(path);c=t.connect_db(path)
            try:
                self.assertEqual(c.execute('PRAGMA user_version').fetchone()[0],7)
                self.assertEqual(dict(c.execute('SELECT kind,count(*) FROM knowledge GROUP BY kind')),{'user':1,'calibration':1,'bundled':89})
            finally:c.close()

class SessionTests(unittest.TestCase):
    def fixture(self,port,model,msgs,sid,token):
        sysmsg=msgs[0]['content'];prompt=msgs[-1]['content'];answers={'037':'211','071':'team_06','082':'2'}
        answer=next((v for k,v in answers.items() if k in prompt),sysmsg.split('Session marker ',1)[1].splitlines()[0]);return {'answer':answer,'finish':'stop','wall_s':1 if sid.endswith('f') else 2,'first_visible_s':.5}
    def test_fresh_reuse_and_scoring(self):
        rows=[]
        for mode in ('fresh','reuse','reuse','fresh'):rows.extend(b.run_session(8090,'qwen-base',mode,'',self.fixture,nonce='abcd123f'))
        self.assertEqual(len(rows),16);self.assertTrue(all(x['correct'] for x in rows));self.assertTrue(b.summarize(rows)['comparison']['eligible']);self.assertEqual(b.summarize(rows)['comparison']['wall_speedup'],2);self.assertTrue(all('answer' not in x for x in rows));rows[0]['correct']=False;self.assertIsNone(b.summarize(rows)['comparison']['wall_speedup'])
    def test_session_ids_and_prefix(self):
        for mode in ('fresh','reuse'):
            seen=[]
            def f(*a):seen.append((a[3],a[2][0]['content'],len(a[2])));return self.fixture(*a)
            b.run_session(1,'qwen-base',mode,'',f,nonce='1234f');self.assertEqual(len({x[0] for x in seen}),1 if mode=='reuse' else 4);self.assertEqual(len({x[1] for x in seen}),1 if mode=='reuse' else 4);self.assertEqual([x[2] for x in seen],[2,4,6,8])
    def test_agent_calibration_rank(self):
        def row(v,seconds,session=5,agent=True):return {'variant':v,'passed':len(m.CHECKS),'tool_call_passed':True,'workloads_completed':len(m.WORKLOAD),'workloads_passed':len(m.WORKLOAD),'workload_seconds':seconds,'memory':{'min_available_ram_mib':3000},'error':None,'agent':agent,'session_passed':4,'session_seconds':session}
        x,y=row('cache4',5,1),row('anchor',3,10);self.assertEqual(m.pick([x,y]),'cache4');x['session_passed']=3;self.assertEqual(m.pick([x,y]),'anchor');x['agent']=False;self.assertIsNone(m.pick([x,y]));self.assertEqual(m.configuration('x','spec32')['models'][0]['spec'],32)
    def test_http_metrics_forward_session(self):
        seen=[]
        class H(BaseHTTPRequestHandler):
            def log_message(self,*a):pass
            def do_POST(self):
                self.rfile.read(int(self.headers['Content-Length']));seen.append(self.headers.get('x-session-id'));self.send_response(200);self.send_header('Content-Type','text/event-stream');self.end_headers();self.wfile.write(b'data: {"choices":[{"delta":{"content":"answer"},"finish_reason":"stop"}],"usage":{"prompt_tokens":10,"completion_tokens":1,"prompt_tokens_details":{"cached_tokens":7}}}\n\ndata: [DONE]\n\n')
        backend=ThreadingHTTPServer(('127.0.0.1',0),H);gw=server(State(backend.server_port,token='secret'),0)
        for s in (backend,gw):threading.Thread(target=s.serve_forever,daemon=True).start()
        try:
            r=b.request(gw.server_port,'qwen-base',[{'role':'user','content':'secret prompt'}],'fixture-session','secret');self.assertEqual(r['cached_tokens'],7);self.assertEqual(seen,['fixture-session']);self.assertEqual(r['answer'],'answer')
            for i in range(20):
                if gw.state.history.summary()['window']:break
                time.sleep(.01)
        finally:
            conn=http.client.HTTPConnection('127.0.0.1',gw.server_port)
            try:
                conn.request('GET','/ultra/performance',headers={'Authorization':'Bearer secret'});resp=conn.getresponse();data=json.loads(resp.read());self.assertEqual(resp.status,200);self.assertEqual(data['last']['cached_tokens'],7);self.assertNotIn('secret prompt',json.dumps(data))
            finally:conn.close();gw.shutdown();backend.shutdown();gw.server_close();backend.server_close()

if __name__=='__main__':unittest.main()
