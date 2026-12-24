import sys, subprocess, socket, time, threading, http.client, statistics,json, random
from pathlib import Path
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import argparse
parser=argparse.ArgumentParser(description='Synthetic loopback SSE comparison, not inference')
parser.add_argument('--baseline-app',type=Path,required=True)
parser.add_argument('--candidate-app',type=Path,default=Path(__file__).resolve().parent)
parser.add_argument('--out',type=Path,required=True)
a=parser.parse_args();old=a.baseline_app.resolve();new=a.candidate_app.resolve()
for root in (old,new):
 if not (root/'qwenmax.py').is_file():parser.error('Missing qwenmax.py in '+str(root))
EVENT=b'data: {"choices":[{"delta":{"content":"x"},"finish_reason":null}]}\n\n'
RESPONSE=EVENT*256+b'data: {"choices":[{"delta":{},"finish_reason":"stop"}],"usage":{"completion_tokens":256}}\n\ndata: [DONE]\n\n'
class Fixture(BaseHTTPRequestHandler):
 def log_message(self,*a):pass
 def do_POST(self):
  self.rfile.read(int(self.headers['Content-Length']));self.send_response(200);self.send_header('Content-Type','text/event-stream');self.send_header('Content-Length',str(len(RESPONSE)));self.end_headers();self.wfile.write(RESPONSE)
backend=ThreadingHTTPServer(('127.0.0.1',0),Fixture);threading.Thread(target=backend.serve_forever,daemon=True).start()
def free():
 with socket.socket() as s:s.bind(('127.0.0.1',0));return s.getsockname()[1]
ports={'direct':backend.server_port,'old':free(),'new':free()};procs=[]
body=json.dumps({'model':'qwen-base','messages':[{'role':'user','content':'fixture'}],'stream':True}).encode()
def call(port):
 c=http.client.HTTPConnection('127.0.0.1',port,timeout=10);start=time.perf_counter()
 try:
  c.request('POST','/v1/chat/completions',body,{'Content-Type':'application/json'});r=c.getresponse();data=r.read()
  if r.status!=200 or data!=RESPONSE:raise RuntimeError('Fixture mismatch')
  return (time.perf_counter()-start)*1000
 finally:c.close()
try:
 for key,root in [('old',old),('new',new)]:
  p=subprocess.Popen([sys.executable,'-c',f'from qwenmax import server,State;server(State({backend.server_port}),{ports[key]}).serve_forever()'],cwd=root,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL);procs.append(p)
  for _ in range(100):
   try:
    with socket.create_connection(('127.0.0.1',ports[key]),timeout=.1):break
   except OSError:time.sleep(.03)
  else:raise RuntimeError('startup')
 for _ in range(5):
  for k in ('direct','old','new'):call(ports[k])
 out={k:[] for k in ports}
 for i in range(30):
  for k in ('direct','old','new','new','old','direct') if i%2==0 else ('direct','new','old','old','new','direct'):out[k].append(call(ports[k]))
 med={k:statistics.median(v) for k,v in out.items()};print(med);print('new vs old',med['new']/med['old']);json.dump({'median_ms':med,'samples_ms':out,'events':256,'requests_per_arm':60,'order':'alternating balanced pairs; same backend; loopback synthetic, not model speed'},a.out.open('w',encoding='utf-8'),indent=2)
finally:
 for p in procs:p.terminate()
 for p in procs:p.wait(timeout=5)
 backend.shutdown();backend.server_close()
