"""Executable integration tests for the portable layout and owned local processes."""
import contextlib, http.client, json, os, runpy, socket, sys, tempfile, threading, time, unittest, uuid
from pathlib import Path
from unittest.mock import patch
import service_manager as sm
import first_run_test
from max_paths import APP

MOCK='''import json,sys
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
class H(BaseHTTPRequestHandler):
 def do_GET(self):
  b=json.dumps({'loaded':True,'status':'ok','max_context':8192}).encode();self.send_response(200);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(b)));self.end_headers();self.wfile.write(b)
 def do_POST(self):
  body=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
  if body.get('stream'):
   data=[{'choices':[{'delta':{'content':'42'},'finish_reason':None}]},{'choices':[{'delta':{},'finish_reason':'stop'}]}]
   b=(''.join('data: '+json.dumps(x)+'\\n\\n' for x in data)+'data: [DONE]\\n\\n').encode();typ='text/event-stream'
  else:
   b=json.dumps({'choices':[{'message':{'content':'42'},'finish_reason':'stop'}]}).encode();typ='application/json'
  self.send_response(200);self.send_header('Content-Type',typ);self.send_header('Content-Length',str(len(b)));self.end_headers();self.wfile.write(b)
ThreadingHTTPServer(('127.0.0.1',int(sys.argv[1])),H).serve_forever()
'''
def free_port():
    with socket.socket() as s:s.bind(('127.0.0.1',0));return s.getsockname()[1]

def wait_for(fn,seconds=12):
    end=time.monotonic()+seconds
    while time.monotonic()<end:
        v=fn()
        if v:return v
        time.sleep(.05)
    raise AssertionError('condition did not become true')

