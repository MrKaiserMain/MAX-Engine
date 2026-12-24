"""Hybrid 5.6: pure tests plus a real local fixture using the existing runner."""
import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import hybrid_lab as h
import hybrid_telemetry as t
import memory_lab as m


def row(opts, secs=1.0, **changes):
    r={'variant':'auto','agent':True,'error':None,'passed':len(m.CHECKS),'tool_call_passed':True,
       'workloads_completed':len(m.WORKLOAD),'workloads_passed':len(m.WORKLOAD),'session_passed':4,
       'workload_seconds':secs*len(m.WORKLOAD),'session_seconds':secs*4,
       'memory':{'min_available_ram_mib':3000,'pressure_abort':False},
       'checks':[{'case':x[0],'correct':True} for x in m.CHECKS],
       'workloads':[{'case':x[0],'correct':True,'seconds':secs} for x in m.WORKLOAD],
       'hybrid_extra':[{'case':x[0],'correct':True,'seconds':secs} for x in h.EXTRA],
       'session':[{'turn':i,'correct':True,'wall_s':secs} for i in range(1,5)],
       'hybrid_tool':{'case':'tool_roundtrip','correct':True,'error':None,'wall_s':secs},'options':opts,'id':h.ident(opts)}
    r.update(changes);return r

class HybridTests(unittest.TestCase):
    def test_allowed_config(self):
        opts={'mmap-experts':True,'resident-cpu-experts':True,'resident-budget-gib':4,'prefill-cpu-share':.3,'pool-workers':4,'ple-inflight':128}
        p=h.configuration('x.basalt',opts);a=p['models'][0];self.assertEqual({k:a[k] for k in opts},opts)
        self.assertEqual((a['max-context'],a['kv'],a['spec'],a['ram-reserve-mib'],a['ple-io'],a['max-running']),(8192,'int8',4,3072,'direct',1))
        self.assertEqual(p['server']['host'],'127.0.0.1')
    def test_reject_unsafe(self):
        for a in ({'kv':'nvfp4'},{'resident-budget-gib':True},{'pool-workers':999},{'resident-cpu-experts':True},{'ple-inflight':0},{'gpu':'all'},{'relaxed-drafting':True},{'prefill-cpu-share':float('nan')}):
            with self.subTest(a=a),self.assertRaises(ValueError):h.check_options(a)
    def test_plan_conditional(self):
        opts={'resident-budget-gib':4};a=h.plan('compute',opts,True);self.assertEqual(len(a),4);self.assertTrue(all(x['resident-budget-gib']==4 for x in a));self.assertEqual(opts,{'resident-budget-gib':4});self.assertEqual(len(h.plan('memory',{},True)),6);self.assertEqual(len(h.plan('io',opts)),2)
    def test_candidate_id(self):self.assertEqual(h.ident({'pool-workers':4,'ple-inflight':128}),h.ident({'ple-inflight':128,'pool-workers':4}));self.assertNotEqual(h.ident({}),h.ident({'pool-workers':4}))
    def test_gate(self):
        a=row({});self.assertEqual(h.score(a),9)
        for changes in ({'agent':False},{'tool_call_passed':False},{'memory':{'min_available_ram_mib':2000}},{'session_passed':3},{'error':'x'},{'hybrid_extra':[]},{'hybrid_tool':{'correct':False}}):self.assertIsNone(h.score(row({},**changes)))
    def test_duplicate_coverage(self):
        r=row({});r['workloads'][1]['case']=r['workloads'][0]['case'];self.assertIsNone(h.score(r))
        r=row({});r['session'][2]['turn']=1;self.assertIsNone(h.score(r))
    def test_invalid_time(self):
        for v in (float('nan'),float('inf'),0,-1,True):
            r=row({});r['hybrid_extra'][0]['seconds']=v;self.assertIsNone(h.score(r))
    def test_abba(self):
        b={'resident-budget-gib':4};rows=[row({},1.0),row(b,.8),row(b,.85),row({},1.1)];d=h.paired_decision(rows,b);self.assertTrue(d['accepted']);self.assertGreater(d['median_reduction_percent'],10)
        rows[2]=row(b,1.08);self.assertFalse(h.paired_decision(rows,b)['accepted'])
    def test_abba_tamper(self):
        b={'resident-budget-gib':4};rows=[row({}),row(b,.5),row(b,.5),row({})];self.assertFalse(h.paired_decision(rows[:3],b)['accepted']);rows[1]['options']={};self.assertFalse(h.paired_decision(rows,b)['accepted'])
    def test_best(self):
        self.assertEqual(h.best([row({}),row({'resident-budget-gib':4},.8)]),{'resident-budget-gib':4});self.assertEqual(h.best([row({}),row({'resident-budget-gib':4},.2,tool_call_passed=False)]),{})
    def test_prefer_reference_on_tie(self):
        self.assertEqual(h.best([row({'resident-budget-gib':4}),row({})]),{})
    def test_public_summary(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'winner';b={'resident-budget-gib':4};report={'identity':{'pack':'private path'},'selected':b,'complete':True,'confirmation':[row({}),row(b,.8),row(b,.8),row({})]};path.write_text(json.dumps(report));data=h.public_summary(path);self.assertTrue(data['available']);self.assertEqual(data['median_reduction_percent'],20);self.assertNotIn('private path',json.dumps(data));report['confirmation'][1]['hybrid_tool']['correct']=False;path.write_text(json.dumps(report));self.assertFalse(h.public_summary(path)['available'])
    def test_identity(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'p';e=Path(d)/'e';p.write_bytes(b'pack');e.write_bytes(b'exe');hw={'gpu':'x','driver':'y','ram_total_mib':16000};b={'resident-budget-gib':4};report={'identity':h.identity(p,e,hw),'complete':True,'selected':b,'confirmation':[row({}),row(b,.5),row(b,.5),row({})]};self.assertEqual(h.validate(report,p,e,hw),b)
            with self.assertRaises(ValueError):h.validate(report,p,e,dict(hw,driver='other'))
            e.write_bytes(b'changed')
            with self.assertRaises(ValueError):h.validate(report,p,e,hw)
    def run_fixture(self,d,mode):
        root=Path(d);p=root/'p';e=root/'e';p.write_bytes(b'pack');e.write_bytes(b'exe');winner=root/'winner.json';winner.write_text('old');calls=[]
        def runner(exe,pack,variant,port,out,agent,config_override,extra_workloads,fixture_nonce=None):
            cfg=config_override['models'][0];opts={k:cfg[k] for k in h.AXES if k in cfg and k!='vram-reserve-mib'}
            calls.append(opts);self.assertTrue(agent);self.assertEqual(extra_workloads,h.EXTRA)
            r=row({},.8 if mode=='win' and opts.get('resident-budget-gib')==4 else 1.0)
            if mode=='fail' and len(calls)==2:r['memory']['pressure_abort']=True
            return r
        with patch.object(h,'WINNER',winner),patch.object(m,'snapshot',return_value={'gpu':'fixture'}),contextlib.redirect_stdout(io.StringIO()):
            report=h.tune(e,p,root/'out',runner=runner,check=lambda:[],delay=0)
        self.assertEqual(json.loads((root/'out'/'summary.json').read_text()),report);return report,calls,winner
    def test_tune_win(self):
        with tempfile.TemporaryDirectory() as d:
            r,c,w=self.run_fixture(d,'win');self.assertTrue(r['complete']);self.assertTrue(r['decision']['accepted']);self.assertEqual(len(r['confirmation']),4);self.assertEqual(json.loads(w.read_text())['selected'],r['selected']);self.assertGreaterEqual(len(c),12)
    def test_tune_no_gain(self):
        with tempfile.TemporaryDirectory() as d:
            r,c,w=self.run_fixture(d,'tie');self.assertTrue(r['complete']);self.assertFalse(r['decision']['accepted']);self.assertEqual(w.read_text(),'old')
    def test_tune_abort(self):
        with tempfile.TemporaryDirectory() as d:
            r,c,w=self.run_fixture(d,'fail');self.assertFalse(r['complete']);self.assertEqual(len(c),2);self.assertEqual(w.read_text(),'old')
    def test_telemetry(self):
        self.assertEqual(t.cpu_percent((10,20),(12,30)),80);self.assertIsNone(t.cpu_percent((10,20),(9,30)));self.assertIsNone(t.cpu_percent(None,(1,1)));self.assertIsNone(t.cpu_percent((1,1),(1,1)))


class HybridProcess(unittest.TestCase):
    @unittest.skipIf(__import__('os').name=='nt','POSIX executable fixture only')
    def test_real_mock_engine(self):
        import socket,sys
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);exe=root/'bin'/'basalt';exe.parent.mkdir();pack=root/'pack';pack.touch()
            answers={prompt:json.dumps(expected,ensure_ascii=False,separators=(',',':')) if not isinstance(expected,str) else expected for _,prompt,expected in m.CHECKS+m.WORKLOAD+h.EXTRA};answers['Ответь только: OK.']='OK'
            code = r"""import json,sys
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
if sys.argv[1:3]==['config','check']:sys.exit(0)
cfg=json.load(open(sys.argv[3]));ANSWERS=ANSWERS_PLACEHOLDER
class H(BaseHTTPRequestHandler):
 def log_message(self,*a):pass
 def do_GET(self):
  self.send_response(200);self.end_headers();self.wfile.write(b'{"loaded":true}' if self.path=='/health' else b'fixture_counter 1\n')
 def do_POST(self):
  body=json.loads(self.rfile.read(int(self.headers['Content-Length'])));msg=body['messages'];prompt=msg[-1]['content'];self.send_response(200)
  if not body.get('stream'):
   self.send_header('Content-Type','application/json');self.end_headers();self.wfile.write(json.dumps({'choices':[{'finish_reason':'tool_calls','message':{'tool_calls':[{'function':{'name':'echo_number','arguments':'{"n":314159}'}}]}}]}).encode());return
  self.send_header('Content-Type','text/event-stream');self.end_headers();finish='stop'
  if body.get('tools') and msg[-1]['role']=='user':
   record=prompt.split('read record ',1)[1].split('.',1)[0];delta={'tool_calls':[{'index':0,'id':'call1','type':'function','function':{'name':'lookup_record','arguments':json.dumps({'id':record})}}]};finish='tool_calls'
  elif msg[-1]['role']=='tool':delta={'content':json.loads(prompt)['value']}
  elif msg[0]['role']=='system':
   if 'timeout for' in prompt:answer='211'
   elif 'owner for' in prompt:answer='team_06'
   elif 'retries for' in prompt:answer='2'
   else:answer=msg[0]['content'].split('Session marker ',1)[1].split('\n',1)[0]
   delta={'content':answer}
  else:delta={'content':ANSWERS[prompt]}
  for x in [{'choices':[{'delta':delta,'finish_reason':None}]},{'choices':[{'delta':{},'finish_reason':finish}],'usage':{'completion_tokens':10}}]:self.wfile.write(('data: '+json.dumps(x)+'\n\n').encode())
  self.wfile.write(b'data: [DONE]\n\n')
ThreadingHTTPServer(('127.0.0.1',cfg['server']['port']),H).serve_forever()
"""
            exe.write_text('#!'+sys.executable+'\n'+code.replace('ANSWERS_PLACEHOLDER',repr(answers)));exe.chmod(0o700)
            with socket.socket() as sock:sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
            real_busy=m.busy;opts={'resident-budget-gib':4,'prefill-cpu-share':.3};conf=h.configuration(pack,opts,port)
            with patch.object(m,'snapshot',side_effect=lambda:{'ram_available_mib':4096,'vram_used_mib':3000}),patch.object(m,'busy',side_effect=lambda p:False if p==8090 else real_busy(p)):
                r=m.run_candidate(exe,pack,'auto',port,root,agent=True,config_override=conf,extra_workloads=h.EXTRA)
            self.assertIsNone(r['error'],r);self.assertTrue(r['hybrid_tool']['correct'],r);self.assertTrue(r['hybrid_extra'][0]['correct']);self.assertEqual(r['session_passed'],4);self.assertFalse(real_busy(port));self.assertEqual(json.loads((root/'auto.json').read_text()),conf)

if __name__=='__main__':unittest.main()
