"""CPU-side microbenchmarks. No model, network or GPU is involved.
Use --baseline-zip to compare the actual previous trusted source archive.
"""
import argparse, importlib.util, json, statistics, tempfile, time, zipfile
from pathlib import Path
import qwenmax as current
import ultra_tools as kb

def timing(fn,n):
    for _ in range(5):fn()
    samples=[]
    for _ in range(n):
        start=time.perf_counter_ns();fn();samples.append((time.perf_counter_ns()-start)/1e6)
    return {'samples':n,'median_ms':round(statistics.median(samples),5),'p95_ms':round(sorted(samples)[(95*n+99)//100-1],5)}

def fixture():
    messages=[{'role':'system','content':'Project rules.'}]
    tools=[{'type':'function','function':{'name':f'tool_{i}','description':'read metadata','parameters':{'type':'object','properties':{'path':{'type':'string'},'limit':{'type':'integer'}},'required':['path']}}} for i in range(39)]
    for i in range(32):
        messages += [{'role':'user','content':'Inspect this excerpt. '+('abc xyz ' * 45)}, {'role':'assistant','content':None,'tool_calls':[{'id':f'call_{i}','type':'function','function':{'name':'tool_0','arguments':'{"path":"source.py"}'}}]}, {'role':'tool','tool_call_id':f'call_{i}','content':'result '+('line of code\n'*150)}, {'role':'assistant','content':'Checked the file.'}]
    messages.append({'role':'user','content':'Audit this architecture.'})
    return {'model':'qwen-max','messages':messages,'tools':tools,'stream':True}

def old_module(path,root):
    # Read source only from the explicitly provided, trusted previous package.
    with zipfile.ZipFile(path) as z:
        names=[n for n in z.namelist() if n.endswith('/qwenmax.py') or n=='qwenmax.py']
        if len(names)!=1:raise ValueError('Expected exactly one qwenmax.py in baseline archive')
        dest=root/'baseline_qwenmax.py';dest.write_bytes(z.read(names[0]))
    spec=importlib.util.spec_from_file_location('baseline_qwenmax',dest);mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod);return mod

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--baseline-zip',type=Path);p.add_argument('--out',type=Path);a=p.parse_args()
    with tempfile.TemporaryDirectory() as d:
        root=Path(d);payload=fixture();serialized=current.dump(payload);before=current.dump(payload)
        report={'fixture_bytes':len(serialized),'messages':len(payload['messages']),'tools':len(payload['tools']),'scope':'CPU request preparation and SQLite only, no GPU inference. Synthetic OpenCode-like history, not actual OpenCode.'}
        report['new_prepare']=timing(lambda:current.prepare(payload,'qwen4',16384),500)
        if a.baseline_zip:
            old=old_module(a.baseline_zip,root);report['old_prepare']=timing(lambda:old.prepare(payload,'qwen4',16384),500)
            report['prepare_speedup']=round(report['old_prepare']['median_ms']/report['new_prepare']['median_ms'],2)
            report['old_policy_chars']=len(old.POLICY);report['new_policy_chars']=len(current.POLICY)
        assert current.dump(payload)==before
        db=root/'kb.sqlite';f=root/'fixture.txt';f.write_text(('performance benchmark memory cache example\n'*28000),encoding='utf-8');kb.seed(db)
        report['import_fixture_bytes']=f.stat().st_size
        start=time.perf_counter_ns();r=kb.import_text(f,db);report['initial_import_ms']=round((time.perf_counter_ns()-start)/1e6,4);report['indexed_chunks']=r['chunks']
        report['unchanged_import']=timing(lambda:kb.import_text(f,db),20)
        report['search']=timing(lambda:kb.search_knowledge('performance benchmark memory',5,db),50)
        report['same_content_reused']=not kb.import_text(f,db)['changed']
    output=json.dumps(report,indent=2,ensure_ascii=False);print(output)
    if a.out:a.out.write_text(output+'\n',encoding='utf-8')
if __name__=='__main__':main()
