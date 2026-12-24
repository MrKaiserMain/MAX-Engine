"""Opt-in Basalt trace capture and hardware ABBA. Never modifies active settings.
The offline proxy is not a GPU benchmark. All hardware results require this separate run.
"""
from __future__ import annotations
import argparse
import json
import hashlib
import secrets
from pathlib import Path
import re
import subprocess
import sys
import time
from datetime import datetime
from copy import deepcopy
from statistics import median

HERE=Path(__file__).resolve().parent
ROOT=HERE.parent
sys.path.insert(0,str(ROOT/'app'))
import memory_lab as lab
import hybrid_lab as hybrid
from ultra_engine import hash_file,PACKS
from max_paths import BASALT, BASALT_MODELS, REPORTS
from cache_planner import QWEN, VERSION, read_trace, read_profile, sha, dump_json

RELEASE='v0.11.0'

def check_engine(exe,pack,port=8080):
    exe=Path(exe).resolve();pack=Path(pack).resolve()
    if not exe.is_file() or not pack.is_file():raise ValueError('Install Basalt and Qwen first')
    if pack.name not in {x[0] for x in PACKS.values()}:raise ValueError('Only the pinned Qwen4 STQ packs are supported')
    if lab.busy(port) or lab.busy(8090):raise RuntimeError('Stop MAX and any existing engine first')
    issues=lab.preflight(lab.snapshot())
    if issues:raise RuntimeError('; '.join(issues))
    ver=subprocess.run([str(exe),'--version'],cwd=exe.parent.parent,capture_output=True,text=True,timeout=15,check=True)
    if not re.search(r'(?<![\d.])v?0\.11\.0(?![\d.])',ver.stdout+ver.stderr):raise ValueError('Only Basalt v0.11.0 is supported')
    return exe,pack

def capture_command(exe,pack,ids,dest,slots,base,max_new=256):
    if type(slots)!=int or not 1<=slots<QWEN[0]*QWEN[1] or type(max_new)!=int or not 64<=max_new<=1024:raise ValueError('Invalid slots or generation length')
    return [str(exe),'--model',str(pack),'--tokens-file',str(ids),'--dump-routing',str(dest),'--max-new',str(max_new),'--greedy','--max-context','8192','--kv','int8','--spec','0','--gpu','0','--adapt-swaps','0','--expert-cache',str(slots),'--expert-profile',str(base),'--ple-io','direct','--ram-reserve-mib','3072','--vram-reserve-mib','700']

def capture(exe,pack,ids,base,slots,out,max_new=256):
    exe,pack=check_engine(exe,pack);ids=Path(ids).resolve();base=Path(base).resolve();out=Path(out).resolve()
    if not ids.is_file() or not 0<ids.stat().st_size<=1024**2:raise ValueError('Missing or too large token-id fixture')
    read_profile(base,*QWEN[:2]);out.mkdir(parents=True,exist_ok=False)
    dest=out/'routing.bin'; log=out/'engine.log'; cmd=capture_command(exe,pack,ids,dest,slots,base,max_new)
    report={'complete':False,'identity':hybrid.identity(pack,exe,lab.snapshot()),'tokens_sha256':hash_file(ids),'baseline_sha256':hash_file(base),'slots':slots,'command':cmd,'trace_sha256':None,'note':'One-shot spec=0 routing capture; not a speed benchmark. Traces may reveal workload information; keep private.'}
    lab.atomic_json(out/'capture.json',report)
    try:
        with log.open('wb') as f:
            proc=subprocess.Popen(cmd,cwd=exe.parent.parent,stdout=f,stderr=subprocess.STDOUT)
            with lab.Watch(proc,extended=True) as watch:
                try:
                    status=proc.wait(timeout=900)
                    if status or watch.trip:raise RuntimeError('Capture failed or memory watchdog stopped it; see engine.log')
                finally:lab.stop_process(proc)
        t=read_trace(dest);report.update(complete=True,trace_sha256=t.sha256,records=t.records,memory=watch.summary())
    except (Exception,KeyboardInterrupt) as e:report['error']=str(e) or type(e).__name__
    finally:lab.atomic_json(out/'capture.json',report)
    return report

def load_plan(folder):
    folder=Path(folder).resolve();p=folder/'report.json'
    if p.stat().st_size>8*1024**2:raise ValueError('oversized report')
    r=json.loads(p.read_text(encoding='utf-8'))
    if r.get('protocol')!=VERSION or r.get('geometry')!=list(QWEN) or r.get('source')!='USER-SUPPLIED Basalt dumps (model identity not encoded in trace)' or r.get('proxy_gate_pass') is not True or r.get('candidate_exported') is not True or r.get('hardware_validated') is not False:raise ValueError('A real admitted trace plan is required; synthetic demos cannot enter A/B')
    n=r.get('slots');
    if type(n)!=int or not 1<=n<QWEN[0]*QWEN[1]:raise ValueError('invalid slot count')
    files={}
    for key in ('baseline','candidate'):
        path=folder/(key+'.prof');read_profile(path,*QWEN[:2]);raw=path.read_bytes()
        if sha(raw)!=r.get(key+'_profile_sha256'):raise ValueError('profile hash mismatch')
        files[key]=raw
    if files['baseline']==files['candidate']:raise ValueError('identical profiles')
    return r,files

def configuration(pack,slots,path,port):
    cfg=lab.configuration(pack,'auto',port);m=cfg['models'][0];m.update({'expert-cache':slots,'expert-profile':str(Path(path).resolve()),'adapt-swaps':0,'reproducible':True})
    m.pop('expert-profile-save',None);m.pop('expert-profile-save-every',None)
    return cfg

