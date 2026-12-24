import copy, hashlib, http.client, json, os, subprocess, sys, tempfile, threading, unittest
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
import ultra_tools as t, ultra_engine as e, ultra_agent as a, ultra_connect as c, benchmark_ultra as b
from qwenmax import State,server,prepare,dump,config
ROOT=Path(__file__).resolve().parent

def run_tool(name,**args):return json.loads(t.call_tool(name,args))
class ToolsTests(unittest.TestCase):
    def test_catalog_schema(self):
        self.assertEqual(len(t.TOOLS),39)
        for name,(spec,fn) in t.TOOLS.items():self.assertEqual(spec['name'],name);self.assertEqual(spec['inputSchema']['type'],'object');self.assertFalse(spec['inputSchema']['additionalProperties'])
    def test_calc(self):self.assertEqual(run_tool('calculate',expression='(3+4)*5-2**3')['result'],27)
    def test_calc_rejects_code_and_big_power(self):
        for expression in ['__import__("os")','(1).__class__','[1]','2**100000','1/0','1e309','True']:
            with self.assertRaises((ValueError,ArithmeticError)):run_tool('calculate',expression=expression)
    def test_stats(self):self.assertEqual(run_tool('statistics',values=[1,3,5])['mean'],3)
    def test_bad_values(self):
        for x in ([True],[float('nan')],['1'],[],[float('inf')]):
            with self.assertRaises(ValueError):run_tool('statistics',values=x)
    def test_percent(self):self.assertIsNone(run_tool('percent_change',old=0,new=5)['percent']);self.assertEqual(run_tool('percent_change',old=100,new=125)['percent'],25)
    def test_units(self):self.assertEqual(run_tool('convert_units',value=2.5,source='GiB',target='MiB')['value'],2560);self.assertEqual(run_tool('convert_units',value=32,source='F',target='C')['value'],0)
    def test_invalid_units(self):
        for x in ({'value':1,'source':'m','target':'kg'},{'value':-300,'source':'C','target':'K'}):
            with self.assertRaises(ValueError):run_tool('convert_units',**x)
    def test_dates(self):self.assertEqual(run_tool('date_difference',start='2024-02-28',end='2024-03-02')['days'],3);self.assertEqual(run_tool('date_add',date='2024-02-28',days=1)['date'],'2024-02-29');self.assertIn('utc',run_tool('utc_time'))
    def test_json_strict(self):
        self.assertTrue(run_tool('json_validate',text='{"x":true}')['valid'])
        for text in ['{"x":1,"x":2}','NaN','1e999','{bad}']:
            with self.assertRaises(ValueError):run_tool('json_validate',text=text)
    def test_json_pointer(self):self.assertEqual(run_tool('json_lookup',text='{"a/b":{"~key":[4,8]}}',pointer='/a~1b/~0key/1')['value'],8)
    def test_json_pointer_escape(self):
        with self.assertRaises(ValueError):run_tool('json_lookup',text='{"~x":1}',pointer='/~x')
    def test_csv_profile(self):self.assertEqual(run_tool('csv_profile',text='a,b\n1,\n3,2')['columns'][0]['numeric']['mean'],2)
    def test_csv_bad_shape(self):
        for text in ['a,a\n1,2','a,b\n1']:
            with self.assertRaises(ValueError):run_tool('csv_profile',text=text)
    def test_text_tools(self):
        self.assertIn('+b',run_tool('text_diff',before='a',after='b')['diff']);self.assertEqual(run_tool('text_metrics',text='hi hi')['words'],2);self.assertEqual(run_tool('deduplicate_lines',text='a\nb\na')['text'],'a\nb')
    def test_hash_tools(self):
        h=run_tool('sha256_text',text='abc')['sha256'];self.assertEqual(h,hashlib.sha256(b'abc').hexdigest());self.assertTrue(run_tool('hash_compare',expected=h,actual=h.upper())['match'])
    def test_python_tools_no_execution(self):
        self.assertTrue(run_tool('python_syntax',code='raise RuntimeError("never executed")')['valid']);self.assertFalse(run_tool('python_syntax',code='def f(:')['valid']);self.assertEqual(run_tool('python_imports',code='import os\nfrom .abc import d')['imports'],['.abc','os'])
    def test_budget(self):self.assertEqual(run_tool('token_budget',text='abc',context=1000,output=100)['remaining_at_byte_estimate'],897)
    def test_additional_stats(self):
        self.assertEqual(run_tool('weighted_mean',values=[2,4],weights=[1,3])['mean'],3.5);self.assertEqual(run_tool('quantiles',values=[1,2,3])['median'],2);self.assertAlmostEqual(run_tool('correlation',x=[1,2,3],y=[2,4,6])['r'],1);self.assertAlmostEqual(run_tool('linear_fit',x=[1,2,3],y=[3,5,7])['slope'],2)
    def test_additional_text(self):
        self.assertEqual(run_tool('text_find',text='foo\nfoo',needle='foo')['hits'][1]['line'],2);self.assertFalse(run_tool('json_compare',before='{"x":1}',after='{"x":true}')['equal']);self.assertEqual(run_tool('csv_preview',text='a,b\n1,2',columns=['b'])['rows'],[['2']]);self.assertEqual(run_tool('url_components',url='https://example.com/a?secret=x')['host'],'example.com');self.assertNotIn('secret',str(run_tool('url_components',url='https://example.com/a?secret=x')));self.assertEqual(json.loads(run_tool('json_format',text='{"x":1}')['text']),{'x':1});self.assertEqual(run_tool('interval_overlap',a_start=1,a_end=8,b_start=3,b_end=10)['intersection'],[3,8])
    def test_bad_schema(self):
        for args in ({},{'expression':'1','extra':1},{'expression':1},{'expression':'a'*100001}):
            with self.assertRaises(ValueError):t.call_tool('calculate',args)
    def test_skill_catalog(self):
        skills=t.listskills();self.assertEqual(len(skills),49);self.assertEqual(len({x['id'] for x in skills}),49)
        for s in skills:
            text=run_tool('read_skill',id=s['id'])['text'];self.assertIn('name: '+s['id'],text);self.assertIn('## Verification',text);self.assertIn('## Guardrail',text)
        with self.assertRaises(ValueError):run_tool('read_skill',id='../private')
    def test_knowledge_import_and_search(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'db.sqlite';t.seed(path);self.assertTrue(t.search_knowledge('память квантизация',3,path));f=Path(d)/'manual.md';f.write_text('quux_unique_example evidence',encoding='utf-8');t.import_text(f,path);t.import_text(f,path);rs=t.search_knowledge('quux_unique_example',5,path);self.assertEqual(len(rs),1);self.assertEqual(rs[0]['kind'],'user');self.assertEqual(rs[0]['source'],str(f.resolve()));t.seed(path);self.assertEqual(len(t.search_knowledge('quux_unique_example',5,path)),1)
    def test_knowledge_no_fts_injection(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'db.sqlite';t.seed(path);self.assertIsInstance(t.search_knowledge('" OR * NEAR(\")',5,path),list)
    def test_mcp_rpc(self):
        self.assertEqual(t.rpc({'id':1,'method':'initialize'})['result']['protocolVersion'],'2025-03-26');self.assertEqual(len(t.rpc({'id':2,'method':'tools/list'})['result']['tools']),39);self.assertIsNone(t.rpc({'method':'notifications/initialized'}));self.assertTrue(t.rpc({'id':3,'method':'tools/call','params':{'name':'bad'}})['result']['isError']);self.assertEqual(t.rpc({'id':4,'method':'nope'})['error']['code'],-32601)
    def test_mcp_stdio_process(self):
        reqs=[{'jsonrpc':'2.0','id':1,'method':'initialize','params':{}},{'jsonrpc':'2.0','method':'notifications/initialized'},{'jsonrpc':'2.0','id':2,'method':'tools/call','params':{'name':'calculate','arguments':{'expression':'6*7'}}}]
        p=subprocess.run([sys.executable,str(ROOT/'ultra_tools.py'),'mcp'],input='\n'.join(map(json.dumps,reqs))+'\n',text=True,capture_output=True,timeout=5,check=True);rows=[json.loads(l) for l in p.stdout.splitlines()];self.assertEqual(len(rows),2);self.assertEqual(json.loads(rows[1]['result']['content'][0]['text'])['result'],42);self.assertEqual(p.stderr,'')
class EngineTests(unittest.TestCase):
    def test_manifest(self):
        m=json.loads((ROOT/'basalt_manifest.json').read_text());self.assertEqual(m['asset_sha256'],e.ASSET_SHA);self.assertEqual(len(e.ASSET_SHA),64)
        for q,(n,h,s) in e.PACKS.items():self.assertEqual(m['packs'][q],{'name':n,'sha256':h,'size_gib':s});self.assertEqual(len(h),64)
    def test_all_profiles(self):
        for name in e.PROFILES:
            p=e.profile('a file.basalt',name);m=p['models'][0];self.assertEqual(p['server']['host'],'127.0.0.1');self.assertEqual(m['max-running'],1);self.assertEqual(m['ple-io'],'direct');self.assertEqual(m['vision'],'off');self.assertEqual(m['max-context'],e.PROFILES[name]['context']);self.assertEqual(m.get('mmap-experts',False),name=='mapped')
    def test_hash(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'x';p.write_bytes(b'abc');self.assertEqual(e.hash_file(p),hashlib.sha256(b'abc').hexdigest())
    def test_small_context_budget(self):self.assertEqual(prepare({'model':'qwen-max-deep','messages':[{'role':'user','content':'x'}]},'qwen4',8192)[0]['max_tokens'],4096)
class IntegrationTests(unittest.TestCase):
    def test_integrates_v1_v2(self):
        for v in [1,2]:
            with tempfile.TemporaryDirectory() as d:
                p=Path(d)/'opencode.json';key='providers' if v==2 else 'provider';mcp={'servers':{'existing':{'type':'local'}}} if v==2 else {'existing':{'type':'local'}};orig={'model':'other/x',key:{'other':{}},'mcp':mcp};p.write_text(json.dumps(orig));r=c.integrate(d,v,8192);new=json.loads(p.read_text());self.assertEqual(new['model'],'other/x');self.assertIn('other',new[key]);servers=new['mcp']['servers'] if v==2 else new['mcp'];self.assertIn('existing',servers);self.assertIn('qwenmax-tools',servers);self.assertEqual(r['skills_added'],49);self.assertEqual(json.loads(Path(r['backup']).read_text()),orig);self.assertEqual(c.integrate(d,v,8192)['skills_added'],0)
    def test_upgrade_v1_package_provider(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'opencode.json';p.write_text(json.dumps(config(2,8090,16384,'')));c.integrate(d,2,8192);self.assertEqual(json.loads(p.read_text())['providers']['qwenmax']['models']['qwen-max']['limit']['context'],8192)
    def test_preserve_modified_skill(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'.opencode'/'skills'/'max-root-cause'/'SKILL.md';p.parent.mkdir(parents=True);p.write_text('my custom skill');r=c.integrate(d);self.assertEqual(p.read_text(),'my custom skill');self.assertEqual(len(r['skills_preserved_custom']),1)
    def test_conflict_no_mutation(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'opencode.json';raw=b'{"providers":{"qwenmax":{"custom":true}}}';p.write_bytes(raw)
            with self.assertRaises(ValueError):c.integrate(d)
            self.assertEqual(p.read_bytes(),raw);self.assertFalse((Path(d)/'.opencode').exists())
    def test_jsonc_no_mutation(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'opencode.jsonc';p.write_text('// comment\n{}')
            with self.assertRaises(ValueError):c.integrate(d)
            self.assertFalse((Path(d)/'opencode.json').exists())
    def test_symlink_no_mutation(self):
        if os.name=='nt':self.skipTest('Windows symlink privileges vary')
        with tempfile.TemporaryDirectory() as d,tempfile.TemporaryDirectory() as other:
            (Path(d)/'.opencode').symlink_to(other,target_is_directory=True)
            with self.assertRaises(ValueError):c.integrate(d)
            self.assertEqual(list(Path(other).iterdir()),[])
class AgentTests(unittest.TestCase):
    def request(self,text='вычисли 6*7'):return {'model':'qwen4','messages':[{'role':'user','content':text}],'stream':False,'max_tokens':100}
    def test_routes_bounded(self):self.assertIn('calculate',a.select('вычисли 6*7'));self.assertEqual(a.select('привет'),[]);self.assertLessEqual(len(a.select('вычисли json csv статистика хеш токен')),5)
    def test_tool_loop_success(self):
        seen=[]
        def invoke(req):
            seen.append(copy.deepcopy(req))
            if len(seen)==1:return {'choices':[{'message':{'role':'assistant','content':None,'tool_calls':[{'id':'one','type':'function','function':{'name':'calculate','arguments':'{"expression":"6*7"}'}}]}}]}
            self.assertEqual(json.loads(req['messages'][-1]['content'])['result'],42);return {'choices':[{'message':{'role':'assistant','content':'42'},'finish_reason':'stop'}]}
        r=a.complete(self.request(),invoke);self.assertEqual(r['choices'][0]['message']['content'],'42');self.assertEqual(r['qwenmax']['tools'],[{'name':'calculate','ok':True}]);self.assertFalse(r['qwenmax']['verified'])
    def test_tool_loop_denies_unknown(self):
        seen=[]
        def invoke(req):
            seen.append(req)
            if len(seen)==1:return {'choices':[{'message':{'tool_calls':[{'id':'x','function':{'name':'exec','arguments':'{}'}}]}}]}
            self.assertIn('error',json.loads(req['messages'][-1]['content']));return {'choices':[{'message':{'content':'no'}}]}
        r=a.complete(self.request(),invoke);self.assertFalse(r['qwenmax']['tools'][0]['ok'])
    def test_tool_loop_budget(self):
        counter=[0]
        def invoke(req):
            counter[0]+=1;return {'choices':[{'message':{'tool_calls':[{'id':str(counter[0]),'function':{'name':'calculate','arguments':json.dumps({'expression':str(counter[0])})}}]}}]}
        with self.assertRaises(ValueError):a.complete(self.request(),invoke)
        self.assertEqual(counter[0],4)
    def test_tool_loop_rejects_stream_client_tools(self):
        for extra in ({'stream':True},{'tools':[{}]},{'response_format':{'type':'json_object'}},{'n':2}):
            with self.assertRaises(ValueError):a.complete({**self.request(),**extra},lambda x:None)
class BasaltMock(BaseHTTPRequestHandler):
    requests=[];loaded=True
    def log_message(self,*_):pass
    def reply(self,obj):
        raw=dump(obj);self.send_response(200);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(raw)));self.end_headers();self.wfile.write(raw)
    def do_GET(self):self.reply({'loaded':self.loaded,'max_context':8192})
    def do_POST(self):
        req=json.loads(self.rfile.read(int(self.headers['Content-Length'])));self.requests.append((req,self.headers.get('x-opencode-session-id')))
        if req.get('tools') and req['messages'][-1]['role']!='tool':self.reply({'choices':[{'message':{'role':'assistant','content':None,'tool_calls':[{'id':'x','type':'function','function':{'name':'calculate','arguments':'{"expression":"6*7"}'}}]}}],'usage':{'completion_tokens':2}})
        else:self.reply({'choices':[{'message':{'role':'assistant','content':'42'},'finish_reason':'stop'}],'usage':{'completion_tokens':1}})
class GatewayUltraTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.backend=ThreadingHTTPServer(('127.0.0.1',0),BasaltMock);threading.Thread(target=cls.backend.serve_forever,daemon=True).start();cls.gw=server(State(cls.backend.server_port,'qwen4',8192,'secret','', 'basalt'),0);threading.Thread(target=cls.gw.serve_forever,daemon=True).start()
    @classmethod
    def tearDownClass(cls):
        for s in (cls.gw,cls.backend):s.shutdown();s.server_close()
    def req(self,path,body=None,token='secret',headers=None):
        conn=http.client.HTTPConnection('127.0.0.1',self.gw.server_port,timeout=5);h={'Authorization':'Bearer '+token,'Content-Type':'application/json'};h.update(headers or {})
        try:conn.request('GET' if body is None else 'POST',path,None if body is None else dump(body),h);r=conn.getresponse();return r.status,json.loads(r.read())
        finally:conn.close()
    def body(self):return {'model':'qwen-max','messages':[{'role':'user','content':'вычисли 6*7'}]}
    def test_health_loaded(self):
        self.assertEqual(self.req('/health')[1]['engine'],'basalt');self.assertEqual(self.req('/health')[1]['status'],'ok');BasaltMock.loaded=False
        try:
            self.assertEqual(self.req('/health')[1]['status'],'ok') # bounded readiness cache
            with self.gw.state.health_lock:self.gw.state.health_cache=None
            self.assertEqual(self.req('/health')[1]['status'],'backend_offline')
        finally:
            BasaltMock.loaded=True
            with self.gw.state.health_lock:self.gw.state.health_cache=None
    def test_session_forwarding(self):
        self.assertEqual(self.req('/v1/chat/completions',self.body(),headers={'x-opencode-session-id':'abc-1'})[0],200);self.assertEqual(BasaltMock.requests[-1][1],'abc-1');self.assertEqual(BasaltMock.requests[-1][0]['model'],'qwen4')
    def test_ultra_http(self):
        status,r=self.req('/v1/ultra/chat',self.body());self.assertEqual(status,200);self.assertEqual(r['choices'][0]['message']['content'],'42');self.assertEqual(r['qwenmax']['tools'][0],{'name':'calculate','ok':True});self.assertEqual(len(r['qwenmax']['usage_per_round']),2)
    def test_ultra_auth_and_base(self):
        self.assertEqual(self.req('/v1/ultra/chat',self.body(),token='bad')[0],401);self.assertEqual(self.req('/v1/ultra/chat',{**self.body(),'model':'qwen-base'})[0],400);self.assertEqual(self.req('/v1/ultra/chat',{**self.body(),'stream':True})[0],422)
    def test_catalog_http(self):self.assertEqual(len(self.req('/ultra/catalog')[1]['skills']),49);self.assertEqual(len(self.req('/ultra/catalog')[1]['tools']),39)
    def test_bench_mock(self):
        r=b.trial(self.gw.server_port,'tools',('math','вычисли 6*7',42),512,'secret');self.assertTrue(r['correct']);self.assertEqual(r['completion_tokens'],3);self.assertEqual(r['tools_called'],1)
class BenchmarkTests(unittest.TestCase):
    def test_strict_grade(self):self.assertFalse(b.grade('{"x":1}',{'x':True}));self.assertFalse(b.grade('max','MAX'));self.assertTrue(b.grade('[1,true]',[1,True]));self.assertTrue(b.grade('42',42))
    def test_suite(self):self.assertEqual(len(b.CASES),38);self.assertEqual(len(set(x[0] for x in b.CASES)),38);self.assertEqual(len(b.QUICK_IDS),12)
if __name__=='__main__':unittest.main(verbosity=2)
