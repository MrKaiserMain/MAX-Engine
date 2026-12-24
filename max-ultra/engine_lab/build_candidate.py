"""Prepare separate local Basalt v0.11.0 source checkout and optional Qwen-only build.
Explicit user invocation. No remote downloads by this script; upstream CMake/uv
may fetch their locked dependencies. Never writes installed runtime or source.
"""
from pathlib import Path
import argparse,json,shutil,subprocess,sys,os
from make_patch import generate as q15_patch
from swap_patch import generate as swap_patch
from rank_patch import generate as rank_patch
from rank_global_patch import generate as rank_global_patch

def run(cmd,cwd=None,timeout=120):return subprocess.run(cmd,cwd=cwd,check=True,timeout=timeout)

def prepare(source,out,kind='swap',build=False):
    source=Path(source).resolve();out=Path(out).resolve()
    if not source.is_dir() or not (source/'.git').exists():raise ValueError('Choose a local Git checkout of upstream Basalt')
    if out.exists() or out.is_relative_to(source) or source.is_relative_to(out):raise ValueError('Choose a new independent output directory outside source')
    if kind not in ('swap','q15','both','rank','rank-global','stock'):raise ValueError('Invalid patch')
    for tool in ('git',)+(('cmake','nvcc') if build else ()):
        if not shutil.which(tool):raise RuntimeError('Missing '+tool+'; use a developer prompt and install full CUDA Toolkit for source builds')
    if build and os.name=='nt' and not shutil.which('cl'):raise RuntimeError('Open x64 Native Tools Command Prompt for MSVC')
    out.mkdir(parents=True,exist_ok=False);clone=out/'source';hooks=out/'empty-hooks';hooks.mkdir();report={'complete':False,'built':False,'kind':kind,'source_only':True,'steps':[],'note':'No installation or replacement; complete upstream GPU parity and A/B are required.'}
    def save(): (out/'build-report.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
    save()
    try:
        # Clone from local object store only; no hooks/templates, no submodule init.
        run(['git','-c','core.hooksPath='+str(hooks),'clone','--no-hardlinks','--no-checkout','--no-recurse-submodules','--template=',str(source),str(clone)])
        run(['git','-c','core.autocrlf=false','-c','core.hooksPath='+str(hooks),'checkout','--detach','refs/tags/v0.11.0'],clone)
        report['revision']=subprocess.check_output(['git','rev-parse','HEAD'],cwd=clone,text=True,timeout=15).strip()
        for name,gen in [('q15',q15_patch),('swap',swap_patch),('rank',rank_patch),('rank-global',rank_global_patch)]:
            if kind!=name and not (kind=='both' and name in ('q15','swap')):continue
            p=out/(name+'.patch');p.write_text(gen(clone),encoding='utf-8',newline='\n');run(['git','apply','--check',str(p)],clone);run(['git','apply',str(p)],clone);report['steps'].append(name+' patch applied in isolated clone');save()
        report['complete']=True
        report['commands']=[['cmake','--preset','release','-DBASALT_MODELS=qwen4exp','-DBUILD_TESTING=ON']+(['-DBASALT_HOST_TUNE=znver3'] if os.name!='nt' else []),['cmake','--build','--preset','release','--parallel','3'],['ctest','--test-dir','build','--output-on-failure','-C','Release']]
        if build:
            for cmd in report['commands'][:2]:run(cmd,clone,7200)
            report['built']=True;report['source_only']=False
            # GPU tests not launched automatically; may need a model/extra fixtures.
        save();return report
    except (Exception,KeyboardInterrupt) as e:report['complete']=False;report['error']=str(e) or type(e).__name__;save();return report

def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('source',type=Path);p.add_argument('--out',required=True,type=Path);p.add_argument('--kind',choices=['swap','q15','both','rank','rank-global','stock'],default='swap');p.add_argument('--build',action='store_true');a=p.parse_args(argv)
    try:r=prepare(a.source,a.out,a.kind,a.build);print(json.dumps(r,indent=2));return 0 if r['complete'] else 1
    except (OSError,ValueError,RuntimeError) as e:print('FAILED:',e);return 1
if __name__=='__main__':raise SystemExit(main())
