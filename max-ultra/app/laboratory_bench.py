"""Reproducible CPU/loopback benchmark. No model or GPU is involved.
Compare explicit deterministic execution to the same operation in a two-round
mock tool loop. The mock returns instantly: numbers are software overhead only.
"""
import argparse,http.client,json,statistics,threading,time
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
from qwenmax import State,server

class Backend(BaseHTTPRequestHandler):
    calls=0
    def log_message(self,*args):pass
    def do_POST(self):
        type(self).calls+=1
        req=json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        if req['messages'][-1]['role']=='tool':
            v=json.loads(req['messages'][-1]['content'])['result'];d={'choices':[{'message':{'content':str(int(v))},'finish_reason':'stop'}],'usage':{'completion_tokens':3}}
        else:
            d={'choices':[{'message':{'tool_calls':[{'id':'one','type':'function','function':{'name':'calculate','arguments':'{"expression":"(125*8)/4"}'}}]},'finish_reason':'tool_calls'}],'usage':{'completion_tokens':10}}
        raw=json.dumps(d).encode();self.send_response(200);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(raw)));self.end_headers();self.wfile.write(raw)

def run(n=40):
    if not 4<=n<=200:raise ValueError('n must be 4..200')
    b=ThreadingHTTPServer(('127.0.0.1',0),Backend);g=server(State(b.server_port,'fixture'),0)
    ts=[threading.Thread(target=x.serve_forever,daemon=True) for x in (b,g)]
    for t in ts:t.start()
    modes={'local':('/ultra/local/run',{'name':'calculate','arguments':{'expression':'(125*8)/4'}}),'mock_agent':('/v1/ultra/chat',{'model':'qwen-max','messages':[{'role':'user','content':'вычисли (125*8)/4'}],'max_tokens':128,'stream':False})}
    samples={k:[] for k in modes}
    try:
        for i in range(n+2):
            for mode in (list(modes) if i%2==0 else list(reversed(modes))):
                path,payload=modes[mode];before=Backend.calls;c=http.client.HTTPConnection('127.0.0.1',g.server_port,timeout=10);start=time.perf_counter()
                try:c.request('POST',path,json.dumps(payload),{'Content-Type':'application/json'});r=c.getresponse();data=json.loads(r.read());assert r.status==200,data
                finally:c.close()
                ms=(time.perf_counter()-start)*1000;calls=Backend.calls-before
                answer=data['result']['result'] if mode=='local' else int(data['choices'][0]['message']['content'])
                assert answer==250 and calls==(0 if mode=='local' else 2),(mode,data,calls)
                if i>=2:samples[mode].append({'ms':ms,'mock_backend_calls':calls,'correct':True})
    finally:
        for x in (g,b):x.shutdown();x.server_close()
        for t in ts:t.join()
    import math
    return {'note':__doc__,'n_per_mode':n,'samples':samples,'summary':{k:{'median_ms':statistics.median(r['ms'] for r in v),'p95_ms':sorted(r['ms'] for r in v)[math.ceil(.95*len(v))-1],'mock_backend_calls':sum(r['mock_backend_calls'] for r in v),'correct':sum(r['correct'] for r in v)} for k,v in samples.items()}}
if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--n',type=int,default=40);p.add_argument('--out',type=Path);a=p.parse_args();d=run(a.n);s=json.dumps(d,indent=2)
    if a.out:a.out.write_text(s,encoding='utf-8')
    print(json.dumps(d['summary'],indent=2))
