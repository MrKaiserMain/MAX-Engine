"""Compare completed ULTRA reports; only identical suite, cap, context and repeat settings."""
import argparse,json,statistics
from pathlib import Path

def rank(paths):
    groups={}
    for path in paths:
        d=json.loads(Path(path).read_text(encoding='utf-8'));k=tuple(d[x] for x in ('suite_sha256','repeat','context','max_tokens','temperature'))
        rows=groups.setdefault(k,[])
        for mode,s in d['summary'].items():
            rows.append({'report':str(path),'label':d['label'],'mode':mode,'pass_rate':s['passed']/s['total'] if s['total'] else 0,'passed':s['passed'],'total':s['total'],'errors':s['errors'],'wall_seconds':s['total_wall_seconds'],'median_correct_seconds':s['median_correct_seconds'],'peak_vram_mib_sampled':d.get('sampled_memory',{}).get('peak_vram_mib_sampled'),'min_available_ram_mib_sampled':d.get('sampled_memory',{}).get('min_available_ram_mib_sampled')})
    return [{'conditions':dict(zip(('suite_sha256','repeat','context','max_tokens','temperature'),k)),'ranked':sorted(v,key=lambda x:(-x['pass_rate'],x['errors'],x['wall_seconds']))} for k,v in groups.items()]
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('reports',nargs='+');a=p.parse_args();print(json.dumps({'groups':rank(a.reports),'note':'Rank quality first, then errors and total task time. Different checkpoints/tools are system comparisons, not kernel isolation. Memory is sampled. No automatic claims of broad superiority.'},ensure_ascii=False,indent=2))
