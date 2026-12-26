"""5.5: explicit zero-inference workbench, aggregate budgets, retrieval and framing."""
import copy,http.client,io,json,tempfile,threading,unittest,socket,subprocess,sys,time,os
from pathlib import Path
from unittest.mock import patch
from bounded_stdio import frames
from compact_mcp import execute as mcp_execute
from local_workbench import catalog,execute
from stream_guard import strict_json
from qwenmax import State,server
import ultra_agent as agent
import ultra_tools as tools
import benchmark_ultra as benchmark
import fuzzy_knowledge as fuzzy

class LocalTests(unittest.TestCase):
    def test_catalog_matches_registry(self):
        rows=catalog();self.assertEqual({x['name'] for x in rows},set(tools.TOOLS));self.assertEqual(len(rows),39)
    def test_all_examples_are_executable(self):
        for row in catalog():
            if row['example'] is not None:
                self.assertEqual(execute({'name':row['name'],'arguments':row['example']})['model_calls'],0)
    def test_math_and_code(self):
        self.assertEqual(execute({'name':'calculate','arguments':{'expression':'(125*8)/4'}})['result']['result'],250)
        self.assertFalse(execute({'name':'python_syntax','arguments':{'code':'def broken('}})['result']['valid'])
    def test_bad_arguments(self):
        for data in ({'name':'exec','arguments':{}},{'name':'calculate','arguments':[]},{'name':'calculate','arguments':{'expression':'1','x':2}},{'name':'calculate','arguments':{'expression':'__import__("os")'}},{'name':'calculate','arguments':{},'extra':True}):
            with self.assertRaises((ValueError,TypeError)):execute(data)
    def test_byte_budget_unicode(self):
        with self.assertRaises(ValueError):execute({'name':'sha256_text','arguments':{'text':'😀'*80000}})
    def test_mcp_strict_nested(self):
        with self.assertRaises(ValueError):mcp_execute('run_tool',{'name':'calculate','arguments_json':'{"expression":"1","expression":"2"}'})
    def test_strict_overflow(self):
        for raw in ('{"n":1e999}','[NaN]','{"n":1,"n":2}'):
            with self.assertRaises(ValueError):strict_json(raw)
    def test_bounded_stdio_recovers(self):
        self.assertEqual(list(frames(io.BytesIO(b'a'*100+b'\n{}\n'+b'b'*90),limit=8)),[None,b'{}\n',None])
    def test_bounded_stdio_valid_utf8(self):
        line='{"x":"тест"}\n'.encode();self.assertEqual(list(frames(io.BytesIO(line),limit=len(line))),[line])

class AgentBudgetTests(unittest.TestCase):
    def req(self):return {'model':'qwen4','max_tokens':10,'messages':[{'role':'user','content':'вычисли 6*7'}]}
    def step(self,used=4,ident='one'):
        d={'choices':[{'message':{'tool_calls':[{'id':ident,'function':{'name':'calculate','arguments':'{"expression":"6*7"}'}}]},'finish_reason':'tool_calls'}]}
        if used is not None:d['usage']={'completion_tokens':used,'prompt_tokens':5}
        return d
    def final(self,used=3):
        d={'choices':[{'message':{'content':'42'},'finish_reason':'stop'}]}
        if used is not None:d['usage']={'completion_tokens':used,'prompt_tokens':12}
        return d
    def test_aggregate_and_remaining_cap(self):
        seen=[];req=self.req();before=copy.deepcopy(req)
        def invoke(r):
            seen.append(r['max_tokens']);return self.step() if len(seen)==1 else self.final()
        d=agent.complete(req,invoke);self.assertEqual(seen,[10,6]);self.assertEqual(d['usage'],{'completion_tokens':7,'prompt_tokens':17});self.assertEqual(d['qwenmax']['completion_budget']['remaining'],3);self.assertEqual(req,before)
    def test_budget_exhaustion_no_more_inference(self):
        with patch.object(agent,'call_tool') as tool:
            with self.assertRaisesRegex(ValueError,'budget'):agent.complete(self.req(),lambda r:self.step(10))
            tool.assert_not_called()
    def test_backend_over_cap(self):
        with self.assertRaisesRegex(ValueError,'budget'):agent.complete(self.req(),lambda r:self.final(11))
    def test_missing_usage_not_fabricated(self):
        seen=[]
        def invoke(r):
            seen.append(r['max_tokens']);return self.step(None) if len(seen)==1 else self.final()
        d=agent.complete(self.req(),invoke);self.assertEqual(seen,[10,10]);self.assertFalse(d['qwenmax']['completion_budget']['usage_complete']);self.assertNotIn('usage',d)
    def test_single_round_preserves_original_usage_details(self):
        d=self.final();d['usage']['prompt_tokens_details']={'cached_tokens':3};self.assertEqual(agent.complete(self.req(),lambda r:d)['usage']['prompt_tokens_details'],{'cached_tokens':3})
    def test_invalid_backend_object(self):
        for d in ({'error':{'message':'fixture'}},{'choices':[]},{'choices':[None]},{'choices':[{'message':{'tool_calls':[None]}}]}):
            with self.assertRaises(ValueError):agent.complete(self.req(),lambda r:d)
    def test_total_tool_output_limit(self):
        n=[0]
        def invoke(r):n[0]+=1;return self.step(1,str(n[0]))
        with patch.object(agent,'call_tool',return_value='"'+'я'*11000+'"'):
            with self.assertRaisesRegex(ValueError,'Cumulative'):agent.complete(self.req(),invoke)
        self.assertEqual(n[0],2)
    def test_benchmark_rejects_partial_usage(self):
        d=self.final();d['qwenmax']={'rounds':2,'usage_per_round':[{'completion_tokens':3}],'tools':[]}
        with patch.object(benchmark,'api_request',return_value=d):
            r=benchmark.trial(8090,'tools',('math','prompt',42),10,'');self.assertTrue(r['correct']);self.assertIsNone(r['completion_tokens'])
    def test_completion_tokens_alias(self):
        r=self.req();r['max_completion_tokens']=r.pop('max_tokens');seen=[]
        def invoke(req):seen.append(req['max_completion_tokens']);return self.step() if len(seen)==1 else self.final()
        agent.complete(r,invoke);self.assertEqual(seen,[10,6])

