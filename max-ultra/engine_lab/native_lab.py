"""Build and measure AVX2 candidate microkernels, independently of Qwen.
No network, no changes to engine or OS. Compiler must already be installed.
"""
import argparse
import ctypes
import json
import math
import os
import platform
import shutil
import subprocess
import sys
import time
from pathlib import Path

HERE=Path(__file__).resolve().parent
ROOT=HERE.parent

def cpu_ok():
    if platform.machine().lower() not in ('amd64','x86_64'):return False
    if os.name=='nt':
        # PF_AVX2_INSTRUCTIONS_AVAILABLE includes OS state support; target CPU
        # Ryzen 5600 supports FMA/F16C. The C++ code also needs both features.
        return bool(ctypes.windll.kernel32.IsProcessorFeaturePresent(40))
    try:
        flags=next(line.split(':',1)[1].split() for line in Path('/proc/cpuinfo').read_text().splitlines() if line.startswith('flags'))
        return {'avx2','fma','f16c'} <= set(flags)
    except (OSError,StopIteration):return False

def reduction(a,b):
    if isinstance(a,bool) or isinstance(b,bool) or not isinstance(a,(int,float)) or not isinstance(b,(int,float)) or not math.isfinite(a) or not math.isfinite(b) or a<=0 or b<=0:raise ValueError('invalid timing')
    return 100*(1-b/a)

def assess(q,f):
    # Admission only to full engine A/B, NEVER automatic installation.
    rows=q.get('benchmarks',[])
    if not q.get('pass') or not f.get('pass') or len(rows)!=16 or {(r['nt'],r['split']) for r in rows}!={(i,s) for i in range(1,9) for s in (False,True)}:raise ValueError('missing or failed native cases')
    if any(r['mismatches']!=0 or r.get('oracle_mismatches')!=0 for r in rows):raise ValueError('Q15 parity failed')
    splits=[reduction(r['baseline_ns'],r['candidate_ns']) for r in rows if r['split']]
    nt1=next(reduction(r['baseline_ns'],r['candidate_ns']) for r in rows if r['nt']==1 and r['split'])
    stages=f.get('stq_stages',[])
    if f.get('stq_prep_mismatches')!=0 or f.get('finish_mismatches')!=0 or {r['stage'] for r in stages}!={'prep_q15','finish'} or len(stages)!=2 or any(x['bit_mismatches'] for x in f['variants']):raise ValueError('FWHT parity/coverage failed')
    stage_gains={r['stage']:reduction(r['baseline_ns'],r['candidate_ns']) for r in stages}
    transform_gains=[reduction(r['ns_per_block']['baseline'],r['ns_per_block']['unroll']) for r in f['benchmarks']]
    return {'split_q15_nt1_reduction_percent':nt1,'split_q15_min_reduction_percent':min(splits),'q15_eligible_for_engine_ab':nt1>=5 and min(splits)>=-5,
            'fwht_stage_reductions_percent':stage_gains,'fwht_experimental_only':True,'fwht_eligible_for_further_research':min(stage_gains.values())>=5 and min(transform_gains)>=-5,
            'note':'Microkernel gate only. No claim of model speed or quality; full engine A/B is required.'}

def compile_cmd(compiler,src,exe,build,zen3=False):
    name=Path(compiler).stem.lower()
    if name in ('cl','cl.exe'):
        return [compiler,'/nologo','/std:c++17','/O2','/arch:AVX2','/fp:precise','/EHsc',str(src),'/Fo:'+str(build/(src.stem+'.obj')),'/Fe:'+str(exe)]
    return [compiler,'-std=c++17','-O3','-mavx2','-mfma','-mf16c','-mno-avx512f','-ffp-contract=off','-fno-fast-math']+(['-mtune=znver3'] if zen3 else [])+[str(src),'-o',str(exe)]

def main():
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('--compiler',choices=['auto','cl','g++','clang++'],default='auto');ap.add_argument('--out',type=Path,default=ROOT/'reports'/'engine_lab');ap.add_argument('--zen3',action='store_true',help='GCC/Clang: tune host scheduling for Zen 3 without changing ISA');args=ap.parse_args()
    if not cpu_ok():ap.exit(1,'AVX2/FMA/F16C x86-64 CPU required; this build is intended for Ryzen 5600.\n')
    compiler=next((x for n in (['cl','g++','clang++'] if args.compiler=='auto' else [args.compiler]) if (x:=shutil.which(n))),None)
    if not compiler:ap.exit(1,'No C++ compiler. On Windows open x64 Native Tools Command Prompt for VS Build Tools and run ENGINE_LAB.bat; see docs/ENGINE_LAB.md.\n')
    if args.zen3 and Path(compiler).stem.lower()=='cl':ap.exit(1,'Zen3 tuning requires GCC/Clang; MSVC baseline is still supported.\n')
    base=args.out.resolve();base.mkdir(parents=True,exist_ok=True)
    out=base/('run-'+time.strftime('%Y%m%d-%H%M%S')+'-'+str(os.getpid()));out.mkdir()
    version=subprocess.run([compiler] if Path(compiler).stem.lower()=='cl' else [compiler,'--version'],capture_output=True,text=True,errors='replace',timeout=15)
    report={'schema':1,'compiler':(version.stdout+'\n'+version.stderr).strip().splitlines()[:5],'platform':platform.platform(),'processor':platform.processor(),'commands':[],'benchmarks':{},'status':'incomplete','single_core_affinity':False,'zen3_tune':args.zen3}
    try:
        affinity=[]
        if os.name!='nt' and hasattr(os,'sched_getaffinity') and shutil.which('taskset'):
            core=min(os.sched_getaffinity(0));affinity=['taskset','-c',str(core)];report['single_core_affinity']=True
        for name in ('fwht_bench','q15_bench'):
            exe=out/(name+('.exe' if os.name=='nt' else ''));cmd=compile_cmd(compiler,HERE/(name+'.cpp'),exe,out,args.zen3);report['commands'].append(cmd)
            c=subprocess.run(cmd,cwd=out,capture_output=True,text=True,errors='replace',timeout=180);(out/(name+'.build.log')).write_text(c.stdout+'\n'+c.stderr,encoding='utf-8');c.check_returncode()
            r=subprocess.run(affinity+[str(exe)],cwd=out,capture_output=True,text=True,errors='replace',timeout=180);(out/(name+'.json')).write_text(r.stdout,encoding='utf-8');r.check_returncode();report['benchmarks'][name]=json.loads(r.stdout)
        report['decision']=assess(report['benchmarks']['q15_bench'],report['benchmarks']['fwht_bench']);report['status']='complete'
    except Exception as e:
        report['error']=str(e);print(f'ERROR: {e}',file=sys.stderr)
    finally:
        (out/'report.json').write_text(json.dumps(report,indent=2,ensure_ascii=False),encoding='utf-8')
    print('Report:',out/'report.json');print(json.dumps(report.get('decision',{}),indent=2));return 0 if report['status']=='complete' else 1
if __name__=='__main__':sys.exit(main())
