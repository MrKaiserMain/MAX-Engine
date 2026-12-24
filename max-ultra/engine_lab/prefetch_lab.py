"""Causal temporal expert prefetch experiment. No engine modification or GPU benchmark.
One record ahead within a layer; fixed resident set, separate transient staging.
"""
from __future__ import annotations
import argparse
from array import array
from collections import Counter
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import random
import time
from cache_planner import QWEN, Trace, read_trace, read_profile, check_order, rank_layers, dump_json

SCALE=65535
VERSION='temporal-prefetch-1'
POLICIES=('off','frequency','previous','conditional')

@dataclass(frozen=True)
class LayerModel:
    marginal: tuple[int,...]
    present: tuple[int,...]
    absent: tuple[int,...]
    order: tuple[int,...]

def qprob(n,d):
    # Laplace smoothing, deterministic integer arithmetic.
    return ((n+1)*SCALE)//(d+2)

def fit(rows, experts):
    counts=[0]*experts; prev_counts=[0]*experts; both=[0]*experts; next_counts=[0]*experts
    prev=None; n=0; transitions=0
    for row in rows:
        row=set(row); n+=1
        for e in row:counts[e]+=1
        if prev is not None:
            transitions+=1
            for e in prev:prev_counts[e]+=1
            for e in row:next_counts[e]+=1
            for e in prev&row:both[e]+=1
        prev=row
    if n<2:raise ValueError('training requires at least two rows per layer')
    marginal=tuple(qprob(c,n) for c in counts)
    present=tuple(qprob(both[e],prev_counts[e]) if prev_counts[e]>=4 else marginal[e] for e in range(experts))
    absent=tuple(qprob(next_counts[e]-both[e],transitions-prev_counts[e]) if transitions-prev_counts[e]>=4 else marginal[e] for e in range(experts))
    order=tuple(sorted(range(experts),key=lambda e:(-absent[e],e)))
    return LayerModel(marginal,present,absent,order)

def fit_trace(trace, stop=None):
    from itertools import islice
    return [fit(islice(trace.rows(l),stop),trace.experts) for l in range(trace.layers)]

def predict(model,previous,resident,budget,threshold,policy):
    if budget==0 or policy=='off' or previous is None:return ()
    prev=set(previous)
    if policy=='conditional':
        # Merge a small previous-route list with the pre-ranked absent list.
        a=sorted((e for e in prev if e not in resident and model.present[e]>=threshold),key=lambda e:(-model.present[e],e))
        b=(e for e in model.order if e not in prev and e not in resident and model.absent[e]>=threshold)
        import heapq
        from itertools import islice
        return tuple(e for _,e in islice(heapq.merge(((-model.present[e],e) for e in a),((-model.absent[e],e) for e in b)),budget))
    if policy not in ('previous','frequency'):raise ValueError('unknown policy')
    candidates=prev if policy=='previous' else range(len(model.marginal))
    scores=model.present if policy=='previous' else model.marginal
    return tuple(sorted((e for e in candidates if e not in resident and scores[e]>=threshold),key=lambda e:(-scores[e],e))[:budget])

