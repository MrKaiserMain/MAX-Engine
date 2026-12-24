"""Run the standalone CPU ownership test or optional CUDA SM120 transfer test."""
import argparse,json,shutil,subprocess,sys
from pathlib import Path

def run(out, compiler='auto', cuda=False, reduce=False):
    if reduce:cuda=True
    out=Path(out).resolve();out.mkdir(parents=True,exist_ok=False)
    cc=next((x for x in (['nvcc'] if cuda else ['g++','clang++','cl'] if compiler=='auto' else [compiler]) if shutil.which(x)),None)
    report={'complete':False,'mode':'cuda-sm120-expert-reduce' if reduce else 'cuda-sm120-smoke' if cuda else 'cpu-ownership','compiler':cc,'inference_measured':False}
    try:
        if not cc:raise RuntimeError('Install CUDA Toolkit / Developer Command Prompt (CUDA) or a C++17 compiler (CPU).')
        src=Path(__file__).with_name('cuda_expert_reduce.cu' if reduce else 'cuda_staging_smoke.cu' if cuda else 'staging_test.cpp').resolve();exe=out/('staging.exe' if sys.platform=='win32' else 'staging')
        if cuda:cmd=[cc,'-arch=sm_120','-std=c++17','-O3',str(src),'-o',str(exe)]
        elif cc=='cl':cmd=[cc,'/nologo','/std:c++17','/O2','/EHsc',str(src),'/Fe:'+str(exe)]
        else:cmd=[cc,'-std=c++17','-O3','-Wall','-Wextra',str(src),'-o',str(exe)]
        with (out/'build.log').open('wb') as f:subprocess.run(cmd,cwd=out,stdout=f,stderr=subprocess.STDOUT,check=True,timeout=240)
        raw=subprocess.check_output([str(exe)],cwd=out,text=True,timeout=180);result=json.loads(raw)
        if result.get('pass') is not True:raise ValueError('Native parity failed')
        report.update(complete=True,result=result)
    except (OSError,ValueError,RuntimeError,subprocess.SubprocessError) as e:report['error']=str(e)
    (out/'report.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8');return report

def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--out',required=True,type=Path);p.add_argument('--compiler',choices=['auto','g++','clang++','cl'],default='auto');g=p.add_mutually_exclusive_group();g.add_argument('--cuda',action='store_true');g.add_argument('--reduce',action='store_true');a=p.parse_args(argv);r=run(a.out,a.compiler,a.cuda,a.reduce);print(json.dumps(r,indent=2));return 0 if r['complete'] else 1
if __name__=='__main__':raise SystemExit(main())
