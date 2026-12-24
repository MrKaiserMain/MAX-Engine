import json, tempfile, threading, unittest
from pathlib import Path
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from unittest.mock import patch
import memory_lab as m
class Lab(unittest.TestCase):
 def test_variants(self):
  for v in m.VARIANTS:
   x=m.configuration('test.basalt',v);q=x['models'][0];self.assertEqual(q['ple-io'],'direct');self.assertEqual(q['expert-cache'],'auto');self.assertEqual(q['max-running'],1);self.assertEqual(q['ram-reserve-mib'],3072);self.assertEqual(x['server']['host'],'127.0.0.1')
 def test_independent(self):
  a=m.configuration('x','anchor')['models'][0];b=m.configuration('x','ram4')['models'][0];self.assertEqual({k for k in a if a[k]!=b[k]},{'resident-budget-gib'});self.assertNotIn('resident-budget-gib',m.configuration('x','auto')['models'][0])
 def test_learn(self):
  with tempfile.TemporaryDirectory() as d:
   f=Path(d).resolve()/'profile';q=m.configuration('x','anchor',learn=f)['models'][0];self.assertNotIn('expert-profile',q);self.assertEqual(q['expert-profile-save'],str(f));f.touch();self.assertEqual(m.configuration('x','anchor',learn=f)['models'][0]['expert-profile'],str(f))
 def test_pressure(self):
  self.assertTrue(m.pressure({'ram_available_mib':1000}));self.assertTrue(m.pressure({'ram_available_mib':9000,'commit_limit_mib':15000,'commit_used_mib':14500}));self.assertFalse(m.pressure({'ram_available_mib':2500}));self.assertFalse(m.pressure({}))
 def test_preflight(self):
  self.assertTrue(m.preflight({}));d={'gpu':'RTX 5060','vram_total_mib':8192,'vram_used_mib':500,'ram_available_mib':10000};self.assertEqual(m.preflight(d),[]);d['ram_available_mib']=6000;self.assertTrue(m.preflight(d))
 def row(self,name,sec=10):return {'variant':name,'passed':len(m.CHECKS),'tool_call_passed':True,'workloads_completed':len(m.WORKLOAD),'workloads_passed':len(m.WORKLOAD),'workload_seconds':sec,'memory':{'min_available_ram_mib':2500,'pressure_abort':False},'error':None}
 def test_pick(self):
  a,b=self.row('anchor'),self.row('ram4',5);self.assertEqual(m.pick([a,b]),'ram4');b['workloads_passed']=1;self.assertEqual(m.pick([a,b]),'anchor');a['memory']['min_available_ram_mib']=1000;self.assertIsNone(m.pick([a,b]))
 def test_winner_identity(self):
  with tempfile.TemporaryDirectory() as d:
   f=Path(d)/'x';f.write_bytes(b'123');r={'release':m.RELEASE,'pack':str(f.resolve()),'pack_size':3,'pack_mtime_ns':f.stat().st_mtime_ns,'winner':'anchor','selection_min_runs':2,'sweep_completed':True,'results':[self.row('anchor'),self.row('anchor')]};self.assertEqual(m.validate_winner(r,f),'anchor');f.write_bytes(b'4567');self.assertRaises(ValueError,m.validate_winner,r,f)
 def test_atomic(self):
  with tempfile.TemporaryDirectory() as d:
   f=Path(d)/'a.json';m.atomic_json(f,{'x':1});m.atomic_json(f,{'x':2});self.assertEqual(json.loads(f.read_text()),{'x':2});self.assertFalse(f.with_suffix('.tmp').exists())
 def test_sse(self):
  class H(BaseHTTPRequestHandler):
   def do_POST(self):
    self.rfile.read(int(self.headers['Content-Length']));self.send_response(200);self.send_header('Content-Type','text/event-stream');self.end_headers();self.wfile.write(b'data: {"choices":[{"delta":{"content":"42"},"finish_reason":null}]}\n\ndata: {"choices":[{"delta":{},"finish_reason":"stop"}],"usage":{"completion_tokens":2}}\n\ndata: [DONE]\n\n')
   def log_message(self,*a):pass
  srv=ThreadingHTTPServer(('127.0.0.1',0),H);t=threading.Thread(target=srv.serve_forever,daemon=True);t.start()
  try:
   r=m.ask(srv.server_port,'test');self.assertEqual(r['answer'],'42');self.assertEqual(r['completion_tokens'],2);self.assertIsNotNone(r['ttft_seconds'])
   with patch.object(m.time,'monotonic',return_value=100.),patch.object(m,'events',side_effect=lambda reader,**kw:__import__('stream_guard').events(reader,total_limit=kw['total_limit'])):
    r=m.ask(srv.server_port,'test');self.assertEqual(r['answer'],'42');self.assertIsNone(r['effective_tps'])
   # A nonzero interval below display precision must remain eligible.
   with patch.object(m.time,'monotonic',side_effect=[100.,100.0001,100.0003]),patch.object(m,'events',side_effect=lambda reader,**kw:__import__('stream_guard').events(reader,total_limit=kw['total_limit'])):
    r=m.ask(srv.server_port,'test');self.assertAlmostEqual(r['seconds'],.0003);self.assertAlmostEqual(r['ttft_seconds'],.0001);self.assertTrue(m.eligible(self.row('ram4',r['seconds'])))
   import session_bench as sb
   with patch.object(sb.time,'monotonic',side_effect=[100.,100.00001,100.00002,100.00003]),patch.object(sb,'events',side_effect=lambda reader,**kw:__import__('stream_guard').events(reader,total_limit=kw['total_limit'])):
    r=sb.request(srv.server_port,'qwen4',[{'role':'user','content':'test'}],'test');self.assertAlmostEqual(r['wall_s'],.00003)
  finally:srv.shutdown();srv.server_close();t.join()
 def test_pack_mtime(self):
  with tempfile.TemporaryDirectory() as d:
   f=Path(d)/'x';f.write_bytes(b'abc');r={'release':m.RELEASE,'pack':str(f),'pack_size':3,'pack_mtime_ns':-1,'winner':'anchor','selection_min_runs':2,'sweep_completed':True,'results':[self.row('anchor'),self.row('anchor')]};self.assertRaises(ValueError,m.validate_winner,r,f)