class PortableTests(unittest.TestCase):
    def test_layout(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d).resolve();app=root/'app';app.mkdir();(root/'MAX_LAYOUT.json').write_text('{}');p=app/'max_paths.py';p.write_text((APP/'max_paths.py').read_text());m=runpy.run_path(str(p));self.assertEqual(m['BASALT_MODELS'],root/'models'/'Basalt');self.assertEqual(m['CONFIG'],root/'config');self.assertEqual(m['DATA'],root/'data');self.assertEqual(m['REPORTS'],root/'reports')
    def test_legacy_layout(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'max_paths.py';p.write_text((APP/'max_paths.py').read_text());m=runpy.run_path(str(p));self.assertEqual(m['BASALT_MODELS'],Path(d).resolve()/'BasaltModels')
    def test_pin_manifest(self):
        for row in json.loads((APP/'bootstrap_manifest.json').read_text()).values():self.assertRegex(row['sha256'],r'^[0-9a-f]{64}$');self.assertTrue(row['url'].startswith('https://'));self.assertTrue(row['source'].startswith('https://'))
    def test_bad_spec(self):
        for bad in (None,{}, {'engine':'bad','id':'0'*32},{'engine':'basalt','id':'../escape'}):
            with self.assertRaises(ValueError):sm.validate_spec(bad)
    def test_atomic_status(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'a.json';sm.atomic_json(p,{'x':1});sm.atomic_json(p,{'x':2});self.assertEqual(sm.read_json(p),{'x':2});self.assertEqual(list(p.parent.iterdir()),[p])
    def test_stale(self):
        with tempfile.TemporaryDirectory() as d:
            c=Path(d)/'c';l=Path(d)/'l';rid='b'*32;sm.atomic_json(c/'active.json',{'id':rid});sm.atomic_json(l/rid/'status.json',{'id':rid,'state':'ready','heartbeat':time.time()-80});self.assertEqual(sm.active_status(c,l)['state'],'stale');self.assertFalse(sm.stop(c,l))
    def test_lock(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'lock';
            with sm.exclusive(p):
                with self.assertRaises(OSError):
                    with sm.exclusive(p):pass
            with sm.exclusive(p):pass
    def test_smoke_refuses_unready(self):
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(RuntimeError):first_run_test.check(reports=Path(d),get=lambda *a,**k:{'status':'backend_offline'})
            self.assertFalse(json.loads(next(Path(d).glob('first-run-*.json')).read_text())['passed'])
    def test_smoke_report(self):
        with tempfile.TemporaryDirectory() as d,patch.object(first_run_test,'trial',return_value={'correct':True}),patch.object(first_run_test,'tool_trial',return_value={'correct':False,'error':'wrong'}):
            ok,path,row=first_run_test.check(reports=Path(d),get=lambda *a,**k:{'status':'ok','engine':'basalt'});self.assertFalse(ok);self.assertFalse(json.loads(path.read_text())['passed'])
    def test_launcher_routes(self):
        text=(APP/'InstallTask.ps1').read_text(encoding='utf-8-sig');wizard=(APP/'SetupWizard.ps1').read_text(encoding='utf-8-sig')
        for key in ['InstallBasalt','InstallBase','InstallSwift','StartSelected','Stop','Smoke','InstallOpenCode','OpenCode','Diagnostics']:self.assertIn("'"+key+"'",text)
        self.assertIn('task.lock',text);self.assertIn('task.lock',wizard);self.assertIn('engine-selected.txt',wizard)

class ProcessTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name);self.config=self.root/'config';self.logs=self.root/'logs';self.mock=self.root/'fake.py';self.mock.write_text(MOCK);self.a=free_port();self.b=free_port()
        while self.a==self.b:self.b=free_port()
    def spec(self,engine='basalt'):
        return {'id':uuid.uuid4().hex,'engine':engine,'engine_command':[sys.executable,str(self.mock),str(self.a)],'engine_cwd':str(self.root),'gateway_command':[sys.executable,str(APP/'qwenmax.py'),'serve','--engine',engine,'--backend-port',str(self.a),'--port',str(self.b),'--context','8192'],'gateway_cwd':str(APP),'backend_port':self.a,'gateway_port':self.b}
    def run_pair(self,spec):
        out=[];t=threading.Thread(target=lambda:out.append(sm.run(spec,self.config,self.logs,poll=.05,startup_timeout=6)),daemon=True);t.start()
        def cleanup():
            if t.is_alive():sm.atomic_json(self.logs/spec['id']/'stop.json',{'id':spec['id']});t.join(12)
        self.addCleanup(cleanup);return t,out
    def cycle(self,engine):
        spec=self.spec(engine);t,out=self.run_pair(spec)
        wait_for(lambda:sm.active_status(self.config,self.logs).get('state')=='ready');self.assertTrue(sm.health(self.b,engine,spec['id']));self.assertIsNone(sm.health(self.b,engine,'0'*32))
        conn=http.client.HTTPConnection('127.0.0.1',self.b,timeout=4)
        try:
            conn.request('POST','/v1/chat/completions',json.dumps({'model':'qwen-base','messages':[{'role':'user','content':'6*7'}],'stream':True}),{'Content-Type':'application/json'});r=conn.getresponse();self.assertEqual(r.status,200);self.assertIn(b'[DONE]',r.read())
        finally:conn.close()
        self.assertTrue(sm.stop(self.config,self.logs,12));t.join(12);self.assertEqual(out,[0]);self.assertFalse(sm.port_open(self.a));self.assertFalse(sm.port_open(self.b));self.assertEqual(sm.active_status(self.config,self.logs)['state'],'stopped')
    def test_basalt_cycle(self):self.cycle('basalt')
    def test_polystrata_cycle(self):self.cycle('polystrata')
    def test_external_port_untouched(self):
        with socket.socket() as s:
            s.bind(('127.0.0.1',self.a));s.listen(3);spec=self.spec();self.assertEqual(sm.run(spec,self.config,self.logs,poll=.05),1);self.assertTrue(sm.port_open(self.a));self.assertEqual(sm.active_status(self.config,self.logs)['state'],'failed');self.assertFalse(sm.stop(self.config,self.logs))
    def test_child_failure_cleanup(self):
        spec=self.spec();spec['engine_command']=[sys.executable,'-c','raise SystemExit(7)'];t,out=self.run_pair(spec);t.join(12);self.assertEqual(out,[1]);self.assertEqual(sm.active_status(self.config,self.logs)['state'],'failed');self.assertFalse(sm.port_open(self.b))
    def test_startup_timeout(self):
        spec=self.spec();spec['engine_command']=[sys.executable,'-c','import time;time.sleep(30)'];self.assertEqual(sm.run(spec,self.config,self.logs,poll=.05,startup_timeout=.4),1);self.assertFalse(sm.port_open(self.b));self.assertIn('timeout',sm.active_status(self.config,self.logs)['error'])
    def test_conflict_does_not_replace_active(self):
        spec=self.spec();rid='a'*32;sm.atomic_json(self.config/'active.json',{'id':rid})
        with sm.exclusive(self.config/'supervisor.lock'):self.assertEqual(sm.run(spec,self.config,self.logs,poll=.05),1)
        self.assertEqual(sm.read_json(self.config/'active.json'),{'id':rid})
if __name__=='__main__':unittest.main()
