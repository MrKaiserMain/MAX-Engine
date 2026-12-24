"""MAX 5.6: staged, quality-gated heterogeneous Basalt tuning.
No inference simulation masquerading as hardware measurements. Existing Memory Lab
is unchanged by default. Local engine only; never runs two engines at once.
"""
import argparse
import hashlib
import json
import os
import platform
import statistics
import secrets
import subprocess
import time
from datetime import datetime
from pathlib import Path

import memory_lab as lab
from max_paths import BASALT, CONFIG, REPORTS
from ultra_engine import hash_file

PROTOCOL = 'hybrid-1'
WINNER = CONFIG / 'hybrid-winner.json'
# Reference: Basalt v0.11.0 docs/configuration/index.md. No lossy flags.
AXES = {
    'resident-budget-gib': (4, 6, 8),
    'mmap-experts': (True,),
    'resident-cpu-experts': (True,),
    'prefill-cpu-share': (0.0, 0.3, 0.6),
    'pool-workers': (4, 6),
    'ple-inflight': (64, 128, 256),
    'ple-row-cache': (262144, 1048576),
    'adapt-swaps': (32, 96),
    'vram-reserve-mib': (700, 1024),
}
# Explicit values only, no arbitrary engine flags; 8K INT8 and unchanged spec4.
# Unique records exercise longer prefill without a repeated boilerplate prefix.
EXTRA = [('inventory', 'Read the inventory. Return ONLY the exact serial of part 137.\n' + '\n'.join(f'part {i:03d}: serial R{(i*7919+71)%100000:05d}; owner team-{i%11}; priority {i%7}' for i in range(160)), f'R{(137*7919+71)%100000:05d}')]

def check_options(options):
    if type(options) is not dict: raise ValueError('Options must be an object')
    for key, value in options.items():
        if key not in AXES or not any(type(value) is type(v) and value == v for v in AXES[key]):
            raise ValueError(f'Unsupported hybrid option: {key}')
    if options.get('resident-cpu-experts') and not options.get('mmap-experts'):
        raise ValueError('resident-cpu-experts requires mmap-experts')
    return options

def canonical(options):
    return json.dumps(check_options(options), sort_keys=True, separators=(',', ':'))

def ident(options):
    return hashlib.sha256(canonical(options).encode()).hexdigest()[:16]

def configuration(pack, options, port=8080, learn=None):
    cfg = lab.configuration(pack, 'auto', port, learn)
    cfg['models'][0].update(check_options(options))
    return cfg

def plan(stage, incumbent, full=False):
    """Conditional coordinate search; the original incumbent stays eligible."""
    check_options(incumbent)
    if stage == 'memory':
        candidates = [{}, {'resident-budget-gib':4}, {'resident-budget-gib':6},
                      {'mmap-experts':True, 'resident-cpu-experts':True, 'resident-budget-gib':4}]
        if full: candidates.extend([{'resident-budget-gib':8}, {'mmap-experts':True}])
    elif stage == 'compute':
        candidates = [dict(incumbent, **{'prefill-cpu-share':x}) for x in (0.0,0.3)]
        if full:
            candidates += [dict(incumbent, **{'prefill-cpu-share':0.6,'pool-workers':x}) for x in (4,6)]
    elif stage == 'io':
        candidates = [dict(incumbent, **{'ple-inflight':128}),
                      dict(incumbent, **{'ple-row-cache':262144,'ple-inflight':64})]
        if full:
            candidates += [dict(incumbent, **{'adapt-swaps':32}), dict(incumbent, **{'vram-reserve-mib':1024})]
    else: raise ValueError('Invalid stage')
    return candidates

def score(row):
    if not isinstance(row,dict) or not lab.eligible(row) or row.get('agent') is not True: return None
    # Check exact coverage, not just summary counters.
    for key, expected, label in [('checks',lab.CHECKS,'case'),('workloads',lab.WORKLOAD,'case'),('hybrid_extra',EXTRA,'case')]:
        values=row.get(key)
        if not isinstance(values,list) or not all(isinstance(v,dict) for v in values) or [v.get(label) for v in values] != [v[0] for v in expected] or not all(v.get('correct') is True for v in values): return None
    turns=row.get('session')
    if not isinstance(turns,list) or not all(isinstance(x,dict) for x in turns) or [x.get('turn') for x in turns] != [1,2,3,4] or not all(x.get('correct') is True for x in turns): return None
    tool=row.get('hybrid_tool')
    if not isinstance(tool,dict) or tool.get('case')!='tool_roundtrip' or tool.get('correct') is not True or tool.get('error'):return None
    times=[x.get('seconds') for x in row['workloads']+row['hybrid_extra']]+[x.get('wall_s') for x in turns]+[tool.get('wall_s')]
    if not all(lab.positive_finite(x) for x in times): return None
    return sum(times)

