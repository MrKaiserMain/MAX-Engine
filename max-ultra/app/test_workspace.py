"""5.2 regression tests; no GPU or network downloads required."""
import copy, http.client, json, tempfile, threading, unittest
from pathlib import Path
from unittest.mock import patch
import ultra_tools as t
import ultra_agent as agent
from qwenmax import prepare, State, server, POLICY

class RoutingTests(unittest.TestCase):
    def test_adaptive_generation_caps(self):
        for query,cap,effort in [('привет',2048,'low'),('напиши функцию',4096,'high'),('аудит архитектуры',8192,'xhigh')]:
            body={'model':'qwen-max','messages':[{'role':'user','content':query}]}
            r,e=prepare(body,'qwen4',16384)
            self.assertEqual((r['max_tokens'],e),(cap,effort))
            self.assertEqual(prepare(body,'qwen4',8192)[0]['max_tokens'],min(4096,cap))
    def test_explicit_cap_preserved(self):
        for key in ('max_tokens','max_completion_tokens'):
            r,e=prepare({'model':'qwen-max','messages':[{'role':'user','content':'привет'}],key:512,'reasoning_effort':'high'},'qwen4')
            self.assertEqual(r[key],512);self.assertEqual(e,'high')
    def test_no_mutation_large_structured_request(self):
        body={'model':'qwen-max','messages':[{'role':'system','content':'sys'},{'role':'user','content':[{'type':'text','text':'x'*100000}]},{'role':'assistant','tool_calls':[{'id':'a','function':{'name':'check','arguments':'{}'}}]},{'role':'tool','tool_call_id':'a','content':'evidence'}],'tools':[{'type':'function','function':{'name':'check','parameters':{'type':'object'}}}]}
        before=copy.deepcopy(body);result,_=prepare(body,'qwen4')
        self.assertEqual(body,before);self.assertEqual(result['messages'][1:],before['messages'][1:]);self.assertEqual(result['tools'],body['tools']);self.assertIn(POLICY,result['messages'][0]['content'])
    def test_request_memoization(self):
        counter=[0];calls=[]
        def invoke(req):
            counter[0]+=1
            if counter[0]<3:
                return {'choices':[{'message':{'role':'assistant','content':None,'tool_calls':[{'id':str(counter[0]),'type':'function','function':{'name':'calculate','arguments':'{"expression":"7*6"}'}}]}}]}
            return {'choices':[{'message':{'role':'assistant','content':'42'},'finish_reason':'stop'}]}
        with patch.object(agent,'call_tool',wraps=agent.call_tool) as tool:
            r=agent.complete({'model':'qwen4','stream':False,'messages':[{'role':'user','content':'вычисли 7*6'}]},invoke)
            self.assertEqual(tool.call_count,1);self.assertTrue(r['qwenmax']['tools'][1]['cache_hit'])
        self.assertEqual(counter[0],3)

