"""Local synthetic HTTP overhead test, not a model or GPU benchmark."""
import argparse,http.client,json,platform,statistics,threading,time
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
from qwenmax import server,State,dump
from session_bench import schema_report

EVENT=b'data: {"choices":[{"delta":{"content":"x"},"finish_reason":null}]}\n\n'
RESPONSE=EVENT*256+b'data: {"choices":[{"delta":{},"finish_reason":"stop"}],"usage":{"completion_tokens":256}}\n\ndata: [DONE]\n\n'
class Fixture(BaseHTTPRequestHandler):
    def log_message(self,*a):pass
    def do_POST(self):
        self.rfile.read(int(self.headers['Content-Length']));self.send_response(200);self.send_header('Content-Type','text/event-stream');self.send_header('Content-Length',str(len(RESPONSE)));self.end_headers();self.wfile.write(RESPONSE)

def call(port):
    c=http.client.HTTPConnection('127.0.0.1',port,timeout=10);start=time.perf_counter()
    try:
        c.request('POST','/v1/chat/completions',dump({'model':'qwen-base','messages':[{'role':'user','content':'fixture'}],'stream':True}),{'Content-Type':'application/json'});r=c.getresponse();data=r.read()
        if r.status!=200 or data!=RESPONSE:raise RuntimeError('Fixture mismatch')
        return (time.perf_counter()-start)*1000
    finally:c.close()

def main():
    ap=argparse.ArgumentParser();ap.add_argument('--out');a=ap.parse_args();backend=ThreadingHTTPServer(('127.0.0.1',0),Fixture);gateway=server(State(backend.server_port),0)
    for srv in (backend,gateway):threading.Thread(target=srv.serve_forever,daemon=True).start()
    results={'direct':[],'gateway':[]};ports={'direct':backend.server_port,'gateway':gateway.server_port}
    try:
        for k in ('direct','gateway')*3:call(ports[k])
        for _ in range(10):
            for k in ('direct','gateway','gateway','direct'):results[k].append(call(ports[k]))
    finally:
        for srv in (gateway,backend):srv.shutdown();srv.server_close()
    med={k:round(statistics.median(v),3) for k,v in results.items()}
    report={'platform':platform.platform(),'python':platform.python_version(),'schema':schema_report(),'fixture':{'sse_events':256,'response_bytes':len(RESPONSE),'requests_per_arm':20,'median_ms':med,'median_delta_ms':round(med['gateway']-med['direct'],3),'samples_ms':results},'note':'Synthetic loopback test with no token generation. Delta includes gateway plus forwarding/telemetry; not real GPU inference and not a v3-v4 speed comparison.'}
    print(json.dumps({**report,'fixture':{k:v for k,v in report['fixture'].items() if k!='samples_ms'}},indent=2));
    if a.out:Path(a.out).write_text(json.dumps(report,indent=2),encoding='utf-8')
if __name__=='__main__':main()
