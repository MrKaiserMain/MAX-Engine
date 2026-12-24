"""MAX 6.1 evidence-first hardware experiments. No profile activation. No remote API.
Profiling is separate from timing. Basalt's native policy stays enabled. Compare caps,
not per-window counterfactuals; exact task correctness required in all confirmation arms.
"""
from __future__ import annotations
import argparse, contextlib, hashlib, http.client, json, math, os, re, secrets, statistics, subprocess, sys, time
from pathlib import Path
from datetime import datetime
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'app'))
import memory_lab as lab
import hybrid_lab as hybrid
import cache_ab as cache
from max_paths import BASALT,REPORTS
from ultra_engine import hash_file
VERSION='mission-1'
BASE=('mtp',4)
CAPS=(('mtp',0),('mtp',4),('mtp',8),('mtp',16),('dmtp',4),('dmtp',8),('dflash2',4),('dflash2',8))

def draft_summary(path):
    """Pinned v0.11.0 W T a sfx pre_ms verify_ms tail_ms [conf...].
    a is accepted drafts (policy observes a+1). Do not infer emitted tokens from it.
    No counterfactual claim; each width was selected by upstream policy.
    """
    path=Path(path);groups={};malformed=other=requests=lookups=0
    if not path.is_file():return {'available':False,'reason':'No draft log'}
    if path.stat().st_size>64*1024**2:raise ValueError('Draft log exceeds 64 MiB')
    with path.open('r',encoding='utf-8',errors='replace') as f_in:
        for line in f_in:
            f=line.split()
            if not f:continue
            if f[0]=='R':requests+=1;continue
            if f[0]=='K':lookups+=1;continue
            if f[0]!='W':other+=1;continue
            try:
                if len(f)<7:raise ValueError()
                t,a,s=map(int,f[1:4]);ms=list(map(float,f[4:7]));conf=list(map(float,f[7:]));
                if not (1<=t<=128 and 0<=a<t and s in (0,1)) or any(not math.isfinite(x) or not 0<=x<=3600000 for x in ms) or any(not math.isfinite(x) or not 0<=x<=1 for x in conf):raise ValueError()
            except (ValueError,OverflowError):malformed+=1;continue
            key=(t,s);g=groups.setdefault(key,{'windows':0,'accepted':0,'offered':0,'phase_ms':[0.,0.,0.]});g['windows']+=1;g['accepted']+=a;g['offered']+=t-1
            g['phase_ms']=[x+y for x,y in zip(g['phase_ms'],ms)]
    rows=[]
    for (width,sfx),g in sorted(groups.items()):
        n=g['windows'];o=g['offered'];total=sum(g['phase_ms']);rows.append({'width':width,'suffix':bool(sfx),**g,'acceptance':g['accepted']/o if o else None,'mean_window_ms':total/n,'mean_verify_ms':g['phase_ms'][1]/n,'accepted_per_ms':g['accepted']/total if total>0 and math.isfinite(total) else None})
    return {'available':bool(rows),'requests':requests,'lookup_events':lookups,'malformed':malformed,'other_records':other,'rows':rows,'note':'Observed W records only, may include warmup. Timing phases overlap across requests; not a wall-clock breakdown or causal comparison.'}

def capture_trace(port,out):
    # The pinned server writes the flight recorder in the configured trace-dir.
    # No arbitrary remote URLs or file paths supplied by the response are opened.
    c=http.client.HTTPConnection('127.0.0.1',port,timeout=8)
    try:
        c.request('POST','/v1/trace',b'{}',{'Content-Type':'application/json'});r=c.getresponse();data=r.read(65537)
        status=r.status
        if status!=200 or len(data)>65536:return {'trace_requested':False,'http_status':status}
        (Path(out)/'trace-response.json').write_bytes(data);return {'trace_requested':True,'http_status':status}
    except (OSError,http.client.HTTPException) as e:return {'trace_requested':False,'error':type(e).__name__}
    finally:c.close()

