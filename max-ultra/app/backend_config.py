"""Create a reversible copy of PolyStrata's generated config, not an engine patch."""
import argparse, json, os, secrets
from pathlib import Path

def make_config(source, dest, mode='upstream'):
    source,dest=Path(source),Path(dest)
    if source.resolve()==dest.resolve(): raise ValueError('Never overwrite the original configuration')
    cfg=json.loads(source.read_text(encoding='utf-8-sig'))
    args=cfg.get('args')
    if not isinstance(args,list) or not all(isinstance(s,str) for s in args) or '--model' not in args: raise ValueError('Unexpected PolyStrata config')
    # Only change the documented PLE IO strategy. Keep the upstream WDDM guard,
    # expert profile, KV choice, thread count and all other tuned settings.
    if mode=='direct':
        args=[a for a in args if a not in ('--ple-direct','--ple-mmap')]+['--ple-direct']
    elif mode=='mapped':
        args=[a for a in args if a not in ('--ple-direct','--ple-mmap')]
    elif mode!='upstream': raise ValueError('Unknown mode')
    cfg.update(args=args,host='127.0.0.1',port=8080,parallel=1)
    # Do not silently remove an existing configured secret.
    if cfg.get('api_key'): raise ValueError('Backend is authenticated: use attach mode and QWENMAX_BACKEND_KEY instead')
    tmp=dest.with_name('.'+dest.name+'-'+secrets.token_hex(6)+'.tmp')
    try:
        tmp.write_text(json.dumps(cfg,indent=2,ensure_ascii=False)+'\n',encoding='utf-8'); os.replace(tmp,dest)
    finally: tmp.unlink(missing_ok=True)
    return cfg

if __name__=='__main__':
    p=argparse.ArgumentParser(); p.add_argument('source');p.add_argument('dest');p.add_argument('--mode',choices=['direct','mapped','upstream'],default='upstream'); a=p.parse_args(); make_config(a.source,a.dest,a.mode); print('Engine config copy:',a.dest)
