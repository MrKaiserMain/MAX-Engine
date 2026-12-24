"""Compile and test the isolated native byte/deadline controller (no CUDA)."""
from pathlib import Path
import argparse,json,math,shutil,subprocess,sys,platform

def validate(r):
    if r.get('pass') is not True or r.get('comparisons')!=24096 or r.get('ledger_checks')!=100000: raise ValueError('native correctness gate failed')
    for key in ('reference_ns','optimized_ns'):
        if not math.isfinite(r[key]) or r[key]<=0:raise ValueError('bad timing')
    for key in ('reference_samples','optimized_samples'):
        if len(r[key])!=12 or any(not math.isfinite(x) or x<=0 for x in r[key]):raise ValueError('bad samples')
    return r

def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--out',type=Path,required=True);p.add_argument('--compiler',choices=['auto','g++','clang++','cl'],default='auto');a=p.parse_args(argv)
    try:
        cc=next((x for x in (['g++','clang++','cl'] if a.compiler=='auto' else [a.compiler]) if shutil.which(x)),None)
        if not cc:raise ValueError('No C++17 compiler. Install one or use MSVC Developer Command Prompt.')
        out=a.out.resolve();out.mkdir(parents=True,exist_ok=False);exe=out/('byte_bench.exe' if sys.platform=='win32' else 'byte_bench');src=Path(__file__).with_name('byte_admission_bench.cpp').resolve()
        cmd=[cc,'/nologo','/std:c++17','/O2','/EHsc',str(src),'/Fe:'+str(exe)] if cc=='cl' else [cc,'-std=c++17','-O3',str(src),'-o',str(exe)]
        subprocess.run(cmd,cwd=out,check=True,timeout=180);r=validate(json.loads(subprocess.check_output([str(exe)],cwd=out,text=True,timeout=180)))
        r.update(compiler=cc,platform=platform.platform(),hardware_validated=False,note='Synthetic CPU subset selection benchmark, not inference. Credit ledger single-owner.')
        (out/'report.json').write_text(json.dumps(r,indent=2)+'\n',encoding='utf-8');print(json.dumps(r,indent=2));return 0
    except (OSError,ValueError,TypeError,KeyError,subprocess.SubprocessError) as e:print('FAILED:',e);return 1
if __name__=='__main__':raise SystemExit(main())