def cfg(pack,slots,cap=BASE,port=8080,diagnostic_dir=None):
    if type(slots)is not int or not 1<=slots<10240 or tuple(cap) not in CAPS:raise ValueError('Require a fixed observed cache slot count and supported speculative cap')
    c=lab.configuration(pack,'auto',port);m=c['models'][0];m.update({'expert-cache':slots,'drafter':cap[0],'spec':cap[1]});m.pop('expert-profile-save',None);m.pop('expert-profile-save-every',None)
    if diagnostic_dir is not None:
        d=Path(diagnostic_dir).resolve();c['engine']={'decode-timing':True,'wait-stats':True,'draft-log':str(d/'draft.log'),'trace-ring':10,'trace-dir':str(d/'traces')}
    return c

def clean_env(swap_mib=0):
    if type(swap_mib)is not int or swap_mib not in (0,8,16,32,64,128):raise ValueError('Unsupported experimental cap')
    e=os.environ.copy();e.pop('BASALT_MAX_SWAP_MIB',None)
    if swap_mib:e['BASALT_MAX_SWAP_MIB']=str(swap_mib)
    return e

def valid_variant(x):
    if not isinstance(x,dict) or set(x)!={'drafter','spec','swap_mib'}:raise ValueError('Invalid variant')
    if (x['drafter'],x['spec']) not in CAPS or type(x['spec']) is not int or type(x['swap_mib']) is not int or x['swap_mib'] not in (0,8,16,32,64,128):raise ValueError('Invalid variant values')
    return x

def variant(cap=BASE,swap_mib=0):return valid_variant({'drafter':cap[0],'spec':cap[1],'swap_mib':swap_mib})

def score(r,slots):return hybrid.score(r) if isinstance(r,dict) and type(r.get('observed_slots')) is int and r.get('observed_slots')==slots else None

def decision(rows,baseline,candidate,slots):
    if baseline==candidate or not isinstance(rows,list) or len(rows)!=4 or any(not isinstance(r,dict) for r in rows) or [r.get('variant_config') for r in rows]!=[baseline,candidate,candidate,baseline]:return {'accepted':False,'reason':'Incomplete or mismatched ABBA'}
    vals=[score(r,slots) for r in rows]
    if any(v is None for v in vals):return {'accepted':False,'reason':'Quality, exact coverage, memory or slot gate failed'}
    a,b,c,d=vals;g=[1-b/a,1-c/d,1-statistics.median([b,c])/statistics.median([a,d])]
    return {'accepted':min(g)>=.05,'reason':'Paired >=5% reduction' if min(g)>=.05 else 'Gain below paired 5% threshold','paired_reduction_percent':[round(x*100,3) for x in g[:2]],'median_reduction_percent':round(g[2]*100,3),'baseline_seconds':[a,d],'candidate_seconds':[b,c]}