class KnowledgeTests(unittest.TestCase):
    def test_prefix_fallback(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'db';t.seed(path);f=Path(d)/'notes.txt';f.write_text('Абстракционирование в тестовом примере.',encoding='utf-8');t.import_text(f,path)
            result=t.search_knowledge('абстракционирования',5,path)
            self.assertTrue(any(x['source']==str(f.resolve()) for x in result))
    def test_unchanged_import_preserves_ids_and_edits_update(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'db';f=Path(d)/'notes.txt';f.write_text('unique_example_42',encoding='utf-8')
            self.assertTrue(t.import_text(f,path)['changed']);before=t.search_knowledge('unique_example_42',5,path)
            self.assertFalse(t.import_text(f,path)['changed']);self.assertEqual(t.search_knowledge('unique_example_42',5,path),before)
            f.write_text('different_unique_73',encoding='utf-8');self.assertTrue(t.import_text(f,path)['changed']);self.assertTrue(t.search_knowledge('different_unique_73',5,path));self.assertFalse(t.search_knowledge('uniquedeletedmarker',5,path));c=t.connect_db(path);self.assertEqual(c.execute("SELECT body FROM knowledge WHERE source=? AND kind='user'",(str(f.resolve()),)).fetchall(),[('different_unique_73',)]);c.close()
    def test_seed_migration_and_count(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'db';c=t.connect_db(path)
            with c:
                c.execute("INSERT INTO knowledge(title,body,source,kind) VALUES('private','retain this','manual','user')")
                c.execute('PRAGMA user_version=4')
            c.close();t.ensure_seed(path);c=t.connect_db(path)
            try:
                self.assertEqual(c.execute('PRAGMA user_version').fetchone()[0],7)
                self.assertEqual(dict(c.execute('SELECT kind,count(*) FROM knowledge GROUP BY kind')),{'user':1,'bundled':89})
                self.assertEqual(c.execute("SELECT body FROM knowledge WHERE kind='user'").fetchone()[0],'retain this')
            finally:c.close()
    def test_invalid_queries(self):
        with tempfile.TemporaryDirectory() as d:
            for q,n in [(None,2),('x',0),('x',51),('x',True)]:
                with self.assertRaises(ValueError):t.search_knowledge(q,n,Path(d)/'db')
    def test_exact_lookup_precedes_prefix_fallback(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'db';f=Path(d)/'exact.md';f.write_text('абстракционирования',encoding='utf-8');t.import_text(f,path)
            self.assertEqual(t.search_knowledge('абстракционирования',1,path)[0]['source'],str(f.resolve()))

class KnowledgeHTTP(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv=server(State(token='test-key'),0);cls.thread=threading.Thread(target=cls.srv.serve_forever,daemon=True);cls.thread.start()
    @classmethod
    def tearDownClass(cls):cls.srv.shutdown();cls.srv.server_close();cls.thread.join(timeout=2)
    def req(self,body,token='test-key',origin=None):
        h={'Content-Type':'application/json','Authorization':'Bearer '+token}
        if origin:h['Origin']=origin
        c=http.client.HTTPConnection('127.0.0.1',self.srv.server_port,timeout=3)
        try:c.request('POST','/ultra/knowledge/search',json.dumps(body),h);r=c.getresponse();return r.status,json.loads(r.read())
        finally:c.close()
    def test_authorized_search(self):
        with patch.object(t,'search_knowledge',return_value=[{'title':'test','excerpt':'evidence','kind':'bundled','source':'local'}]) as lookup:
            status,r=self.req({'query':'test'});self.assertEqual(status,200);self.assertEqual(r['results'][0]['excerpt'],'evidence');lookup.assert_called_once_with('test',6)
    def test_auth_origin_and_bounds(self):
        self.assertEqual(self.req({'query':'private'},token='bad')[0],401)
        self.assertEqual(self.req({'query':'private'},origin='https://external.test')[0],403)
        for query in ('',' '*3,'x'*501,[],None):self.assertEqual(self.req({'query':query})[0],400)
    def test_database_failure(self):
        import sqlite3
        with patch.object(t,'search_knowledge',side_effect=sqlite3.OperationalError('private internal detail')):
            status,r=self.req({'query':'valid'});self.assertEqual(status,503);self.assertNotIn('private',json.dumps(r))

class IntegrationFragmentTests(unittest.TestCase):
    def test_fragment_contains_matching_provider_and_mcp(self):
        from ultra_connect import integration_fragment,integrate
        for version in (1,2):
            for compact in (True,False):
                with tempfile.TemporaryDirectory() as d:
                    fragment=integration_fragment(version,8192,compact=compact)
                    integrate(d,version,8192,compact=compact)
                    actual=json.loads((Path(d)/'opencode.json').read_text(encoding='utf-8'))
                    self.assertEqual(fragment,actual)
    def test_fragment_does_not_modify_jsonc(self):
        from ultra_connect import integration_fragment,integrate
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'opencode.jsonc';raw=b'{ // retain comment\n "model":"other/test",\n}';path.write_bytes(raw)
            with self.assertRaises(ValueError):integrate(d)
            self.assertIn('mcp',integration_fragment());self.assertEqual(path.read_bytes(),raw)

class RankingTests(unittest.TestCase):
    def test_rank_uses_same_bm25_weighting(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'db';t.seed(path);c=t.connect_db(path)
            try:
                q='"Basalt" AND "memory"'
                a=c.execute("SELECT rowid,bm25(knowledge,3.0,1.0,0.0,0.0) FROM knowledge WHERE knowledge MATCH ? ORDER BY bm25(knowledge,3.0,1.0,0.0,0.0) LIMIT 10",(q,)).fetchall()
                b=c.execute("SELECT rowid,rank FROM knowledge WHERE knowledge MATCH ? AND rank MATCH 'bm25(3.0,1.0,0.0,0.0)' ORDER BY rank LIMIT 10",(q,)).fetchall()
                self.assertTrue(a);self.assertEqual(a,b)
            finally:c.close()