def observed_slots(log):
    # Fail closed when startup logging changes. Later elastic reallocations are
    # recorded separately: this only confirms startup count, not constant bytes.
    p=Path(log)
    if not p.is_file() or p.stat().st_size>32*1024**2:return None
    t=p.read_text(encoding='utf-8',errors='replace')
    matches=re.findall(r'(?im)\b(\d+)\s+in the GPU cache\b',t)
    return int(matches[0]) if matches and len(set(matches))==1 else None

def decision(rows,slots):
    if [r.get('arm') for r in rows]!=['A','B','B','A']:return {'passed':False,'reason':'incomplete ABBA'}
    if any(r.get('observed_slots')!=slots for r in rows):return {'passed':False,'reason':'startup slot count not confirmed equally in all arms; inspect logs'}
    values=[hybrid.score(r) for r in rows]
    if any(v is None for v in values):return {'passed':False,'reason':'quality or memory gate failed'}
    a,b,c,d=values; gains=[1-b/a,1-c/d,1-median([b,c])/median([a,d])]
    return {'passed':min(gains)>=.05,'reason':'workload gate (manual byte/placement review still required)' if min(gains)>=.05 else 'paired speedup below 5%','paired_reduction_percent':[100*x for x in gains[:2]],'median_reduction_percent':100*gains[2],'baseline_seconds':[a,d],'candidate_seconds':[b,c]}

def run_ab(exe,pack,folder,out,port=8080,runner=lab.run_candidate,check=None,delay=3):
    # Explicit experiment only; never writes active selection, even on a win.
    r,files=load_plan(folder);current=hybrid.identity(pack,exe,lab.snapshot())
    if r.get('capture_identity') is not None and r['capture_identity']!=current:raise ValueError('Capture belongs to a different model, engine or hardware')
    out=Path(out).resolve();out.mkdir(parents=True,exist_ok=False)
    for k,data in files.items():(out/(k+'.prof')).write_bytes(data)
    slots=r['slots'];nonce=secrets.token_hex(8); report={'protocol':'cache-ab-1','identity':current,'slots':slots,'fixture_nonce_sha256':hashlib.sha256(nonce.encode()).hexdigest(),'profile_hashes':{k:sha(v) for k,v in files.items()},'complete':False,'rows':[],'decision':None,'installed':False,'note':'Identical fixed slots and same pack, INT8, 8K, MTP4, adaptation off. Warm-ish filesystem, not cold disk. Startup slot count is verified from logs; compare actual bytes and long-context behavior manually. No auto activation.'}
    if check is None:check=lambda:lab.preflight(lab.snapshot())
    def save():lab.atomic_json(out/'summary.json',report)
    save()
    try:
        for i,arm in enumerate('ABBA'):
            issues=check()
            if issues:raise RuntimeError('; '.join(issues))
            if hybrid.identity(pack,exe,lab.snapshot())!=current:raise RuntimeError('Engine, pack or hardware identity changed')
            if any(hash_file(out/(k+'.prof'))!=sha(v) for k,v in files.items()):raise RuntimeError('Experimental profile changed')
            target=out/('baseline.prof' if arm=='A' else 'candidate.prof');d=out/f'{i+1}-{arm}';d.mkdir()
            print('Run',i+1,arm,flush=True)
            row=runner(exe,pack,'auto',port,d,agent=True,config_override=configuration(pack,slots,target,port),extra_workloads=hybrid.EXTRA,fixture_nonce=nonce)
            if hybrid.identity(pack,exe,lab.snapshot())!=current or any(hash_file(out/(k+'.prof'))!=sha(v) for k,v in files.items()):raise RuntimeError('Identity or profile changed during run')
            row.update(arm=arm,observed_slots=observed_slots(d/'auto.log'));report['rows'].append(row);save()
            if row.get('memory',{}).get('pressure_abort') or row.get('error'):raise RuntimeError('Engine/pressure failure; see report')
            if delay:time.sleep(delay)
        report['decision']=decision(report['rows'],slots);report['complete']=True
    except (Exception,KeyboardInterrupt) as e:report['error']=str(e) or type(e).__name__
    finally:save()
    return report

def main(argv=None):
    ap=argparse.ArgumentParser(description=__doc__);sub=ap.add_subparsers(dest='action',required=True)
    for action in ('capture','ab'):
        p=sub.add_parser(action);p.add_argument('--exe',type=Path,default=BASALT/'bin'/'basalt.exe');p.add_argument('--pack',type=Path,required=True);p.add_argument('--out',type=Path,required=True)
        if action=='capture':p.add_argument('--ids',type=Path,required=True);p.add_argument('--baseline',type=Path,required=True);p.add_argument('--slots',type=int,required=True);p.add_argument('--max-new',type=int,default=256)
        else:p.add_argument('--plan',type=Path,required=True)
    a=ap.parse_args(argv)
    try:
        if a.action=='capture':r=capture(a.exe,a.pack,a.ids,a.baseline,a.slots,a.out,a.max_new)
        else:
            exe,pack=check_engine(a.exe,a.pack);r=run_ab(exe,pack,a.plan,a.out)
        print('Report:',a.out);print(json.dumps(r.get('decision') or {'complete':r['complete'],'error':r.get('error')},indent=2));return 0 if r['complete'] else 1
    except (OSError,ValueError,RuntimeError,subprocess.SubprocessError) as e:print('ERROR:',e);return 1
if __name__=='__main__':raise SystemExit(main())