def best(rows):
    candidates=[(score(r),canonical(r['options']),r['options']) for r in rows if score(r) is not None]
    return min(candidates,key=lambda x:(x[0],len(x[2]),x[1]))[2] if candidates else None

def paired_decision(rows, candidate, threshold=.05):
    """Require both adjacent pairs and the combined median to improve >=5%.
    ABBA reduces order effects, but two pairs are not a confidence interval.
    """
    expected=[ident({}),ident(candidate),ident(candidate),ident({})]
    if not candidate or not isinstance(rows,list) or len(rows)!=4 or not all(isinstance(r,dict) for r in rows) or [r.get('id') for r in rows]!=expected or [r.get('options') for r in rows]!=[{},candidate,candidate,{}]:
        return {'accepted':False,'reason':'incomplete or mismatched ABBA'}
    values=[score(r) for r in rows]
    if any(v is None for v in values): return {'accepted':False,'reason':'quality or memory gate failed'}
    a1,b1,b2,a2=values
    gains=[1-b1/a1,1-b2/a2,1-statistics.median([b1,b2])/statistics.median([a1,a2])]
    return {'accepted':all(x>=threshold for x in gains),'reason':'paired threshold' if all(x>=threshold for x in gains) else 'insufficient repeatable improvement','paired_reduction_percent':[round(x*100,3) for x in gains[:2]],'median_reduction_percent':round(gains[2]*100,3),'baseline_seconds':[a1,a2],'candidate_seconds':[b1,b2]}

def identity(pack,exe,hardware):
    pack=Path(pack).resolve();exe=Path(exe).resolve();st=pack.stat()
    return {'protocol':PROTOCOL,'release':lab.RELEASE,'pack':str(pack),'pack_size':st.st_size,'pack_mtime_ns':st.st_mtime_ns,'exe':str(exe),'exe_sha256':hash_file(exe),'hardware':{k:hardware.get(k) for k in ('gpu','driver','vram_total_mib','ram_total_mib')},'cpu':platform.processor() or os.environ.get('PROCESSOR_IDENTIFIER') or platform.machine(),'logical_cpus':os.cpu_count()}

def validate(report,pack,exe,hardware):
    if not isinstance(report,dict) or report.get('identity')!=identity(pack,exe,hardware) or report.get('complete') is not True: raise ValueError('Hybrid report no longer matches pack, binary or hardware.')
    selected=check_options(report.get('selected'))
    if not paired_decision(report.get('confirmation',[]),selected)['accepted']: raise ValueError('No verified hybrid winner.')
    return selected

