"""Byte/deadline-aware offline prefetch replay. No CUDA calls, no changes to Basalt.
Each layer replayed independently with a declared hypothetical idle-link window.
No cross-layer concurrency, CPU execution or actual PCIe stall times inferred.
"""
from __future__ import annotations
import argparse,itertools,json,math,random
from pathlib import Path
from dataclasses import dataclass
from html import escape
import prefetch_lab as pf
from cache_planner import QWEN,read_profile,read_trace,rank_layers,check_order,dump_json
from pack_layout import inspect_pack, MAX_BLOB

SCALE=65535
VERSION='byte-deadline-1'
@dataclass(frozen=True)
class Candidate:
    id:int
    probability:int
    size:int
    stage:int
    ns:int

@dataclass(frozen=True)
class Link:
    bytes_per_sec:int
    launch_ns:int
    idle_ns:int
    stage_bytes:int
    alignment:int=1
    def __post_init__(self):
        if not (1<=self.bytes_per_sec<=100_000_000_000 and 0<=self.launch_ns<=1_000_000_000 and 0<=self.idle_ns<=1_000_000_000 and 0<=self.stage_bytes<=512*1024**2 and 1<=self.alignment<=2*1024**2):raise ValueError('invalid link assumptions')
    def duration(self,b):return self.launch_ns+(b*1_000_000_000+self.bytes_per_sec-1)//self.bytes_per_sec
    def allocation(self,b):return ((b+self.alignment-1)//self.alignment)*self.alignment


def choose(candidates, credit, stage, idle, slots):
    """Exact subset over <=8 shortlisted candidates; max E[useful transfer ns].
    Return bitmask, no launch if all constraints cannot be guaranteed.
    """
    if not 0<=len(candidates)<=8 or not 0<=slots<=8 or min(credit,stage,idle)<0:raise ValueError('bad admission bounds')
    if len({c.id for c in candidates})!=len(candidates) or any(not 0<=c.id<512 or not 0<=c.probability<=SCALE or not 1<=c.size<=MAX_BLOB or not c.size<=c.stage<=128*1024**2 or not 1<=c.ns<=2_000_000_000 for c in candidates):raise ValueError('bad candidate')
    best=(0,0,0,0); mask=0
    for k in range(1,min(slots,len(candidates))+1):
        for ix in itertools.combinations(range(len(candidates)),k):
            selected=[candidates[i] for i in ix]; b=sum(c.size for c in selected); s=sum(c.stage for c in selected); t=sum(c.ns for c in selected)
            if b>credit or s>stage or t>idle:continue
            v=sum(c.probability*c.ns for c in selected);m=sum(1<<i for i in ix)
            key=(v,-b,-t,-m)
            if key>best:best=key;mask=m
    return mask


def evaluate(trace,models,resident,sizes,slots,link,policy,threshold,skip=0,mode='byte'):
    if mode not in ('byte','count','off') or not 1<=slots<=8:raise ValueError('invalid mode/slots')
    if len(sizes)!=trace.layers or any(len(x)!=trace.experts or any(type(b)!=int or not 1<=b<=MAX_BLOB for b in x) for x in sizes):raise ValueError('invalid size map')
    baseline=extra=useful=issued=base_ns=saved_ns=blocked=0; base_count=waste_count=use_count=0; peak_stage=0;per=[]
    for l in range(trace.layers):
        prev=None; B=W=U=I=BN=SN=BC=WC=UC=0; stage_peak=0; blocked_l=0
        for row in itertools.islice(trace.rows(l),skip,None):
            # Nothing from current row enters planning before admission.
            proposed=pf.predict(models[l],prev,resident[l],8,threshold,policy) if mode!='off' else ()
            ps=set(prev or ()); mod=models[l]
            def prob(e): return mod.marginal[e] if policy=='frequency' else (mod.present[e] if e in ps else mod.absent[e])
            cs=[Candidate(e,prob(e),sizes[l][e],link.allocation(sizes[l][e]),link.duration(sizes[l][e])) for e in proposed]
            # All predicted bytes can turn out to be wasted; reserve the worst case.
            if mode=='byte':
                credit=max(0,B//20-W);mask=choose(cs,credit,link.stage_bytes,link.idle_ns,slots)
            elif mode=='count':
                # 5.9 count guard, same hypothetical link/staging constraints. First fit.
                count_credit=max(0,BC//20-WC);mask=0;st=ns=0
                for i,c in enumerate(cs):
                    if mask.bit_count()>=min(slots,count_credit):break
                    if st+c.stage<=link.stage_bytes and ns+c.ns<=link.idle_ns:
                        mask|=1<<i;st+=c.stage;ns+=c.ns
            else:mask=0
            selected=[c for i,c in enumerate(cs) if mask>>i&1]
            blocked_l+=len(cs)-len(selected)
            stage_peak=max(stage_peak,sum(c.stage for c in selected))
            demand=set(row)-resident[l]; B+=sum(sizes[l][e] for e in demand);BC+=len(demand); BN+=sum(link.duration(sizes[l][e]) for e in demand)
            for c in selected:
                I+=c.size
                if c.id in demand:U+=c.size;UC+=1;SN+=c.ns
                else:W+=c.size;WC+=1
            if mode=='byte' and W>B//20:raise AssertionError('byte guard violated')
            prev=set(row)
        baseline+=B;extra+=W;useful+=U;issued+=I;base_ns+=BN;saved_ns+=SN;base_count+=BC;waste_count+=WC;use_count+=UC;peak_stage=max(peak_stage,stage_peak);blocked+=blocked_l
        per.append({'layer':l,'baseline_bytes':B,'extra_bytes':W,'useful_bytes':U,'stage_peak_bytes':stage_peak,'hypothetical_saved_ns':SN})
    return {'baseline_bytes':baseline,'extra_bytes':extra,'issued_bytes':issued,'useful_bytes':useful,'total_bytes':baseline+extra,
            'baseline_copies':base_count,'wasted_copies':waste_count,'useful_copies':use_count,'peak_stage_bytes_per_layer':peak_stage,
            'traffic_increase':extra/baseline if baseline else 0,'byte_precision':useful/issued if issued else None,
            'hypothetical_base_transfer_ns':base_ns,'hypothetical_saved_transfer_ns':saved_ns,
            'hypothetical_transfer_reduction':saved_ns/base_ns if base_ns else 0,'blocked_candidates':blocked,'layers':per}


def passes(r):return r['traffic_increase']<=.05 and r['hypothetical_transfer_reduction']>=.05 and (r['byte_precision'] or 0)>=.8


def analyze(train,holdouts,order,slots,sizes,link,staging_slots=2):
    L,E,K=train.layers,train.experts,train.topk;check_order(order,L,E)
    if not 0<=slots<L*E or not 1<=staging_slots<=min(8,K) or not 2<=len(holdouts)<=4:raise ValueError('invalid budgets/holdouts')
    alltr=[train,*holdouts]
    if any((t.layers,t.experts,t.topk)!=(L,E,K) for t in alltr) or len({t.routing_sha256 for t in alltr})!=len(alltr):raise ValueError('duplicate/incompatible traces')
    for t in alltr:
        counts=[len(x)//K for x in t.data]
        if len(counts)!=L or min(counts)<64 or len(set(counts))!=1 or any(len(x)%K for x in t.data):raise ValueError('incomplete trace coverage')
    resident=[set() for _ in range(L)]
    for l,e in order[:slots]:resident[l].add(e)
    cut=(len(train.data[0])//K)*3//4;models=pf.fit_trace(train,cut)
    trials=[]
    for policy in pf.POLICIES:
        for threshold in ([0] if policy=='off' else [int(SCALE*x) for x in (.5,.7,.85,.95)]):
            r=evaluate(train,models,resident,sizes,staging_slots,link,policy,threshold,cut)
            trials.append({'policy':policy,'threshold':threshold,**{k:v for k,v in r.items() if k!='layers'},'pass':passes(r)})
    feasible=[r for r in trials if r['pass']];chosen=max(feasible,key=lambda r:(r['hypothetical_saved_transfer_ns'],-r['extra_bytes'],r['threshold'])) if feasible else trials[0]
    results=[]
    for t in holdouts:
        args=(t,models,resident,sizes,staging_slots,link,chosen['policy'],chosen['threshold']); b=evaluate(*args);c=evaluate(*args,mode='count');b.update(pass_gate=passes(b),trace_sha256=t.sha256,count_guard={k:v for k,v in c.items() if k!='layers'});results.append(b)
    return {'protocol':VERSION,'geometry':[L,E,K],'resident_slots':slots,'staging_slots_per_layer':staging_slots,'link_assumptions':link.__dict__,
            'resident_payload_bytes':sum(sizes[l][e] for l,e in order[:slots]),'training_sha256':train.sha256,'selection':chosen,'validation':trials,'holdouts':results,
            'proxy_gate_pass':chosen['policy']!='off' and all(x['pass_gate'] for x in results),'hardware_validated':False,'engine_modified':False,
            'note':'Independent per-layer fixed-cache replay. Assumed one serial idle transfer lane and known payload sizes. Not a real-time scheduler, measured idle slack, DMA or GPU throughput. Staging allocation estimate not actual VRAM.'}


def demo():
    L,E,K=QWEN;order=list(itertools.product(range(L),range(E)));train=pf.synthetic(71,256,.96);_,base=rank_layers(pf.synthetic(70,128,.96),order)
    # Deliberately unequal synthetic sizes; 0.375–1.5 MiB. No claim about STQ pack distribution.
    rng=random.Random(600);sizes=[[rng.choice([393216,524288,786432,1048576,1572864]) for _ in range(E)] for _ in range(L)]
    cases={
      'persistent': [pf.synthetic(72,256,.96),pf.synthetic(73,256,.96)],
      'unpredictable': [pf.synthetic(74,256,0),pf.synthetic(75,256,0)],
      'domain_shift': [pf.synthetic(76,256,.96,100),pf.synthetic(77,256,.96,120)],
    }
    link=Link(10_000_000_000,3000,180_000,2*1024**2,256)
    return {'source':'SYNTHETIC — variable sizes and hypothetical idle link; no Qwen inference','cases':{k:analyze(train,v,base,400,sizes,link) for k,v in cases.items()}}


def render(report):
    panels=[]
    for title,c in report.get('cases',{'User traces':report}).items():
        rows=[]
        for i,r in enumerate(c['holdouts'],1):
            rows.append(f"<tr><td>#{i}</td><td>{r['baseline_bytes']/2**20:,.1f}</td><td>{100*r['hypothetical_transfer_reduction']:.2f}%</td><td>{100*r['traffic_increase']:.2f}%</td><td>{100*r['count_guard']['traffic_increase']:.2f}%</td><td>{r['peak_stage_bytes_per_layer']/2**20:.2f}</td><td>{'PASS' if r['pass_gate'] else 'REJECT'}</td></tr>")
        a=c['link_assumptions']; panels.append(f"<section><div class='head'><h2>{escape(title)}</h2><span class={'good' if c['proxy_gate_pass'] else 'bad'}>{'PROXY PASS' if c['proxy_gate_pass'] else 'REJECT'}</span></div><p>{escape(c['selection']['policy'])} · {a['bytes_per_sec']/1e9:g} GB/s · idle {a['idle_ns']/1000:g} μs · staging {a['stage_bytes']/2**20:g} MiB/layer · {c['resident_slots']} resident slots</p><div class='scroll'><table><thead><tr><th>Трасса</th><th>Базовый MiB</th><th>Модель экономии передачи</th><th>Лишние байты</th><th>Count guard</th><th>Пик MiB/слой</th><th>Gate</th></tr></thead><tbody>{''.join(rows)}</tbody></table></div></section>")
    return '''<!doctype html><html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>MAX 6.0 · Byte Deadline Lab</title><style>:root{color-scheme:dark;--bg:#10161d;--panel:#19232e;--line:#354351;--muted:#a9bacb;--text:#e9f1f8;--accent:#8bd5b5}*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--text);font:15px/1.6 system-ui,sans-serif}main{max-width:1180px;margin:auto;padding:30px 20px}small{color:var(--accent);letter-spacing:.13em}h1{font-size:clamp(24px,4vw,36px);line-height:1.15;margin:10px 0}h2{font-size:19px;margin:0}p{color:var(--muted)}section,aside{border:1px solid var(--line);border-radius:14px;padding:20px;margin-top:18px;background:var(--panel)}.head{display:flex;flex-wrap:wrap;justify-content:space-between;align-items:center;gap:12px}.good{color:#8bd5b5}.bad{color:#f2b29a}.scroll{overflow:auto}table{width:100%;border-collapse:collapse;min-width:780px}th,td{text-align:right;padding:12px 9px;border-bottom:1px solid var(--line);font-variant-numeric:tabular-nums}th{font-size:12px;color:var(--muted)}th:first-child,td:first-child{text-align:left}aside{color:#dfc5a5}footer{margin-top:24px;color:var(--muted);font-size:13px}@media(max-width:600px){main{padding:18px 12px}section,aside{padding:14px}}</style></head><body><main><small>QWEN MAX ULTRA / RESEARCH 6.0</small><h1>Byte &amp; Deadline Prefetch</h1><p>'''+escape(report['source'])+'''</p><aside>Модель независимых слоёв. Условное окно свободного канала не измерено; память staging — оценка одного слоя. Это не ускорение Qwen, не полный граф CUDA и не изменение Basalt.</aside>'''+''.join(panels)+'''<footer>Gate: ≥5% расчётной экономии времени передачи, ≤5% дополнительных байтов и ≥80% точности по байтам на каждой контрольной трассе. Автоматического применения нет.</footer></main></body></html>'''


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__);sub=p.add_subparsers(dest='action',required=True);d=sub.add_parser('demo');d.add_argument('--out',type=Path,required=True)
    a=sub.add_parser('analyze');a.add_argument('--pack',type=Path,required=True);a.add_argument('--baseline',type=Path,required=True);a.add_argument('--train',type=Path,required=True);a.add_argument('--holdout',type=Path,action='append',required=True);a.add_argument('--slots',type=int,required=True);a.add_argument('--staging-slots',type=int,default=2);a.add_argument('--link-gbps',type=float,required=True);a.add_argument('--launch-us',type=float,required=True);a.add_argument('--idle-us',type=float,required=True);a.add_argument('--stage-mib',type=float,required=True);a.add_argument('--alignment',type=int,default=256);a.add_argument('--out',type=Path,required=True)
    args=p.parse_args(argv)
    try:
        if args.action=='demo':r=demo()
        else:
            layout,meta=inspect_pack(args.pack);link=Link(int(args.link_gbps*1e9),int(args.launch_us*1000),int(args.idle_us*1000),int(args.stage_mib*2**20),args.alignment)
            r=analyze(read_trace(args.train),[read_trace(x) for x in args.holdout],read_profile(args.baseline,*QWEN[:2]),args.slots,layout.sizes,link,args.staging_slots);r.update(source='User routing dumps and SHA-256 checked layout; link/window estimates only',pack=meta)
        args.out.mkdir(parents=True,exist_ok=False);dump_json(args.out/'report.json',r);(args.out/'report.html').write_text(render(r),encoding='utf-8');print('Report:',args.out/'report.html');return 0
    except (OSError,ValueError,OverflowError,TypeError,KeyError) as e:print('REJECTED:',e);return 1
if __name__=='__main__':raise SystemExit(main())
