"""MAX Expert Cache Lab: offline trace replay and Basalt v1 profile generation.
No network, no GPU use, no runtime/selection changes. Equal-slot proxy, not t/s.
Reference: Basalt v0.11.0 src/core/expert_cache.cpp and qwen4exp/options.hpp.
"""
from __future__ import annotations
import argparse
from array import array
from collections import Counter
from dataclasses import dataclass
import hashlib
import json
import math
from pathlib import Path
import random
import struct
import time

MAX_TRACE = 64 * 1024**2
QWEN = (40, 256, 8)
VERSION = 'cache-lab-1'

@dataclass
class Trace:
    layers: int
    experts: int
    topk: int
    data: list[array]
    sha256: str = ''
    @property
    def routing_sha256(self):
        h=hashlib.sha256()
        for a in self.data:h.update(struct.pack('<I',len(a)));h.update(a.tobytes())
        return h.hexdigest()
    @property
    def records(self): return sum(len(x)//self.topk for x in self.data)
    def rows(self, l):
        a=self.data[l]; k=self.topk
        for i in range(0,len(a),k): yield a[i:i+k]

def sha(raw): return hashlib.sha256(raw).hexdigest()

def read_trace(path, geometry=QWEN, minimum=64):
    """Strict little-endian native records. Fail closed on unknown geometry or partial records."""
    L,E,K=geometry
    if not (1<=L<=64 and 1<=K<=min(E,32) and 1<=E<=512): raise ValueError('unsupported geometry')
    path=Path(path); width=8+8*K
    size=path.stat().st_size
    if not 0<size<=MAX_TRACE or size%width: raise ValueError('empty, oversized or truncated routing dump')
    fmt=struct.Struct('<'+'i'*(2+K)+'f'*K); layers=[array('H') for _ in range(L)]; h=hashlib.sha256(); consumed=0
    with path.open('rb') as f:
        while raw:=f.read(width*4096):
            consumed+=len(raw)
            if consumed>size or len(raw)%width:raise ValueError('routing dump changed or truncated')
            h.update(raw)
            for row in fmt.iter_unpack(raw):
                l,k,*tail=row; ids=tail[:K]; weights=tail[K:]
                if not 0<=l<L or k!=K or len(set(ids))!=K or not all(0<=i<E for i in ids) or not all(math.isfinite(w) for w in weights):
                    raise ValueError('invalid native routing record')
                layers[l].extend(ids)
    if consumed!=size or any(len(x)<minimum*K for x in layers):raise ValueError('incomplete routing coverage (each layer needs enough records)')
    if len({len(x) for x in layers})!=1: raise ValueError('unequal layer coverage; use complete one-shot dumps, not mixed traces')
    return Trace(L,E,K,layers,h.hexdigest())

def read_profile(path,L,E):
    p=Path(path); N=L*E
    if p.stat().st_size not in (20+4*N,20+8*N):raise ValueError('expected full Basalt v1 ranking, optional int32 table')
    raw=p.read_bytes(); v,l,e,w,n=struct.unpack_from('<5I',raw)
    if (v,l,e,w,n)!=(1,L,E,N,N):raise ValueError('profile version/geometry/coverage mismatch')
    pairs=list(struct.iter_unpack('<HH',raw[20:20+4*N]))
    check_order(pairs,L,E)
    return pairs

def check_order(order,L,E):
    if len(order)!=L*E or len(set(order))!=L*E or any(not 0<=l<L or not 0<=e<E for l,e in order):raise ValueError('not a complete expert permutation')

def profile_bytes(order,L,E):
    check_order(order,L,E); N=L*E; table=[0]*N
    for i,(l,e) in enumerate(order):table[l*E+e]=i
    return struct.pack('<5I',1,L,E,N,N)+b''.join(struct.pack('<HH',l,e) for l,e in order)+struct.pack('<'+'i'*N,*table)

def rank_layers(train,baseline):
    L,E=train.layers,train.experts
    check_order(baseline,L,E); tie={x:i for i,x in enumerate(baseline)}
    counts=[Counter(x) for x in train.data]
    ranks=[sorted(range(E),key=lambda e:(-counts[l][e],tie[l,e])) for l in range(L)]
    freq=sorted(baseline,key=lambda p:(-counts[p[0]][p[1]],tie[p]))
    return ranks,freq

def prefix_curves(train,ranks,overlap=2,weights=None,miss_weight=0,stall_weight=1):
    """For a layer, cost=sum(weight*max(0,misses-overlap)). Integer proxy units.
    Count one marginal gain for each of the top (k-overlap) hits in a row.
    O(records * topk log topk), not O(records * experts).
    """
    L,E,K=train.layers,train.experts,train.topk
    if type(overlap)!=int or not 0<=overlap<K:raise ValueError('invalid overlap')
    weights=[1]*L if weights is None else weights
    if len(weights)!=L or any(type(w)!=int or not 1<=w<=1000 for w in weights):raise ValueError('layer weights must be integers 1..1000')
    if type(miss_weight)!=int or not 0<=miss_weight<=16 or type(stall_weight)!=int or not 1<=stall_weight<=16:raise ValueError("invalid objective weights")
    curves=[]
    for l in range(L):
        rank={e:i+1 for i,e in enumerate(ranks[l])}; delta=[0]*(E+1)
        for row in train.rows(l):
            positions=sorted(rank[e] for e in row)
            for p in positions[:K-overlap]:delta[p]+=stall_weight*weights[l]
            if miss_weight:
                for p in positions:delta[p]+=miss_weight
        loss=(len(train.data[l])//K)*((K-overlap)*stall_weight*weights[l]+K*miss_weight); curve=[loss]
        for p in range(1,E+1):loss-=delta[p];curve.append(loss)
        curves.append(curve)
    return curves

def allocate(curves,slots):
    """Exact multiple-choice knapsack over per-layer ranked prefixes, equal slots.
    Not optimal over all possible within-layer subsets, nor a physical byte allocator.
    """
    L=len(curves); E=len(curves[0])-1
    if type(slots)!=int or not 0<=slots<=L*E or any(len(c)!=E+1 for c in curves):raise ValueError('invalid slot count/curves')
    # maximize saved penalty; DP visits only states reachable by remaining layers.
    # Array of choices is bounded to L*(slots+1)*2 bytes, values are Python ints.
    prev={0:0}; choices=[]
    for i,c in enumerate(curves):
        lo=max(0,slots-(L-i-1)*E); hi=min(slots,(i+1)*E)
        gain=[c[0]-v for v in c]; nxt={}; take=array('H',[0])*(slots+1)
        prevlo=min(prev);prevhi=max(prev)
        for s in range(lo,hi+1):
            first=max(0,s-prevhi);last=min(E,s-prevlo); best=-1; chosen=0
            for k in range(first,last+1):
                val=prev[s-k]+gain[k]
                if val>best:best=val;chosen=k
            nxt[s]=best;take[s]=chosen
        prev=nxt;choices.append(take)
    counts=[]; s=slots
    for take in reversed(choices):k=take[s];counts.append(k);s-=k
    return counts[::-1]

def reorder(ranks,counts,baseline):
    L=len(ranks);E=len(ranks[0]); hot={(l,e) for l in range(L) for e in ranks[l][:counts[l]]}
    # Preserve within selected/unselected tiers baseline ordering, avoiding unnecessary changes.
    order=[p for p in baseline if p in hot]+[p for p in baseline if p not in hot]
    check_order(order,L,E);return order

def replay(trace,order,slots,overlap=2,weights=None):
    L,E,K=trace.layers,trace.experts,trace.topk;check_order(order,L,E)
    if type(slots)!=int or not 0<=slots<=L*E:raise ValueError('invalid slots')
    weights=[1]*L if weights is None else weights
    hot=[set() for _ in range(L)]
    for l,e in order[:slots]:hot[l].add(e)
    misses=loss=0; per=[]
    for l in range(L):
        m=st=0; resident=hot[l]
        for row in trace.rows(l):
            n=K-sum(e in resident for e in row);m+=n;st+=max(0,n-overlap)*weights[l]
        misses+=m;loss+=st;per.append({'layer':l,'slots':len(resident),'misses':m,'stall_proxy':st})
    total=trace.records*K
    return {'records':trace.records,'expert_accesses':total,'misses':misses,'hit_rate':(total-misses)/total,'stall_proxy':loss,'layers':per}

def improve(a,b):return (a-b)/a if a>0 else 0.0

def plan(train,holdouts,baseline,slots,overlap=2,weights=None):
    """Selection on training only. All independent heldouts must pass a proxy gate.
    This NEVER certifies a GPU speedup. More raw misses can negate stall benefit.
    """
    if not holdouts:raise ValueError('at least one held-out dump required')
    geometry=(train.layers,train.experts,train.topk)
    if any((t.layers,t.experts,t.topk)!=geometry for t in holdouts):raise ValueError('trace geometry mismatch')
    if not train.sha256 or any(not t.sha256 for t in holdouts) or len({t.sha256 for t in [train,*holdouts]})!=len(holdouts)+1 or len({t.routing_sha256 for t in [train,*holdouts]})!=len(holdouts)+1:raise ValueError('training and held-out traces must be distinct')
    L,E,K=geometry
    if type(slots)!=int or not 0<slots<L*E:raise ValueError('use a measured partial expert-cache slot count')
    started=time.perf_counter();ranks,freq=rank_layers(train,baseline);curves=prefix_curves(train,ranks,overlap,weights)
    counts=allocate(curves,slots); critical=reorder(ranks,counts,baseline)
    balanced=reorder(ranks,allocate(prefix_curves(train,ranks,overlap,weights,miss_weight=1,stall_weight=2),slots),baseline)
    orders={'baseline':baseline,'frequency':freq,'critical':critical,'balanced':balanced}
    training={name:replay(train,p,slots,overlap,weights) for name,p in orders.items()}
    # Enforce the miss constraint before selecting on training. Holdouts are never used to reselect.
    # The frequency-only policy is the training miss optimum, a useful stronger guard.
    max_misses=min(training['baseline']['misses'],training['frequency']['misses']*1.05)
    feasible=[n for n in orders if n=='baseline' or training[n]['misses']<=max_misses]
    selected=min(feasible,key=lambda n:(training[n]['stall_proxy'],training[n]['misses'],list(orders).index(n)))
    held=[]
    for t in holdouts:
        result={n:replay(t,p,slots,overlap,weights) for n,p in orders.items()}; base=result['baseline'];chosen=result[selected]
        gain=improve(base['stall_proxy'],chosen['stall_proxy']);miss_gain=improve(base['misses'],chosen['misses'])
        # Compare frequency on the heldout too, but do not use holdout to select another candidate.
        freq_gain=improve(result['frequency']['stall_proxy'],chosen['stall_proxy'])
        held.append({'trace_sha256':t.sha256,'policies':result,'proxy_reduction':gain,'miss_reduction':miss_gain,'vs_frequency_proxy_reduction':freq_gain,'pass':gain>=.02 and miss_gain>=-.05 and chosen['misses']<=result['frequency']['misses']*1.05 and freq_gain>=-.02})
    admitted=selected!='baseline' and all(h['pass'] for h in held)
    report={'protocol':VERSION,'geometry':list(geometry),'slots':slots,'overlap_assumed':overlap,'layer_weights':weights or [1]*L,'training_trace_sha256':train.sha256,'training':training,'selected_from_training':selected,'holdouts':held,'proxy_gate_pass':admitted,'elapsed_seconds':round(time.perf_counter()-started,4),'hardware_validated':False,'note':'Static equal-slot replay, no timing model calibration; NOT GPU speed or quality. No automatic application. Actual occupied bytes/slot count and model quality must be checked in A/B.'}
    return report,orders[selected]

def write_trace(path, trace):
    with Path(path).open('xb') as f:
        for l in range(trace.layers):
            for row in trace.rows(l):f.write(struct.pack('<ii'+'i'*trace.topk+'f'*trace.topk,l,trace.topk,*row,*([1/trace.topk]*trace.topk)))

def synthetic(seed,n=512,shift=0,geometry=QWEN):
    """Explicit artificial stress case: some diffuse layers, other narrow layers."""
    L,E,K=geometry; rng=random.Random(seed); a=[array('H') for _ in range(L)]
    for l in range(L):
        # Stable hot sets by layer; independent draws with optional domain shift.
        hot=list(range(E)); random.Random(800+l).shuffle(hot)
        width=E if l%5==0 else max(K,min(E,20+l%13))
        if shift and l%3==0:hot=hot[shift:]+hot[:shift]
        for _ in range(n):
            pool=hot[:width] if rng.random()<.94 else hot
            a[l].extend(rng.sample(pool,K))
    h=hashlib.sha256();
    for x in a:h.update(x.tobytes())
    return Trace(L,E,K,a,h.hexdigest())

def demo(slots=2048):
    L,E,K=QWEN;train=synthetic(11,512);reference=synthetic(3,256,2);_,base=rank_layers(reference,[(l,e) for l in range(L) for e in range(E)])
    report,_=plan(train,[synthetic(12,512),synthetic(13,512,1)],base,slots,2)
    report['source']='SYNTHETIC (artificial, not Qwen routing)';report['candidate_exported']=False
    # Stress out-of-domain distribution without contaminating training/selection.
    stress,_=plan(train,[synthetic(14,512,64)],base,slots,2);report['domain_shift_stress']={'proxy_gate_pass':stress['proxy_gate_pass'],'holdout':stress['holdouts'][0]}
    # Predefined stale-prior scenario, reported separately, never exported as a profile.
    _,stale=rank_layers(synthetic(3,256,8),[(l,e) for l in range(L) for e in range(E)])
    stale_report,_=plan(train,[synthetic(12,512),synthetic(13,512,1)],stale,slots,2)
    report['stale_prior_stress']={'selected':stale_report['selected_from_training'],'proxy_gate_pass':stale_report['proxy_gate_pass'],'holdouts':stale_report['holdouts']}
    return report

def dump_json(p,obj):
    with Path(p).open('x',encoding='utf-8',newline='\n') as f:json.dump(obj,f,ensure_ascii=False,indent=2,allow_nan=False);f.write('\n')

def main(argv=None):
    ap=argparse.ArgumentParser(description=__doc__);sub=ap.add_subparsers(dest='action',required=True)
    d=sub.add_parser('demo');d.add_argument('--slots',type=int,default=2048);d.add_argument('--out',type=Path,required=True)
    p=sub.add_parser('plan');p.add_argument('--train',type=Path,required=True);p.add_argument('--holdout',type=Path,action='append',required=True);p.add_argument('--baseline',type=Path,required=True);p.add_argument('--slots',type=int,required=True);p.add_argument('--overlap',type=int,default=2);p.add_argument('--weights',type=Path,help='optional JSON list of 40 integer relative penalty weights');p.add_argument('--out',type=Path,required=True)
    a=ap.parse_args(argv)
    try:
        a.out.mkdir(parents=True,exist_ok=False)
        if a.action=='demo': report=demo(a.slots)
        else:
            if len(a.holdout)>4:raise ValueError('at most four held-out dumps')
            train=read_trace(a.train);test=[read_trace(x) for x in a.holdout];base=read_profile(a.baseline,*QWEN[:2]);weights=json.loads(a.weights.read_text()) if a.weights and a.weights.stat().st_size<=4096 else None
            if a.weights and weights is None:raise ValueError('invalid or oversized layer weights')
            report,order=plan(train,test,base,a.slots,a.overlap,weights);report['source']='USER-SUPPLIED Basalt dumps (model identity not encoded in trace)';
            capture_meta=[]
            for path,t in zip([a.train,*a.holdout],[train,*test]):
                meta=path.parent/'capture.json'
                if meta.is_file():
                    if meta.stat().st_size>65536:raise ValueError('oversized capture metadata')
                    c=json.loads(meta.read_text(encoding='utf-8'))
                    if c.get('complete') is not True or c.get('trace_sha256')!=t.sha256 or c.get('slots')!=a.slots or c.get('baseline_sha256')!=sha(a.baseline.read_bytes()):raise ValueError('capture provenance mismatch')
                    capture_meta.append(c['identity'])
            if capture_meta:
                if len(capture_meta)!=1+len(test) or any(c!=capture_meta[0] for c in capture_meta):raise ValueError('mixed capture identities')
                report['capture_identity']=capture_meta[0]
            raw=profile_bytes(base,*QWEN[:2]);report['baseline_original_sha256']=sha(a.baseline.read_bytes());report['baseline_profile_sha256']=sha(raw)
            report['candidate_exported']=False
            if report['proxy_gate_pass']:
                with (a.out/'baseline.prof').open('xb') as f:f.write(raw)
                candidate=profile_bytes(order,*QWEN[:2]);(a.out/'candidate.prof').write_bytes(candidate);report['candidate_profile_sha256']=sha(candidate);report['candidate_exported']=True
        dump_json(a.out/'report.json',report)
        from cache_report import render
        (a.out/'report.html').write_text(render(report),encoding='utf-8')
        print('Report:',a.out/'report.html'); print('Proxy gate:',report['proxy_gate_pass'],'| GPU validated: False')
        return 0
    except (OSError,ValueError,TypeError,KeyError) as e:print('REJECTED:',e);return 1
if __name__=='__main__':raise SystemExit(main())
