import contextlib, io, json, os, sys, tempfile, threading, unittest, subprocess, shutil
from pathlib import Path
from unittest.mock import patch
from http.server import BaseHTTPRequestHandler, HTTPServer
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'engine_lab'))
import mission_lab as m, experience_memory as em, swap_patch as sp, build_candidate as bc, staging_lab as st, mission_report as mr
import fuzzy_knowledge as fk, ultra_tools as kb, ultra_agent as ua
from test_hybrid_lab import row

def arm(v,secs=1,slots=100):
    return row({},secs,variant_config=v,observed_slots=slots)

def paired():
    a,b=m.variant(),m.variant(('mtp',8));return a,b,[arm(a),arm(b,.8),arm(b,.85),arm(a)]

class MissionTests(unittest.TestCase):
    def test_draft_parser(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'draft';p.write_text('R temp=0 S=4\nW 4 2 0 1 2 3 .9 .8 .7\nW 4 1 0 2 3 4\nW 1 0 1 0 0 0\nW 4 4 0 1 2 3\nW 2 1 0 nan 1 1\nK 1 2 3\nX misc\n');r=m.draft_summary(p);self.assertEqual((r['requests'],r['lookup_events'],r['malformed'],r['other_records']),(1,1,2,1));self.assertEqual(r['rows'][1]['acceptance'],.5);self.assertEqual(r['rows'][1]['mean_verify_ms'],2.5);self.assertIsNone(r['rows'][0]['acceptance'])
    def test_missing_draft(self):
        with tempfile.TemporaryDirectory() as d:self.assertFalse(m.draft_summary(Path(d)/'missing')['available'])
    def test_config(self):
        c=m.cfg('pack',100);a=c['models'][0];self.assertEqual((a['expert-cache'],a['drafter'],a['spec'],a['kv']),(100,'mtp',4,'int8'));self.assertNotIn('engine',c);self.assertNotIn('expert-profile-save',a)
        with tempfile.TemporaryDirectory() as d:self.assertEqual(m.cfg('pack',100,diagnostic_dir=d)['engine']['trace-ring'],10)
        for n in (False,0,10240):
            with self.assertRaises(ValueError):m.cfg('pack',n)
    def test_clean_env(self):
        with patch.dict(os.environ,{'BASALT_MAX_SWAP_MIB':'999'}):self.assertNotIn('BASALT_MAX_SWAP_MIB',m.clean_env());self.assertEqual(m.clean_env(16)['BASALT_MAX_SWAP_MIB'],'16')
    def test_abba(self):
        a,b,r=paired();self.assertTrue(m.decision(r,a,b,100)['accepted']);r[1]['observed_slots']=99;self.assertFalse(m.decision(r,a,b,100)['accepted'])
    def test_abba_reject_quality_and_order(self):
        a,b,r=paired();r[2]['hybrid_tool']['correct']=False;self.assertFalse(m.decision(r,a,b,100)['accepted']);self.assertFalse(m.decision(r[:3],a,b,100)['accepted']);self.assertFalse(m.decision(list(reversed(r)),b,a,100)['accepted'])
    def test_weak_gain(self):
        a,b,r=paired();r[2]=arm(b,.98);self.assertFalse(m.decision(r,a,b,100)['accepted'])
    def test_screen_abba(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);e=root/'exe';p=root/'pack';e.write_bytes(b'exe');p.write_bytes(b'pack');calls=[]
            def runner(exe,pack,variant,port,out,**kw):
                c=kw['config_override'];a=c['models'][0];calls.append(a['spec']);self.assertIsNone(kw['after_workload']);self.assertNotIn('engine',c);self.assertNotIn('BASALT_MAX_SWAP_MIB',kw['launch_env']);(out/'auto.log').write_text('100 in the GPU cache');return row({},.8 if a['spec']==8 and a['drafter']=='mtp' else 1.)
            with patch.object(m.lab,'snapshot',return_value={'gpu':'fixture'}),contextlib.redirect_stdout(io.StringIO()):r=m.experiment(e,p,100,root/'out','spec',runner=runner,check=lambda:[],delay=0,origin='test fixture')
            self.assertTrue(r['complete']);self.assertTrue(r['decision']['accepted']);self.assertEqual(len(calls),8);self.assertFalse(r['installed']);self.assertEqual(json.loads((root/'out'/'summary.json').read_text()),r)
    def test_trace_http(self):
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*a):pass
            def do_POST(self):
                self.rfile.read(int(self.headers['Content-Length']));self.send_response(200 if self.path=='/v1/trace' else 404);self.end_headers();self.wfile.write(b'{"ok":true}')
        s=HTTPServer(('127.0.0.1',0),Handler);t=threading.Thread(target=s.serve_forever,daemon=True);t.start()
        try:
            with tempfile.TemporaryDirectory() as d:self.assertTrue(m.capture_trace(s.server_port,d)['trace_requested']);self.assertEqual(json.loads((Path(d)/'trace-response.json').read_text()),{'ok':True})
        finally:s.shutdown();s.server_close();t.join()
    def test_experience(self):
        a,b,r=paired();report={'protocol':m.VERSION,'mode':'spec','origin':'local hardware procedure','complete':True,'installed':False,'slots':100,'baseline':a,'candidate':b,'confirmation':r,'decision':m.decision(r,a,b,100),'identity':{'exe_sha256':'a'*64,'pack_size':1000,'pack_mtime_ns':1,'pack':'private path'}}
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'report.json';db=Path(d)/'kb.sqlite';p.write_text(json.dumps(report));em.publish(p,db);em.publish(p,db);c=kb.connect_db(db)
            try:rows=c.execute("SELECT body FROM knowledge WHERE kind='calibration'").fetchall();self.assertEqual(len(rows),1);self.assertNotIn('private path',rows[0][0])
            finally:c.close()
            report['origin']='demo';p.write_text(json.dumps(report))
            with self.assertRaises(ValueError):em.publish(p,db)
            report['origin']='local hardware procedure';report['decision']['median_reduction_percent']=99;p.write_text(json.dumps(report))
            with self.assertRaises(ValueError):em.publish(p,db)
    def test_html_escape(self):
        h=mr.render({'origin':'<script>alert(1)</script>','screen':[]});self.assertNotIn('<script>',h);self.assertIn('&lt;script&gt;',h)
    def test_cuda_blocked(self):
        with tempfile.TemporaryDirectory() as d,patch.object(st.shutil,'which',return_value=None):r=st.run(Path(d)/'out',cuda=True);self.assertFalse(r['complete']);self.assertFalse(r['inference_measured'])
    def test_fuzzy(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'kb.sqlite';kb.ensure_seed(p);c=kb.connect_db(p)
            try:
                with c:c.execute('INSERT INTO knowledge(title,body,source,kind) VALUES(?,?,?,?)',('Гиперпараметризация','Гиперпараметризация обучение','test:fixture','document'))
            finally:c.close()
            r=fk.search('гиперпараметризция обучение',path=p);self.assertEqual(r['results'][0]['source'],'test:fixture');self.assertEqual(r['results'][0]['match'],'fuzzy_lexical');self.assertEqual(fk.search('и как',path=p)['results'],[])
    def test_final_synthesis(self):
        calls=[]
        def invoke(req):
            calls.append(req.get('tool_choice'))
            if req.get('tool_choice')=='none':msg={'role':'assistant','content':'done'}
            else:msg={'role':'assistant','content':None,'tool_calls':[{'id':str(len(calls)),'function':{'name':'calculator','arguments':'{}'}}]}
            return {'choices':[{'message':msg}],'usage':{'completion_tokens':1}}
        with patch.object(ua,'MAX_ROUNDS',2):r=ua.complete({'messages':[{'role':'user','content':'вычисли 2+2'}],'max_tokens':100},invoke)
        self.assertEqual(calls,['auto','auto','none']);self.assertEqual(r['choices'][0]['message']['content'],'done')
    @unittest.skipUnless(shutil.which('git'),'git unavailable')
    def test_patch_fixture(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)/'src';p=root/sp.SOURCE;p.parent.mkdir(parents=True);src=sp.INCLUDE+'\n'+sp.OLD+'\n';p.write_text(src,encoding='utf-8');patchfile=Path(d)/'p.patch'
            with self.assertRaises(ValueError):sp.generate(root)
            with patch.object(sp,'BLOB',sp.blob_sha(src.encode())):patchfile.write_text(sp.generate(root),encoding='utf-8')
            subprocess.run(['git','apply','--check',str(patchfile)],cwd=root,check=True);subprocess.run(['git','apply',str(patchfile)],cwd=root,check=True);self.assertIn('maxswap::limit',p.read_text());self.assertTrue((root/sp.HEADER).is_file())
    @unittest.skipUnless(shutil.which('git'),'git unavailable')
    def test_isolated_checkout(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)/'repo';p=root/sp.SOURCE;p.parent.mkdir(parents=True);src=sp.INCLUDE+'\n'+sp.OLD+'\n';p.write_text(src,encoding='utf-8');
            for cmd in (['git','init','-q'],['git','add','.'],['git','-c','user.name=Fixture','-c','user.email=fixture@example.invalid','commit','-qm','fixture'],['git','tag','v0.11.0']):subprocess.run(cmd,cwd=root,check=True)
            with patch.object(sp,'BLOB',sp.blob_sha(src.encode())):r=bc.prepare(root,Path(d)/'out')
            self.assertTrue(r['complete'],r);self.assertFalse(r['built']);self.assertEqual(p.read_text(),src);self.assertIn('maxswap::limit',(Path(d)/'out'/'source'/sp.SOURCE).read_text())
if __name__=='__main__':unittest.main()
