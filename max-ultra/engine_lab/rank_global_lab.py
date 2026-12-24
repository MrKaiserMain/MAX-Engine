"""Compile actual pinned upstream ranker and isolated candidate, with ordered parity.
Requires C++20. No model or GPU; no change to Basalt. Timing is CPU only.
"""
import argparse,json,shutil,subprocess,sys,platform,statistics,hashlib
from pathlib import Path
import rank_global_patch as patch
HERE=Path(__file__).resolve().parent

def run(out,compiler='auto',sanitize=False):
    out=Path(out).resolve();out.mkdir(parents=True,exist_ok=False)
    cc=next((x for x in (['g++','clang++','cl'] if compiler=='auto' else [compiler]) if shutil.which(x)),None)
    r={'complete':False,'compiler':cc,'source_blob':patch.BLOB,'platform':platform.platform(),'inference_measured':False,'sanitizer':sanitize}
    try:
        if not cc:raise RuntimeError('Install a C++20 compiler or open x64 Native Tools Command Prompt')
        s=patch.checked((HERE/'upstream'/'tier_rank.hpp').read_bytes())
        r['candidate_source_sha256']=hashlib.sha256(patch.transform(s).encode()).hexdigest()
        (out/'reference.hpp').write_text(s,encoding='utf-8');(out/'candidate.hpp').write_text(patch.transform(s).replace('namespace basalt::','namespace max_candidate::'),encoding='utf-8')
        exe=out/('rank.exe' if sys.platform=='win32' else 'rank');src=HERE/'rank_global_bench.cpp'
        if cc=='cl':
            if sanitize:raise ValueError('Sanitizer mode requires GCC or Clang')
            cmd=[cc,'/nologo','/std:c++20','/O2','/EHsc','/I'+str(out),str(src),'/Fe:'+str(exe)]
        else:cmd=[cc,'-std=c++20','-O1' if sanitize else '-O3','-Wall','-Wextra','-Werror','-I'+str(out),str(src),'-o',str(exe)]+(['-fsanitize=address,undefined','-fno-omit-frame-pointer'] if sanitize else [])
        r['command']=cmd
        with (out/'build.log').open('wb') as log:subprocess.run(cmd,cwd=out,stdout=log,stderr=subprocess.STDOUT,check=True,timeout=240)
        result=json.loads(subprocess.check_output([str(exe)],cwd=out,text=True,timeout=240));
        if result.get('pass') is not True:raise ValueError('Ordered parity failed')
        r.update(complete=True,result=result)
    except (OSError,ValueError,RuntimeError,subprocess.SubprocessError) as e:r['error']=str(e)
    (out/'report.json').write_text(json.dumps(r,indent=2)+'\n',encoding='utf-8');return r

def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--out',required=True,type=Path);p.add_argument('--compiler',choices=['auto','g++','clang++','cl'],default='auto');p.add_argument('--sanitize',action='store_true');a=p.parse_args(argv);r=run(a.out,a.compiler,a.sanitize);print(json.dumps(r,indent=2));return 0 if r['complete'] else 1
if __name__=='__main__':raise SystemExit(main())
