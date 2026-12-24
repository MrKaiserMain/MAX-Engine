"""Compare complete deep_benchmark reports only within the same suite and hardware group."""
import argparse,hashlib,json
from pathlib import Path
from deep_benchmark import summarize, expected_matrix, runtime_identity
from stream_guard import strict_json

def compare(paths):
    groups={};excluded=[]
    for path in paths:
        try:
            path=Path(path)
            if path.stat().st_size>64*1024*1024:raise ValueError('Report too large')
            d=strict_json(path.read_bytes());protocol=d['protocol'];digest=hashlib.sha256(json.dumps(protocol,ensure_ascii=False,sort_keys=True).encode()).hexdigest()
            if not d.get('completed') or digest!=d.get('suite_sha256'):raise ValueError('Incomplete report or inconsistent protocol digest')
            matrix=expected_matrix(protocol)
            expected={m:sum(c.values()) for m,c in matrix.items()}
            if d.get('runtime_consistent') is not True or d.get('health_after',{}).get('status')!='ok' or runtime_identity(d['health_before'])!=runtime_identity(d['health_after']):raise ValueError('Backend changed or runtime identity not checked')
            if not isinstance(d['health_before'],dict) or not isinstance(d['health_after'],dict) or not all(isinstance(d['health_before'].get(k),str) and d['health_before'][k] for k in ('engine','version','upstream_model')) or not isinstance(d['health_before'].get('context'),int):raise ValueError('Missing runtime identity')
            if not isinstance(d['results'],list):raise ValueError('Invalid result list')
            summary=summarize(d['results'],expected,protocol)
            if not summary['coverage_verified']:raise ValueError('Incomplete, duplicate or unexpected benchmark cases')
        except (OSError,ValueError,TypeError,KeyError,AttributeError,RecursionError) as e:
            excluded.append({'file':str(path),'reason':str(e)[:200]});continue
        hardware=d.get('hardware',{});signature=tuple(hardware.get(k) for k in ('gpu','driver','ram_total_mib','vram_total_mib')) if isinstance(hardware,dict) else ()
        if len(signature)!=4 or not all(isinstance(x,str) and x for x in signature[:2]) or not all(type(x) in (int,float) and 0<x<10**9 for x in signature[2:]):
            excluded.append({'file':str(path),'reason':'Incomplete hardware identity; inspect separately'});continue
        group=groups.setdefault((digest,signature),[])
        for mode,metrics in summary['modes'].items():
            group.append({'file':str(path),'label':d.get('label'),'engine':d.get('health_before',{}).get('engine'),'mode':mode,**metrics})
    return {'groups':[{'suite_sha256':k[0],'hardware':dict(zip(('gpu','driver','ram_total_mib','vram_total_mib'),k[1])),'eligible_ranked':sorted([r for r in rows if r['eligible']],key=lambda r:r['total_wall_s']),'ineligible':[r for r in rows if not r['eligible']]} for k,rows in groups.items()],'excluded':excluded,'note':'No comparison across different suite/hardware groups. Same hardware name is not proof of identical system state. Label is user-supplied, not proof of loaded weights. Protocol 2 only; older reports are retained as historical but not ranked. Fully correct smoke tasks only.'}
if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('reports',nargs='+');a=p.parse_args();print(json.dumps(compare(a.reports),ensure_ascii=False,indent=2))