class AddedTools(unittest.TestCase):
 def call(self,n,**kw):
  from ultra_tools import call_tool
  return json.loads(call_tool(n,kw))
 def test_tools(self):
  self.assertEqual(self.call('memory_headroom',total_mib=16000,available_mib=6000,reserve_mib=3000)['headroom_after_reserve_mib'],3000)
  self.assertAlmostEqual(self.call('speed_comparison',baseline=140.7,candidate=139.4)['relative_percent'],-.92395167,places=5)
  self.assertEqual(self.call('kv_size_estimate',bytes_per_token=1024,tokens=8192)['estimated_mib'],8)
  self.assertEqual(self.call('base64_utf8_decode',text='SGVsbG8=')['text'],'Hello')
  self.assertEqual(self.call('integer_sequence',start=5,end=1,step=-2)['values'],[5,3,1])
  self.assertEqual(self.call('sample_summary',seconds=[1,2,3])['p95_nearest_rank'],3)
 def test_tool_reject(self):
  for n,kw in [('memory_headroom',dict(total_mib=10,available_mib=11,reserve_mib=0)),('base64_utf8_decode',dict(text='!!!')),('integer_sequence',dict(start=1,end=1001,step=1)),('sample_summary',dict(seconds=[-1]))]:self.assertRaises(ValueError,self.call,n,**kw)
 def test_upgrade(self):
  import ultra_tools as t
  with tempfile.TemporaryDirectory() as d:
   db=Path(d)/'db';c=t.connect_db(db)
   with c:c.execute("INSERT INTO knowledge(title,body,source,kind) VALUES('persist','unique_text','x','user')")
   c.close();t.ensure_seed(db);c=t.connect_db(db);self.assertEqual(dict(c.execute('SELECT kind,count(*) FROM knowledge GROUP BY kind')),{'bundled':89,'user':1});c.close()


class ConfirmationTests(unittest.TestCase):
 def test_repeated_candidate(self):
  t=Lab();a=t.row('anchor',10);b=t.row('ram4',2);c=t.row('anchor',12);self.assertEqual(m.pick([a,b,c],2),'anchor');d=t.row('ram4',1);d['tool_call_passed']=False;self.assertEqual(m.pick([a,b,c,d],2),'anchor');self.assertIsNone(m.pick([a,b],2));self.assertIsNone(m.pick([t.row('kv4'),t.row('kv4')],2))
 def test_tool_call_fixture(self):
  valid={'choices':[{'finish_reason':'tool_calls','message':{'tool_calls':[{'function':{'name':'echo_number','arguments':'{"n":314159}'}}]}}]}
  with patch.object(m,'api',return_value=valid):self.assertTrue(m.tool_probe(8080))
  valid['choices'][0]['message']['tool_calls'][0]['function']['arguments']='{"n":"314159"}'
  with patch.object(m,'api',return_value=valid):self.assertFalse(m.tool_probe(8080))
 def test_config_error(self):
  from types import SimpleNamespace
  with tempfile.TemporaryDirectory() as d:
   root=Path(d);exe=root/'bin'/'basalt';exe.parent.mkdir();pack=root/'pack';pack.touch()
   with patch.object(m,'busy',return_value=False),patch.object(m,'snapshot',return_value={}),patch.object(m.subprocess,'run',return_value=SimpleNamespace(returncode=1)),patch.object(m.subprocess,'Popen') as launch:
    r=m.run_candidate(exe,pack,'ram4',8080,root);self.assertIn('config check',r['error']);launch.assert_not_called();self.assertTrue((root/'ram4-result.json').exists())