def evaluate(trace,models,resident,policy,budget,threshold,expert_bytes,skip=0,guard=True):
    """All rows chronological within each layer only. No timing is inferred.
    No speculative load on first evaluated row; staging discarded after demand.
    """
    from itertools import islice
    if not (0<=budget<=trace.topk and 0<=threshold<=SCALE and expert_bytes>0):raise ValueError('invalid staging assumptions')
    if len(models)!=trace.layers or len(resident)!=trace.layers:raise ValueError('layer mismatch')
    rows=misses=issued=useful=wasted=suppressed=0; per=[]
    for l in range(trace.layers):
        prev=None; m=i=u=nr=blocked=0
        for raw in islice(trace.rows(l),skip,None):
            proposed=predict(models[l],prev,resident[l],budget,threshold,policy)
            # Charge every predicted copy as a possible miss before issuance.
            # Actual misses become known only after the current routing record.
            credit=max(0,m//20-(i-u)) if guard else budget
            pre=set(proposed[:credit]);blocked+=len(proposed)-len(pre);current=set(raw)
            demand=current-resident[l];m+=len(demand);i+=len(pre);u+=len(pre&demand);nr+=1;prev=current
        rows+=nr;misses+=m;issued+=i;useful+=u;wasted+=i-u;suppressed+=blocked
        per.append({'layer':l,'rows':nr,'baseline_cold':m,'issued':i,'useful':u,'wasted':i-u,'suppressed':blocked})
    if rows==0:raise ValueError('no evaluated rows')
    return {'rows':rows,'guard_enabled':guard,'suppressed':suppressed,'baseline_cold':misses,'issued':issued,'useful':useful,'wasted':wasted,'remaining_demand':misses-useful,
            'precision':useful/issued if issued else None,'demand_reduction':useful/misses if misses else 0,
            'traffic_increase':wasted/misses if misses else 0,'baseline_bytes':misses*expert_bytes,
            'total_bytes':(misses+wasted)*expert_bytes,'staged_bytes':issued*expert_bytes,'extra_bytes':wasted*expert_bytes,
            'max_staging_bytes':budget*expert_bytes,'layers':per}

def passes(r):
    return r['demand_reduction']>=.05 and r['traffic_increase']<=.05 and (r['precision'] or 0)>=.8

def analyze(train,holdouts,baseline,slots,budget=2,expert_bytes=800000):
    L,E,K=train.layers,train.experts,train.topk
    if not 0<=slots<L*E or not 1<=budget<=K or not 1<=expert_bytes<=64*1024**2:raise ValueError('invalid slots/budget/expert bytes')
    check_order(baseline,L,E)
    if not 2<=len(holdouts)<=4:raise ValueError('provide two to four independent holdouts')
    traces=[train,*holdouts]
    if any((t.layers,t.experts,t.topk)!=(L,E,K) for t in traces) or len({t.routing_sha256 for t in traces})!=len(traces):raise ValueError('duplicate/incompatible traces')
    counts=[len(x)//K for x in train.data]
    if min(counts)<64 or len(set(counts))!=1:raise ValueError('need 64+ records per layer, equal coverage')
    resident=[set() for _ in range(L)]
    for l,e in baseline[:slots]:resident[l].add(e)
    cut=counts[0]*3//4;models=fit_trace(train,cut); candidates=[]
    # All choices made on a training-only suffix. Holdouts are never used to reselect.
    for policy in POLICIES:
        for thresh in ([0] if policy=='off' else [int(SCALE*x) for x in (.5,.7,.85,.95)]):
            r=evaluate(train,models,resident,policy,budget,thresh,expert_bytes,cut)
            candidates.append({'policy':policy,'threshold_q16':thresh,**{k:v for k,v in r.items() if k!='layers'},'pass':passes(r)})
    feasible=[r for r in candidates if r['pass']]
    chosen=max(feasible,key=lambda r:(r['demand_reduction'],-r['traffic_increase'],r['threshold_q16'])) if feasible else candidates[0]
    # Freeze fitted probabilities and threshold; keep validation split meaningful.
    out=[]
    for trace in holdouts:
        r=evaluate(trace,models,resident,chosen['policy'],budget,chosen['threshold_q16'],expert_bytes)
        # Unconditional prediction baseline at identical threshold, for context only.
        freq=evaluate(trace,models,resident,'frequency',budget,chosen['threshold_q16'],expert_bytes)
        unguarded=evaluate(trace,models,resident,chosen['policy'],budget,chosen['threshold_q16'],expert_bytes,guard=False)
        r.update(pass_gate=passes(r),trace_sha256=trace.sha256,frequency_useful=freq['useful'],frequency_wasted=freq['wasted'],unguarded={k:unguarded[k] for k in ('issued','useful','wasted','traffic_increase','demand_reduction')});out.append(r)
    gate=chosen['policy']!='off' and all(r['pass_gate'] for r in out)
    return {'protocol':VERSION,'geometry':[L,E,K],'slots':slots,'budget':budget,'assumed_equal_expert_bytes':expert_bytes,
            'train_sha256':train.sha256,'training_prefix_rows':cut,'validation_rows_per_layer':counts[0]-cut,'selection':chosen,
            'validation_candidates':candidates,'holdouts':out,'proxy_gate_pass':gate,'hardware_validated':False,'engine_modified':False,
            'note':'Offline causal same-layer replay. No CUDA scheduling, DMA overlap, actual byte sizes or speed measured. Separate staging assumed; guard caps extra copies at 5% of observed baseline misses per layer; no automatic activation.'}

def synthetic(seed,n=512,sticky=.96,shift=0,geometry=QWEN):
    L,E,K=geometry;r=random.Random(seed);data=[]
    for l in range(L):
        order=list(range(E));random.Random(1300+l).shuffle(order);order=order[shift%E:]+order[:shift%E]
        # A fixed local pool; routes persist across successive records.
        width=min(E,max(K*3,K));pool=order[:width];prev=r.sample(pool,K);a=array('H')
        for t in range(n):
            if t and r.random()>=sticky:
                fresh=[e for e in pool if e not in prev];prev=r.sample(pool,K) if len(fresh)<K else r.sample(fresh,K)
            a.extend(prev)
        data.append(a)
    h=hashlib.sha256();[h.update(a.tobytes()) for a in data]
    return Trace(L,E,K,data,h.hexdigest())

def demo():
    L,E,K=QWEN;order=[(l,e) for l in range(L) for e in range(E)];train=synthetic(31,512,.96)
    # Fixed resident ranking learned separately; use a small illustrative cold tier.
    _,base=rank_layers(synthetic(30,256,.96),order)
    cases={
      'persistent': [synthetic(32,512,.96),synthetic(33,512,.96)],
      'unpredictable': [synthetic(34,512,0),synthetic(35,512,0)],
      'domain_shift': [synthetic(36,512,.96,100),synthetic(37,512,.96,120)],
    }
    return {'protocol':VERSION,'source':'SYNTHETIC — not Qwen routing','cases':{name:analyze(train,h,base,400,2) for name,h in cases.items()}}

def main(argv=None):
    ap=argparse.ArgumentParser(description=__doc__);sub=ap.add_subparsers(dest='action',required=True)
    d=sub.add_parser('demo');d.add_argument('--out',type=Path,required=True)
    p=sub.add_parser('analyze');p.add_argument('--train',type=Path,required=True);p.add_argument('--holdout',type=Path,action='append',required=True);p.add_argument('--baseline',type=Path,required=True);p.add_argument('--slots',type=int,required=True);p.add_argument('--budget',type=int,default=2);p.add_argument('--expert-bytes',type=int,default=800000);p.add_argument('--out',type=Path,required=True)
    a=ap.parse_args(argv)
    try:
        if a.action=='demo':r=demo()
        else:
            if not 2<=len(a.holdout)<=4:raise ValueError('two to four independent holdouts required')
            r=analyze(read_trace(a.train),[read_trace(x) for x in a.holdout],read_profile(a.baseline,*QWEN[:2]),a.slots,a.budget,a.expert_bytes);r['source']='USER-SUPPLIED Basalt dumps; chronology within layers assumed, decode/prefill not distinguished'
        a.out.mkdir(parents=True,exist_ok=False);dump_json(a.out/'report.json',r)
        from prefetch_report import render
        (a.out/'report.html').write_text(render(r),encoding='utf-8');print('Report:',a.out/'report.html');return 0
    except (OSError,ValueError,TypeError,KeyError) as e:print('REJECTED:',e);return 1
if __name__=='__main__':raise SystemExit(main())