def tune(exe,pack,out,port=8080,full=False,runner=lab.run_candidate,check=None,delay=3,install=True):
    """Persist every trial. Never overwrite an earlier winner on failure/no gain."""
    if check is None: check=lambda: lab.preflight(lab.snapshot())
    out=Path(out);out.mkdir(parents=True,exist_ok=False)
    nonce=secrets.token_hex(8)
    report={'identity':identity(pack,exe,lab.snapshot()),'fixture_nonce_sha256':hashlib.sha256(nonce.encode()).hexdigest(),'screen':[],'confirmation':[],'complete':False,'selected':None,'decision':None,'note':'Warm-ish OS cache, one model, INT8, 8K, MTP4, exact tasks. No cold-cache or universal speed claim.'}
    seen=set()
    def save(): lab.atomic_json(out/'summary.json',report)
    def run(options,phase):
        issues=check()
        if issues: raise RuntimeError('; '.join(issues))
        if identity(pack,exe,lab.snapshot())!=report['identity']:raise RuntimeError('Engine, pack or hardware identity changed')
        key=ident(options);directory=out/f'{phase}-{len(report[phase]):02d}-{key}';directory.mkdir()
        print(phase,key,options,flush=True)
        row=runner(exe,pack,'auto',port,directory,agent=True,config_override=configuration(pack,options,port),extra_workloads=EXTRA,fixture_nonce=nonce)
        if identity(pack,exe,lab.snapshot())!=report['identity']:raise RuntimeError('Engine, pack or hardware identity changed during run')
        row['options']=dict(options);row['id']=key;row['score_seconds']=score(row);report[phase].append(row);save()
        if row.get('memory',{}).get('pressure_abort'): raise RuntimeError('Memory watchdog stopped sweep')
        if delay: time.sleep(delay)
        return row
    save()
    try:
        incumbent={}
        for stage in ('memory','compute','io'):
            for opts in plan(stage,incumbent,full):
                k=ident(opts)
                if k not in seen: run(opts,'screen');seen.add(k)
            if stage=='memory' and score(report['screen'][0]) is None: raise RuntimeError('Reference failed; no defensible speed comparison. Diagnose baseline first.')
            incumbent=best(report['screen'])
            if incumbent is None: raise RuntimeError('No quality-gated screening candidate')
        # Even if baseline wins screening, no new profile needs to replace it.
        if not incumbent:
            report['decision']={'accepted':False,'reason':'reference won screening'};report['complete']=True;return report
        for opts in ({},incumbent,incumbent,{}): run(opts,'confirmation')
        report['decision']=paired_decision(report['confirmation'],incumbent)
        report['complete']=True
        if report['decision']['accepted']:
            report['selected']=incumbent
            if install: lab.atomic_json(WINNER,report)
    except (Exception,KeyboardInterrupt) as exc:
        report['error']=str(exc) or type(exc).__name__
        print('Stopped:',report['error'],flush=True)
    finally: save()
    return report

def public_summary(path=None):
    """Historical result only; do not perform hardware probes from the UI."""
    try:
        f=Path(path or WINNER)
        if f.stat().st_size>8*1024*1024:return {'available':False}
        r=json.loads(f.read_text(encoding='utf-8'));opts=check_options(r['selected']);d=paired_decision(r['confirmation'],opts)
        if r.get('complete') is not True or not d['accepted']:return {'available':False}
        return {'available':True,'options':opts,'median_reduction_percent':d['median_reduction_percent'],'paired_reduction_percent':d['paired_reduction_percent'],'baseline_seconds':d['baseline_seconds'],'candidate_seconds':d['candidate_seconds'],'historical':True}
    except (OSError,ValueError,TypeError,KeyError,AttributeError):return {'available':False}

def main():
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('action',choices=['tune','config','plan']);ap.add_argument('--pack');ap.add_argument('--exe',default=str(BASALT/'bin'/'basalt.exe'));ap.add_argument('--port',type=int,default=8080);ap.add_argument('--full',action='store_true');ap.add_argument('--out');a=ap.parse_args()
    if a.action=='plan':
        print(json.dumps({s:plan(s,{},a.full) for s in ('memory','compute','io')},indent=2));return
    if not a.pack: ap.error('--pack required')
    pack=Path(a.pack).resolve();exe=Path(a.exe).resolve()
    if not pack.is_file() or not exe.is_file(): ap.error('Install Basalt and Qwen first')
    if not 1024<=a.port<=65535 or a.port in (8090,8091): ap.error('Invalid engine port')
    if a.action=='config':
        if not a.out: ap.error('--out required')
        options=validate(json.loads(WINNER.read_text(encoding='utf-8')),pack,exe,lab.snapshot())
        # Replay the measured start policy. A learned placement from another workload
        # was not part of ABBA; do not silently introduce it in the winning profile.
        lab.atomic_json(a.out,configuration(pack,options,a.port));return
    if lab.busy(a.port) or lab.busy(8090): ap.error('Stop MAX and engine before calibration')
    v=subprocess.run([str(exe),'--version'],cwd=exe.parent.parent,capture_output=True,text=True,timeout=15,check=True)
    import re
    if not re.search(r'(?<![\d.])v?'+re.escape(lab.RELEASE.lstrip('v'))+r'(?![\d.])',v.stdout+v.stderr): ap.error('Engine version mismatch')
    out=REPORTS/('hybrid-'+datetime.now().strftime('%Y%m%d-%H%M%S-%f'))
    result=tune(exe,pack,out,a.port,a.full);print('Report:',out/'summary.json');print(json.dumps(result.get('decision'),indent=2))
    if not result['complete']: raise SystemExit(1)

if __name__=='__main__':main()