class FuzzyCacheTests(unittest.TestCase):
    def test_exact_threshold_parity_and_cache_turnover(self):
        def old(a,b):
            import math
            if a==b:return 1.
            if len(a)<4 or len(b)<4 or abs(len(a)-len(b))>max(2,len(a)//3):return 0.
            def grams(w):return frozenset(('^'+w+'
    def test_literal_before_synonyms_and_fill(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'db';tools.seed(path);c=tools.connect_db(path)
            with c:
                c.execute('DELETE FROM knowledge');c.executemany('INSERT INTO knowledge(title,body,source,kind) VALUES(?,?,?,?)', [('RAM memory memory','RAM memory','alias','user'),('notes','память','literal','user'),('other','unrelated','none','user')])
            c.close();r=tools.search_knowledge('память',5,path)
            self.assertEqual([x['source'] for x in r],['literal','alias']);self.assertEqual([x['match_detail'] for x in r],['literal','expanded'])
    def test_seed_migration_corrects_old_advice(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'db';tools.seed(path);c=tools.connect_db(path)
            with c:
                c.execute("DELETE FROM knowledge WHERE kind='bundled'")
                c.execute("INSERT INTO knowledge(title,body,source,kind) VALUES('old','Use direct PLE initially','old','bundled')")
                c.execute("INSERT INTO knowledge(title,body,source,kind) VALUES('private','retain me','user','user')")
                c.execute('PRAGMA user_version=6')
            c.close();tools.ensure_seed(path);c=tools.connect_db(path)
            try:
                self.assertEqual(c.execute("SELECT body FROM knowledge WHERE source='user'").fetchone()[0],'retain me')
                self.assertEqual(c.execute("SELECT count(*) FROM knowledge WHERE kind='bundled'").fetchone()[0],89)
                self.assertIn('upstream PLE policy',c.execute("SELECT body FROM knowledge WHERE title='PolyStrata Qwen4'").fetchone()[0])
                self.assertEqual(c.execute('PRAGMA user_version').fetchone()[0],7)
            finally:c.close()
    def test_partial_not_mixed(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'db';tools.seed(path);c=tools.connect_db(path)
            with c:
                c.execute('DELETE FROM knowledge');c.executemany('INSERT INTO knowledge(title,body,source,kind) VALUES(?,?,?,?)',[('a','alpha beta','exact','user'),('b','alpha','partial','user')])
            c.close();self.assertEqual([x['source'] for x in tools.search_knowledge('alpha beta',10,path)],['exact'])

class LocalHTTPTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.state=State(1,token='test-secret');cls.gw=server(cls.state,0);cls.thread=threading.Thread(target=cls.gw.serve_forever,daemon=True);cls.thread.start()
    @classmethod
    def tearDownClass(cls):cls.gw.shutdown();cls.gw.server_close();cls.thread.join()
    def request(self,path,body=None,token='test-secret',extra=None,raw=False):
        c=http.client.HTTPConnection('127.0.0.1',self.gw.server_port,timeout=5);h={'Authorization':'Bearer '+token,'Content-Type':'application/json'};h.update(extra or {})
        try:
            c.request('GET' if body is None else 'POST',path,body if raw or body is None else json.dumps(body),h);r=c.getresponse();return r.status,json.loads(r.read())
        finally:c.close()
    def test_zero_backend_calls_even_busy(self):
        self.state.generating.set()
        try:
            with patch.object(self.state,'connect',side_effect=AssertionError('unexpected inference')):
                status,r=self.request('/ultra/local/run',{'name':'calculate','arguments':{'expression':'6*7'}});self.assertEqual(status,200);self.assertEqual(r['result']['result'],42);self.assertEqual(r['model_calls'],0)
        finally:self.state.generating.clear()
    def test_catalog_auth(self):
        self.assertEqual(self.request('/ultra/local/catalog',token='wrong')[0],401);self.assertEqual(len(self.request('/ultra/local/catalog')[1]['tools']),39)
    def test_origin_and_auth(self):
        p='/ultra/local/run';b={'name':'calculate','arguments':{'expression':'42'}}
        self.assertEqual(self.request(p,b,token='wrong')[0],401);self.assertEqual(self.request(p,b,extra={'Origin':'https://example.com'})[0],403)
    def test_duplicate_and_invalid_csv(self):
        self.assertEqual(self.request('/ultra/local/run','{"name":"calculate","arguments":{"expression":"1","expression":"2"}}',raw=True)[0],400)
        self.assertEqual(self.request('/ultra/local/run',{'name':'csv_profile','arguments':{'text':'"unterminated'}})[0],400)
    def test_busy_and_release(self):
        self.state.local_gate.acquire()
        try:self.assertEqual(self.request('/ultra/local/run',{'name':'calculate','arguments':{'expression':'1'}})[0],429)
        finally:self.state.local_gate.release()
        self.assertEqual(self.request('/ultra/local/run',{'name':'calculate','arguments':{'expression':'1'}})[0],200)
    def test_local_only_health_and_model_refusal(self):
        self.state.local_only=True
        try:
            with patch.object(self.state,'connect',side_effect=AssertionError('unexpected inference')):
                health=self.request('/health')[1]
                self.assertEqual((health['status'],health['gateway_port'],health['backend_port']),('local_only',self.gw.server_port,None))
                self.assertEqual(self.request('/v1/models')[1]['data'],[])
                self.assertEqual(self.request('/v1/chat/completions',{'model':'qwen-max','messages':[{'role':'user','content':'hello'}]})[0],503)
                self.assertEqual(self.request('/ultra/local/run',{'name':'calculate','arguments':{'expression':'6*7'}})[1]['result']['result'],42)
        finally:self.state.local_only=False
    def test_size_cap(self):
        self.assertEqual(self.request('/ultra/local/run',{'name':'sha256_text','arguments':{'text':'a'*270000}})[0],413)

class LocalProcessTests(unittest.TestCase):
    def test_standalone_process(self):
        with socket.socket() as sock:
            sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
        env=dict(os.environ);env.pop('QWENMAX_TOKEN',None)
        proc=subprocess.Popen([sys.executable,str(Path(__file__).with_name('local_lab_server.py')),'--no-browser','--port',str(port)],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,env=env)
        try:
            end=time.monotonic()+5
            while True:
                c=http.client.HTTPConnection('127.0.0.1',port,timeout=1)
                try:c.request('GET','/health');r=c.getresponse();data=json.loads(r.read());break
                except OSError:
                    if proc.poll() is not None or time.monotonic()>=end:raise
                    time.sleep(.05)
                finally:c.close()
            self.assertEqual(data['status'],'local_only');self.assertEqual(data['engine'],'local')
            c=http.client.HTTPConnection('127.0.0.1',port,timeout=2)
            try:
                c.request('POST','/ultra/local/run',json.dumps({'name':'calculate','arguments':{'expression':'6*7'}}),{'Content-Type':'application/json'});r=c.getresponse();self.assertEqual(r.status,200);self.assertEqual(json.loads(r.read())['result']['result'],42)
            finally:c.close()
        finally:
            proc.terminate();proc.wait(timeout=5)

if __name__=='__main__':unittest.main()
)[i:i+3] for i in range(len(w)))
            ga,gb=grams(a),grams(b)
            return len(ga&gb)/math.sqrt(len(ga)*len(gb)) if ga and gb else 0.
        for term in ('baslt','квантизаци','abcd','x'):
            scorer=fuzzy._TermMatches(term,fuzzy.grams)
            with patch.object(fuzzy,'MATCH_CACHE_WORDS',4):
                for words in ({'basalt','baslt','memory'}, {'basalt','quntization','cache'},
                              {'квантизация','квантизаци','abcd','abcde','x'},
                              {'abcd','abce','aaaa','none'},set(),{'x','basalt'}):
                    expected=max((old(term,w) for w in words),default=0.)
                    got=scorer.score(words)
                    self.assertEqual(got>=.55,expected>=.55)
                    if expected>=.55:self.assertEqual(got,expected)
                    self.assertLessEqual(len(scorer.seen),4)
    def test_fuzzy_search_parity_and_fresh_database(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'db';tools.seed(path);c=tools.connect_db(path)
            with c:
                c.execute('DELETE FROM knowledge')
                c.executemany('INSERT INTO knowledge(title,body,source,kind) VALUES(?,?,?,?)',[
                    ('basalt memory','prefill','a','user'),('notes','basalt memory','b','user'),
                    ('notes','basalt','partial','user'),('квантизация','инференс','ru','user'),
                    ('notes','unrelated','none','user')])
            c.close()
            r=fuzzy.search('baslt memry',path=path)
            self.assertEqual([x['source'] for x in r['results']],['b','a'])
            self.assertEqual(r['results'][0]['score'],r['results'][1]['score'])
            self.assertEqual([x['source'] for x in fuzzy.search('квантизаци инфернс',path=path)['results']],['ru'])
            self.assertEqual([x['source'] for x in fuzzy.search('basalt memory',path=path)['results']],['a','b'])
            c=tools.connect_db(path)
            with c:c.execute("DELETE FROM knowledge WHERE source='b'")
            c.close()
            self.assertEqual([x['source'] for x in fuzzy.search('baslt memry',path=path)['results']],['a'])


class KnowledgeRankingTests(unittest.TestCase):
    def test_literal_before_synonyms_and_fill(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'db';tools.seed(path);c=tools.connect_db(path)
            with c:
                c.execute('DELETE FROM knowledge');c.executemany('INSERT INTO knowledge(title,body,source,kind) VALUES(?,?,?,?)', [('RAM memory memory','RAM memory','alias','user'),('notes','память','literal','user'),('other','unrelated','none','user')])
            c.close();r=tools.search_knowledge('память',5,path)
            self.assertEqual([x['source'] for x in r],['literal','alias']);self.assertEqual([x['match_detail'] for x in r],['literal','expanded'])
    def test_seed_migration_corrects_old_advice(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'db';tools.seed(path);c=tools.connect_db(path)
            with c:
                c.execute("DELETE FROM knowledge WHERE kind='bundled'")
                c.execute("INSERT INTO knowledge(title,body,source,kind) VALUES('old','Use direct PLE initially','old','bundled')")
                c.execute("INSERT INTO knowledge(title,body,source,kind) VALUES('private','retain me','user','user')")
                c.execute('PRAGMA user_version=6')
            c.close();tools.ensure_seed(path);c=tools.connect_db(path)
            try:
                self.assertEqual(c.execute("SELECT body FROM knowledge WHERE source='user'").fetchone()[0],'retain me')
                self.assertEqual(c.execute("SELECT count(*) FROM knowledge WHERE kind='bundled'").fetchone()[0],89)
                self.assertIn('upstream PLE policy',c.execute("SELECT body FROM knowledge WHERE title='PolyStrata Qwen4'").fetchone()[0])
                self.assertEqual(c.execute('PRAGMA user_version').fetchone()[0],7)
            finally:c.close()
    def test_partial_not_mixed(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'db';tools.seed(path);c=tools.connect_db(path)
            with c:
                c.execute('DELETE FROM knowledge');c.executemany('INSERT INTO knowledge(title,body,source,kind) VALUES(?,?,?,?)',[('a','alpha beta','exact','user'),('b','alpha','partial','user')])
            c.close();self.assertEqual([x['source'] for x in tools.search_knowledge('alpha beta',10,path)],['exact'])

class LocalHTTPTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.state=State(1,token='test-secret');cls.gw=server(cls.state,0);cls.thread=threading.Thread(target=cls.gw.serve_forever,daemon=True);cls.thread.start()
    @classmethod
    def tearDownClass(cls):cls.gw.shutdown();cls.gw.server_close();cls.thread.join()
    def request(self,path,body=None,token='test-secret',extra=None,raw=False):
        c=http.client.HTTPConnection('127.0.0.1',self.gw.server_port,timeout=5);h={'Authorization':'Bearer '+token,'Content-Type':'application/json'};h.update(extra or {})
        try:
            c.request('GET' if body is None else 'POST',path,body if raw or body is None else json.dumps(body),h);r=c.getresponse();return r.status,json.loads(r.read())
        finally:c.close()
    def test_zero_backend_calls_even_busy(self):
        self.state.generating.set()
        try:
            with patch.object(self.state,'connect',side_effect=AssertionError('unexpected inference')):
                status,r=self.request('/ultra/local/run',{'name':'calculate','arguments':{'expression':'6*7'}});self.assertEqual(status,200);self.assertEqual(r['result']['result'],42);self.assertEqual(r['model_calls'],0)
        finally:self.state.generating.clear()
    def test_catalog_auth(self):
        self.assertEqual(self.request('/ultra/local/catalog',token='wrong')[0],401);self.assertEqual(len(self.request('/ultra/local/catalog')[1]['tools']),39)
    def test_origin_and_auth(self):
        p='/ultra/local/run';b={'name':'calculate','arguments':{'expression':'42'}}
        self.assertEqual(self.request(p,b,token='wrong')[0],401);self.assertEqual(self.request(p,b,extra={'Origin':'https://example.com'})[0],403)
    def test_duplicate_and_invalid_csv(self):
        self.assertEqual(self.request('/ultra/local/run','{"name":"calculate","arguments":{"expression":"1","expression":"2"}}',raw=True)[0],400)
        self.assertEqual(self.request('/ultra/local/run',{'name':'csv_profile','arguments':{'text':'"unterminated'}})[0],400)
    def test_busy_and_release(self):
        self.state.local_gate.acquire()
        try:self.assertEqual(self.request('/ultra/local/run',{'name':'calculate','arguments':{'expression':'1'}})[0],429)
        finally:self.state.local_gate.release()
        self.assertEqual(self.request('/ultra/local/run',{'name':'calculate','arguments':{'expression':'1'}})[0],200)
    def test_local_only_health_and_model_refusal(self):
        self.state.local_only=True
        try:
            with patch.object(self.state,'connect',side_effect=AssertionError('unexpected inference')):
                health=self.request('/health')[1]
                self.assertEqual((health['status'],health['gateway_port'],health['backend_port']),('local_only',self.gw.server_port,None))
                self.assertEqual(self.request('/v1/models')[1]['data'],[])
                self.assertEqual(self.request('/v1/chat/completions',{'model':'qwen-max','messages':[{'role':'user','content':'hello'}]})[0],503)
                self.assertEqual(self.request('/ultra/local/run',{'name':'calculate','arguments':{'expression':'6*7'}})[1]['result']['result'],42)
        finally:self.state.local_only=False
    def test_size_cap(self):
        self.assertEqual(self.request('/ultra/local/run',{'name':'sha256_text','arguments':{'text':'a'*270000}})[0],413)

class LocalProcessTests(unittest.TestCase):
    def test_standalone_process(self):
        with socket.socket() as sock:
            sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
        env=dict(os.environ);env.pop('QWENMAX_TOKEN',None)
        proc=subprocess.Popen([sys.executable,str(Path(__file__).with_name('local_lab_server.py')),'--no-browser','--port',str(port)],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,env=env)
        try:
            end=time.monotonic()+5
            while True:
                c=http.client.HTTPConnection('127.0.0.1',port,timeout=1)
                try:c.request('GET','/health');r=c.getresponse();data=json.loads(r.read());break
                except OSError:
                    if proc.poll() is not None or time.monotonic()>=end:raise
                    time.sleep(.05)
                finally:c.close()
            self.assertEqual(data['status'],'local_only');self.assertEqual(data['engine'],'local')
            c=http.client.HTTPConnection('127.0.0.1',port,timeout=2)
            try:
                c.request('POST','/ultra/local/run',json.dumps({'name':'calculate','arguments':{'expression':'6*7'}}),{'Content-Type':'application/json'});r=c.getresponse();self.assertEqual(r.status,200);self.assertEqual(json.loads(r.read())['result']['result'],42)
            finally:c.close()
        finally:
            proc.terminate();proc.wait(timeout=5)

if __name__=='__main__':unittest.main()
