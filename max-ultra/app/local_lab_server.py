"""Start the workspace with no inference backend and no GPU requirement."""
import argparse,os,webbrowser
from qwenmax import State,server

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--port',type=int,default=8091);p.add_argument('--no-browser',action='store_true');a=p.parse_args()
    if not 1024<=a.port<=65535 or a.port in (8080,8090):p.error('Choose a separate port, not 8080/8090')
    try:srv=server(State(backend_port=1,upstream_model='none',context=8192,token=os.environ.get('QWENMAX_TOKEN',''),engine='local',local_only=True),a.port)
    except OSError as e:p.exit(1,'Cannot bind local laboratory port: '+str(e)+'\n')
    url=f'http://127.0.0.1:{a.port}/';print('MAX local laboratory: '+url+'\nNo inference model. Close this console or press Ctrl+C to stop.',flush=True)
    try:
        if not a.no_browser:
            try:webbrowser.open(url)
            except Exception:print('Open '+url+' manually.',flush=True)
        srv.serve_forever()
    except KeyboardInterrupt:pass
    finally:srv.server_close()
if __name__=='__main__':main()