class IntegrationTests(unittest.TestCase):
 @unittest.skipIf(__import__('os').name=='nt','POSIX executable fixture; no Windows binary in unit test')
 def test_process_lifecycle(self):
  import os,socket,sys
  # Actual local subprocess and HTTP/SSE roundtrip using a deterministic fixture, not a model.
  with tempfile.TemporaryDirectory() as d:
   root=Path(d);exe=root/'bin'/'basalt';exe.parent.mkdir();pack=root/'pack';pack.touch()
   answers={prompt:json.dumps(expected,ensure_ascii=False,separators=(',',':')) if not isinstance(expected,str) else expected for _,prompt,expected in m.CHECKS+m.WORKLOAD}
   answers['Ответь только: OK.']='OK'
   code='import json,sys\nfrom http.server import BaseHTTPRequestHandler,ThreadingHTTPServer\nif sys.argv[1:3]==[\'config\',\'check\']:sys.exit(0)\nconfig=json.load(open(sys.argv[3]))\nANSWERS=ANSWERS_PLACEHOLDER\nclass H(BaseHTTPRequestHandler):\n def log_message(self,*a):pass\n def do_GET(self):\n  self.send_response(200);self.end_headers();self.wfile.write(b\'{"loaded":true}\' if self.path==\'/health\' else b\'fixture_counter 1\\n\')\n def do_POST(self):\n  body=json.loads(self.rfile.read(int(self.headers[\'Content-Length\'])))\n  self.send_response(200);self.send_header(\'Content-Type\',\'application/json\' if body.get(\'tools\') else \'text/event-stream\');self.end_headers()\n  if body.get(\'tools\'):\n   value={\'choices\':[{\'finish_reason\':\'tool_calls\',\'message\':{\'tool_calls\':[{\'function\':{\'name\':\'echo_number\',\'arguments\':\'{"n":314159}\'}}]}}]};self.wfile.write(json.dumps(value).encode());return\n  answer=ANSWERS[body[\'messages\'][0][\'content\']]\n  for x in [{\'choices\':[{\'delta\':{\'content\':answer},\'finish_reason\':None}]},{\'choices\':[{\'delta\':{},\'finish_reason\':\'stop\'}],\'usage\':{\'completion_tokens\':10}}]:self.wfile.write((\'data: \'+json.dumps(x)+\'\\n\\n\').encode())\n  self.wfile.write(b\'data: [DONE]\\n\\n\')\nThreadingHTTPServer((\'127.0.0.1\',config[\'server\'][\'port\']),H).serve_forever()\n'
   exe.write_text('#!'+sys.executable+'\n'+code.replace('ANSWERS_PLACEHOLDER',repr(answers)),encoding='utf-8');exe.chmod(0o700)
   with socket.socket() as sock:sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
   real_busy=m.busy
   with patch.object(m,'snapshot',side_effect=lambda:{'ram_available_mib':4096,'vram_used_mib':3000}),patch.object(m,'busy',side_effect=lambda p:False if p==8090 else real_busy(p)):
    r=m.run_candidate(exe,pack,'ram4',port,root)
   self.assertIsNone(r['error'],r);self.assertTrue(m.eligible(r),r);self.assertTrue((root/'ram4-samples.csv').is_file());self.assertTrue((root/'ram4-metrics.txt').is_file());self.assertFalse(real_busy(port))
 def test_calibration_record(self):
  import ultra_tools as t
  with tempfile.TemporaryDirectory() as d:
   root=Path(d);db=root/'kb.sqlite';r={'pack':'x.basalt','release':'v0.11.0','winner':'anchor','sweep_completed':True,'results':[dict(Lab().row('anchor'),phase='confirm')]};t.record_calibration(r,root/'summary.json',db);t.record_calibration(r,root/'summary.json',db);rs=t.search_knowledge('calibration',10,db);self.assertTrue(any(x['kind']=='calibration' for x in rs));c=t.connect_db(db);self.assertEqual(c.execute("SELECT count(*) FROM knowledge WHERE kind='calibration'").fetchone()[0],1);c.close()
 def test_knowledge_chunk(self):
  import ultra_tools as t
  with tempfile.TemporaryDirectory() as d:
   db=Path(d)/'kb';t.ensure_seed(db);rs=t.search_knowledge('Basalt memory',5,db);self.assertTrue(rs);original=t.connect_db
   with patch.object(t,'ensure_seed'),patch.object(t,'connect_db',side_effect=lambda:original(db)):
    row=t.knowledge_chunk(rs[0]['chunk_id']);self.assertEqual(row['title'],rs[0]['title']);self.assertEqual(row['source'],rs[0]['source']);self.assertRaises(ValueError,t.knowledge_chunk,9007199254740991)
if __name__=='__main__':unittest.main()
