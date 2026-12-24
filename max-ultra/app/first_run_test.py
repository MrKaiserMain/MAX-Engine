"""Short real-inference acceptance test. Only sends synthetic local prompts."""
from datetime import datetime
import argparse, os, secrets, http.client
from pathlib import Path
from deep_benchmark import trial, tool_trial, api_request
from service_manager import atomic_json
from max_paths import REPORTS

def check(port=8090, reports=REPORTS, requester=None, get=api_request):
    token=os.environ.get('QWENMAX_TOKEN',''); sid='first-'+secrets.token_hex(8)
    path=Path(reports)/f'first-run-{datetime.now():%Y%m%d-%H%M%S-%f}.json'
    health={}
    try:
        health=get(port,'/health',token=token)
        if not isinstance(health,dict) or health.get('status')!='ok' or health.get('engine') not in ('basalt','polystrata'):
            raise RuntimeError('Model not READY. Start MAX and wait.')
    except (OSError,ValueError,TypeError,RuntimeError,http.client.HTTPException) as exc:
        atomic_json(path,{'engine':health.get('engine') if isinstance(health,dict) else None,'passed':False,'completed':False,'checks':[],'error':'API unavailable or model not READY','note':'No inference ran.'})
        raise RuntimeError(f'Model not READY or API unavailable. Report: {path.name}') from exc
    args={'requester':requester} if requester else {}
    result={'engine':health.get('engine'),'version':health.get('version'),'context':health.get('context'),'passed':False,'completed':False,'checks':[],'note':'Synthetic smoke test only, not a model-quality or GPU performance comparison.'}
    atomic_json(path,result)
    try:
        result['checks'].append(trial(port,'qwen-max-fast',('math','Вычисли 6 × 7. Ответь только числом.', '42'),sid+'-a',token,cap=512,**args))
        atomic_json(path,result)
        result['checks'].append(tool_trial(port,'qwen-max',sid+'-b',token,cap=1024,secret_value=str(secrets.randbelow(900000)+100000),**args))
        ok=all(row.get('correct') is True and not row.get('error') for row in result['checks'])
        result.update(passed=ok,completed=True)
    finally:atomic_json(path,result)
    return ok,path,result

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--port',type=int,default=8090);a=p.parse_args()
    try:
        ok,path,result=check(a.port)
        for row in result['checks']:print(row['case'], 'PASS' if row['correct'] and not row.get('error') else 'FAIL', row.get('error') or '')
        print('Report:',path);return 0 if ok else 1
    except (OSError,ValueError,RuntimeError,TypeError) as e:print('ERROR:',str(e));return 1
if __name__=='__main__':raise SystemExit(main())
