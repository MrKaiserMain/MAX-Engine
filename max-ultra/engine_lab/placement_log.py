"""Bounded read-only Basalt startup log analysis. Output numeric fields only.
Pinned Qwen4 log formats; no inference about WDDM root cause, no raw lines copied.
"""
import argparse,json,re,math
from pathlib import Path
N=r'(\d+(?:\.\d+)?)'
PATTERNS={
 'cache':re.compile(r'\bexpert cache (\d+) slots, '+N+r' GiB of VRAM\b'),
 'auto':re.compile(r'\bexpert cache auto: '+N+r' GiB free, (\d+) MiB reserved[^\r\n]*?-> (\d+) slots\b'),
 'sessions':re.compile(r'\bslots: (\d+) slot sessions on CUDA0 \('+N+r' GiB in all\); '+N+r' GiB free\b'),
 'tiers':re.compile(r'\bexperts live in VRAM '+N+r' GiB \(\d+%\), peer GPU '+N+r' GiB \(\d+%\), RAM '+N+r' GiB \(\d+%\), file \(SSD\) '+N+r' GiB \(\d+%\); '+N+r' GiB in all\b'),
 'placed':re.compile(r'\b(\d+) in the GPU cache\b'),
 'pinned':re.compile(r'page-locked complement bounded to '+N+r' GiB: at most (\d+)% of the '+N+r' GiB total RAM')}
KEYS={'cache':('allocated_slots','cache_gib'),'auto':('precache_free_gib','reserve_mib','planned_slots'),'sessions':('sessions','session_gib','precache_session_free_gib'),'tiers':('vram_gib','peer_gib','ram_gib','ssd_gib','total_gib'),'placed':('placed_slots',),'pinned':('pinned_cap_gib','pinned_percent','total_ram_gib')}
INT={'allocated_slots','reserve_mib','planned_slots','sessions','placed_slots','pinned_percent'}

def analyze(path):
    path=Path(path);d={'available':False,'ambiguous':False,'records':{},'shrink_warnings':0,'retry_warnings':0,'note':'Engine-reported rounded startup figures, not exact allocator bytes or physical WDDM usage. Use a single fresh-start log.'}
    if not path.is_file():return d
    if path.stat().st_size>32*1024**2:raise ValueError('Log exceeds 32 MiB; provide one fresh-start log')
    rows={k:set() for k in PATTERNS}
    with path.open('r',encoding='utf-8',errors='replace') as f:
        for line in f:
            # Accept engine log lines only for startup stats, plus old placement marker.
            if len(line)>65536:continue
            for k,pat in PATTERNS.items():
                for m in pat.finditer(line):
                    try:
                        values=tuple(int(v) if key in INT else float(v) for key,v in zip(KEYS[k],m.groups()))
                        if not all(math.isfinite(v) and 0<=v<=10**12 for v in values):raise ValueError('Out of bounds')
                    except (ValueError,OverflowError):
                        d['ambiguous']=True;continue
                    rows[k].add(values)
            d['shrink_warnings']+=int('shrinking the expert cache' in line)
            d['retry_warnings']+=int('trying a smaller expert cache' in line)
    for k,values in rows.items():
        if len(values)>1:d['ambiguous']=True
        if len(values)==1:d['records'].update(dict(zip(KEYS[k],next(iter(values)))))
    d['available']=bool(d['records'])
    return d

def compatible(rows,slots):
    """Strictly require observed slots and matching rounded allocation + tier sizes.
    Equality at printed precision is not byte identity; no automatic installation.
    """
    if not rows:return False
    values=[]
    for d in rows:
        if not isinstance(d,dict) or d.get('available') is not True or d.get('ambiguous') or d.get('shrink_warnings') or d.get('retry_warnings'):return False
        x=d.get('records',{});fields=('allocated_slots','cache_gib','vram_gib','peer_gib','ram_gib','ssd_gib','total_gib')
        if not isinstance(x,dict) or any(type(x.get(k)) not in (int,float) or not math.isfinite(x[k]) or x[k]<0 for k in fields) or type(x['allocated_slots']) is not int or type(x.get('placed_slots')) is not int or x['allocated_slots']!=slots or x.get('placed_slots')!=slots or x['peer_gib']!=0:return False
        if x['cache_gib']<=0 or x['vram_gib']<=0 or x['total_gib']<=0:return False
        values.append(tuple(x[k] for k in fields))
    return all(v==values[0] for v in values)

def compare(a,b):
    if not all(isinstance(x,dict) and x.get('available') is True and not x.get('ambiguous') for x in (a,b)):
        return {'comparable':False,'reason':'Missing or ambiguous startup figures'}
    ra,rb=a['records'],b['records']
    delta={k:round(rb[k]-ra[k],4) for k in ra.keys()&rb.keys() if k not in ('sessions','pinned_percent')}
    return {'comparable':bool(delta),'candidate_minus_baseline':delta,'note':'Differences in reported figures, not a causal diagnosis. Compare same pack/config and fresh starts; changing driver, context or app load can change these values.'}

def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('log',type=Path);p.add_argument('--compare',type=Path);a=p.parse_args(argv);r=analyze(a.log)
    if a.compare:
        b=analyze(a.compare);r={'baseline':r,'candidate':b,'comparison':compare(r,b)}
    print(json.dumps(r,indent=2));return 0
if __name__=='__main__':raise SystemExit(main())