def experiment(exe,pack,slots,out,mode='profile',port=8080,full=False,runner=lab.run_candidate,check=None,delay=3,origin='local hardware procedure'):
    if mode not in ('profile','spec','swap'):raise ValueError('Invalid mode')
    cfg(pack,slots,BASE,port);out=Path(out).resolve();out.mkdir(parents=True,exist_ok=False)
    if check is None:check=lambda:lab.preflight(lab.snapshot())
    # Do not use a stock binary for the byte-cap sweep: a missing hook would give a fake A/B.
    if mode=='swap':
        # A marker is a sanity check, not an attestation of the binary's provenance.
        if Path(exe).stat().st_size>512*1024**2:raise ValueError('Engine binary exceeds inspection limit')
        with open(exe,'rb') as f:
            needle=b'BASALT_MAX_SWAP_MIB';tail=b'';found=False
            for block in iter(lambda:f.read(1024*1024),b''):
                if needle in tail+block:found=True;break
                tail=block[-len(needle):]
        if not found:raise ValueError('Byte-cap experiment requires separately compiled candidate with MAX marker')
    identity=hybrid.identity(pack,exe,lab.snapshot());base=variant();nonce=secrets.token_hex(8);report={'protocol':VERSION,'mode':mode,'origin':origin,'identity':identity,'slots':slots,'fixture_nonce_sha256':hashlib.sha256(nonce.encode()).hexdigest(),'complete':False,'baseline':base,'candidate':None,'screen':[],'confirmation':[],'decision':None,'installed':False,'note':'Local test suite only. Auto VRAM slot count excluded. No diagnostic instrumentation in speed arms. Warm filesystem, not cold disk. Raw logs remain local.'}
    def save():lab.atomic_json(out/'summary.json',report)
    def one(v,phase):
        valid_variant(v);issues=check()
        if issues:raise RuntimeError('; '.join(issues))
        if hybrid.identity(pack,exe,lab.snapshot())!=identity:raise RuntimeError('Engine, model or hardware identity changed')
        d=out/f'{phase}-{len(report[phase]):02d}';d.mkdir();print(phase,v,flush=True)
        config=cfg(pack,slots,(v['drafter'],v['spec']),port,d if mode=='profile' else None)
        r=runner(exe,pack,'auto',port,d,agent=True,config_override=config,extra_workloads=hybrid.EXTRA,after_workload=capture_trace if mode=='profile' else None,launch_env=clean_env(v['swap_mib']),fixture_nonce=nonce)
        if hybrid.identity(pack,exe,lab.snapshot())!=identity:raise RuntimeError('Engine, model or hardware identity changed during run')
        r['variant_config']=v;r['observed_slots']=cache.observed_slots(d/'auto.log');r['score_seconds']=score(r,slots)
        if mode=='profile':
            try:r['draft_summary']=draft_summary(d/'draft.log')
            except (ValueError,OSError) as e:r['draft_summary']={'available':False,'reason':str(e)}
        report[phase].append(r);save()
        if r.get('memory',{}).get('pressure_abort'):raise RuntimeError('Memory watchdog stopped experiment')
        if delay:time.sleep(delay)
        return r
    save()
    try:
        if mode=='profile':
            r=one(base,'screen');report['complete']=not bool(r.get('error'));report['decision']={'accepted':False,'reason':'Diagnostic run, deliberately not a speed comparison'}
        else:
            candidates=[base]+([variant(c) for c in CAPS if c!=BASE and (full or c in (('mtp',0),('mtp',8),('dmtp',8)))] if mode=='spec' else [variant(BASE,n) for n in ((8,16,32,64,128) if full else (16,32,64))])
            for v in candidates:one(v,'screen')
            if score(report['screen'][0],slots) is None:raise RuntimeError('Reference did not pass all gates')
            valid=[r for r in report['screen'] if score(r,slots) is not None];winner=min(valid,key=lambda r:(score(r,slots),r['variant_config']!=base));cand=winner['variant_config'];report['candidate']=cand
            if cand==base:report['decision']={'accepted':False,'reason':'Baseline won screening'}
            else:
                for v in (base,cand,cand,base):one(v,'confirmation')
                report['decision']=decision(report['confirmation'],base,cand,slots)
            report['complete']=True
    except (Exception,KeyboardInterrupt) as e:report['error']=str(e) or type(e).__name__
    finally:save()
    return report

def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__);sub=p.add_subparsers(dest='action',required=True)
    for name in ('profile','spec','swap'):
        q=sub.add_parser(name);q.add_argument('--exe',type=Path,default=BASALT/'bin'/'basalt.exe');q.add_argument('--pack',required=True,type=Path);q.add_argument('--slots',required=True,type=int);q.add_argument('--out',type=Path,required=True);q.add_argument('--full',action='store_true')
    q=sub.add_parser('draft-log');q.add_argument('file',type=Path)
    a=p.parse_args(argv)
    try:
        if a.action=='draft-log':print(json.dumps(draft_summary(a.file),indent=2));return 0
        exe,pack=cache.check_engine(a.exe,a.pack);r=experiment(exe,pack,a.slots,a.out,a.action,full=a.full);from mission_report import write;write(r,a.out/'report.html');print(json.dumps(r.get('decision') or {'error':r.get('error')},indent=2));return 0 if r['complete'] else 1
    except (OSError,ValueError,RuntimeError,subprocess.SubprocessError) as e:print('FAILED:',e);return 1
if __name__=='__main__':raise SystemExit(main())
