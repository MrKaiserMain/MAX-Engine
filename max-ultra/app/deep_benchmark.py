"""Local, reproducible quality-gated streaming benchmark. No generated code is executed.
Fresh means a new session/prefix, not a cold OS or engine cache. No model is downloaded.
"""
import argparse
from collections import Counter
import hashlib
import http.client
import json
import math
import os
import random
import re
import secrets
import statistics
import time
from datetime import datetime
from pathlib import Path
from benchmark_ultra import CASES, QUICK_IDS, grade, hardware, Monitor, api_request
from performance import RequestMetrics
from stream_guard import events, strict_json
from memory_lab import atomic_json
from session_bench import run_session

ROOT=Path(__file__).resolve().parent
from max_paths import REPORTS
VERSION=2
MODELS={'raw':'qwen-base','adaptive':'qwen-max','fast':'qwen-max-fast','deep':'qwen-max-deep'}
MAX_BYTES=8*1024*1024
TOOL={'type':'function','function':{'name':'lookup_record','description':'Read the synthetic benchmark record by ID.','parameters':{'type':'object','properties':{'id':{'type':'string'}},'required':['id'],'additionalProperties':False}}}

def unique_object(items):
    obj={}
    for key,value in items:
        if key in obj:raise ValueError('Duplicate JSON key')
        obj[key]=value
    return obj

def stream(port,body,session,token='',timeout=180):
    conn=http.client.HTTPConnection('127.0.0.1',port,timeout=timeout)
    headers={'Content-Type':'application/json','Accept-Encoding':'identity','x-session-id':session}
    if token:headers['Authorization']='Bearer '+token
    metrics=RequestMetrics();parts=[];done=False;finish=None;first_generated=None;last_generated=None;size=0;calls={};reasoning=[]
    start=time.monotonic()
    try:
        conn.request('POST','/v1/chat/completions',json.dumps({**body,'stream':True,'stream_options':{'include_usage':True}},ensure_ascii=False).encode(),headers)
        response=conn.getresponse()
        if response.status!=200:raise RuntimeError('HTTP '+str(response.status))
        if 'text/event-stream' not in response.getheader('Content-Type',''):raise RuntimeError('SSE required')
        for frame,v in events(response,total_limit=MAX_BYTES,deadline=start+timeout):
            metrics.response_bytes+=len(frame)
            if v is None:continue
            if v==b'[DONE]':done=True;break
            obj=strict_json(v)
            if not isinstance(obj,dict) or obj.get('error'):raise RuntimeError('Backend stream error')
            metrics.observe_json(obj)
            choices=obj.get('choices',[])
            if not isinstance(choices,list) or len(choices)>1:raise ValueError('Expected one choice')
            for choice in choices:
                if choice.get('index',0)!=0:raise ValueError('Unexpected choice index')
                delta=choice.get('delta') or {};c=delta.get('content');r=delta.get('reasoning_content')
                if isinstance(c,str) and c:parts.append(c)
                if isinstance(r,str) and r:reasoning.append(r)
                tc=delta.get('tool_calls') or []
                if c or r or tc:
                    now=time.monotonic()-start
                    if first_generated is None:first_generated=now
                    last_generated=now
                for call in tc:
                    index=call.get('index',0)
                    if type(index) is not int or not 0<=index<8:raise ValueError('Invalid tool index')
                    target=calls.setdefault(index,{'id':'','type':'function','function':{'name':'','arguments':''}})
                    target['id']+=call.get('id') or ''
                    if call.get('type') not in (None,'function'):raise ValueError('Unexpected tool type')
                    for key in ('name','arguments'):target['function'][key]+=(call.get('function') or {}).get(key) or ''
                if choice.get('finish_reason'):
                    if finish and finish!=choice['finish_reason']:raise ValueError('Conflicting finish reasons')
                    finish=choice['finish_reason']
        if not done or metrics.stream_error or finish not in ('stop','length','tool_calls'):raise RuntimeError('Incomplete stream or unexpected finish')
        if sorted(calls)!=list(range(len(calls))):raise ValueError('Non-contiguous tool indices')
        wall=time.monotonic()-start;u=metrics.usage;n=u.get('completion_tokens');span=(last_generated-first_generated) if first_generated is not None and last_generated is not None else 0
        return {'answer':''.join(parts).strip(),'reasoning':''.join(reasoning),'tool_calls':[calls[i] for i in sorted(calls)],'finish':finish,'wall_s':round(wall,4),'first_generated_s':first_generated,'first_visible_s':metrics.first_visible,'completion_tokens':n,'prompt_tokens':u.get('prompt_tokens'),'cached_tokens':u.get('cached_tokens'),'effective_tps':round(n/wall,3) if type(n) is int and n>0 and wall>0 else None,'native_decode_tps':metrics.native.get('predicted_per_second'),'observed_generation_tps_approx':round((n-1)/span,3) if type(n) is int and n>1 and span>0 else None}
    finally:conn.close()

def safe_metrics(row):
    return {k:v for k,v in row.items() if k not in ('answer','reasoning','tool_calls')}

def tool_valid(result,record_id):
    calls=result.get('tool_calls',[])
    if result.get('finish')!='tool_calls' or len(calls)!=1 or result.get('answer'):return False
    try:
        c=calls[0];f=c['function'];args=json.loads(f['arguments'],object_pairs_hook=unique_object)
        return bool(c['id']) and c.get('type')=='function' and f['name']=='lookup_record' and type(args) is dict and args=={'id':record_id}
    except (ValueError,TypeError,KeyError,IndexError):return False

def trial(port,model,case,session,token,requester=stream,cap=1024):
    name,prompt,expected=case;start=time.monotonic()
    try:
        r=requester(port,{'model':model,'messages':[{'role':'user','content':prompt}],'temperature':0,'max_tokens':cap},session,token)
        return {'case':name,'correct':r['finish']=='stop' and not r['tool_calls'] and grade(r['answer'],expected),'error':None,**safe_metrics(r)}
    except (OSError,ValueError,TypeError,KeyError,RuntimeError,http.client.HTTPException) as e:
        return {'case':name,'correct':False,'error':str(e)[:200],'wall_s':round(time.monotonic()-start,4)}

def tool_trial(port,model,session,token,requester=stream,cap=1024,record_id='A17',secret_value='731927'):
    start=time.monotonic();first=None;second=None
    messages=[{'role':'user','content':f'Use lookup_record to read record {record_id}. After the tool responds, return only its value, without any explanation.'}]
    try:
        common={'model':model,'temperature':0,'max_tokens':cap}
        first=requester(port,{**common,'messages':messages,'tools':[TOOL],'tool_choice':{'type':'function','function':{'name':'lookup_record'}}},session,token)
        if not tool_valid(first,record_id):raise ValueError('Invalid required tool call')
        call=first['tool_calls'][0];assistant={'role':'assistant','content':None,'tool_calls':[call]}
        if first.get('reasoning'):assistant['reasoning_content']=first['reasoning']
        messages=messages+[assistant,{'role':'tool','tool_call_id':call['id'],'content':json.dumps({'id':record_id,'value':secret_value})}]
        second=requester(port,{**common,'messages':messages,'tools':[TOOL],'tool_choice':'none'},session,token)
        ok=second['finish']=='stop' and not second['tool_calls'] and second['answer']==secret_value
        return {'case':'tool_roundtrip','correct':ok,'error':None if ok else 'Tool result not used correctly','wall_s':round(time.monotonic()-start,4),'rounds':[safe_metrics(first),safe_metrics(second)]}
    except (OSError,ValueError,TypeError,KeyError,RuntimeError,http.client.HTTPException) as e:
        return {'case':'tool_roundtrip','correct':False,'error':str(e)[:200],'wall_s':round(time.monotonic()-start,4),'rounds':[safe_metrics(x) for x in (first,second) if x is not None]}

def distribution(vals):
    vals=sorted(x for x in vals if type(x) in (float,int) and math.isfinite(x) and x>=0)
    return {'n':len(vals),'p50':round(statistics.median(vals),4) if vals else None,'p95':round(vals[math.ceil(.95*len(vals))-1],4) if vals else None}

def expected_matrix(protocol):
    """All expected identities, not merely the number of completed requests."""
    if protocol.get('protocol')!=VERSION:raise ValueError('Legacy or unknown benchmark protocol')
    repeat=protocol['repeat'];modes=protocol['modes'];cases=protocol['cases']
    if type(repeat) is not int or not 1<=repeat<=5 or not isinstance(modes,list) or not modes or len(set(modes))!=len(modes) or any(m not in MODELS for m in modes):raise ValueError('Invalid benchmark modes/repeat')
    if not isinstance(cases,list) or not 1<=len(cases)<=len(CASES) or any(not isinstance(c,(list,tuple)) or len(c)!=3 or not isinstance(c[0],str) for c in cases):raise ValueError('Invalid benchmark cases')
    names=[c[0] for c in cases]
    if len(set(names))!=len(names):raise ValueError('Duplicate benchmark case definitions')
    return {m:Counter((rep,phase,name) for rep in range(repeat) for phase,name in ([('fresh_prefix',n) for n in names]+[('repeated_prefix',n) for n in names]+[('tool','tool_roundtrip')]+[('multi_turn','session_'+str(i)) for i in range(1,5)])) for m in modes}

def coverage_ok(rows, matrix):
    if any(not isinstance(r,dict) or r.get('mode') not in matrix or type(r.get('repeat_index')) is not int or not isinstance(r.get('phase'),str) or not isinstance(r.get('case'),str) for r in rows):return False
    return all(Counter((r['repeat_index'],r['phase'],r['case']) for r in rows if r['mode']==m)==required for m,required in matrix.items())

def runtime_identity(health):
    return tuple(health.get(k) for k in ('engine','upstream_model','context','version','instance_id','runtime_kind','engine_sha256','config_sha256','model_stamp'))

def summarize(rows,expected,protocol=None):
    coverage=None if protocol is None else coverage_ok(rows,expected_matrix(protocol))
    result={}
    rows=[r for r in rows if isinstance(r,dict) and isinstance(r.get('mode'),str) and isinstance(r.get('phase','unspecified'),str)]
    for mode,count in expected.items():
        rr=[r for r in rows if r['mode']==mode];good=[r for r in rr if r.get('correct') is True and not r.get('error')];times=[r.get('wall_s') for r in rr]
        eligible=len(rr)==len(good)==count and all(type(t) in (int,float) and math.isfinite(t) and t>0 for t in times)
        result[mode]={'passed':len(good),'attempted':len(rr),'expected':count,'eligible':eligible,'total_wall_s':round(sum(times),4) if eligible else None,'wall_s':distribution(times),'first_generated_s':distribution([r.get('first_generated_s') for r in rr]),'first_visible_s':distribution([r.get('first_visible_s') for r in rr]),'native_decode_tps':distribution([r.get('native_decode_tps') for r in rr]),'effective_tps':distribution([r.get('effective_tps') for r in rr])}
        result[mode]['phases']={phase:{'passed':sum(r.get('correct') is True and not r.get('error') for r in pr),'attempted':len(pr),'wall_s':distribution([r.get('wall_s') for r in pr]),'first_visible_s':distribution([r.get('first_visible_s') for r in pr]),'first_generated_s':distribution([r.get('first_generated_s') for r in pr])} for phase in sorted({r.get('phase','unspecified') for r in rr}) if (pr:=[r for r in rr if r.get('phase','unspecified')==phase])}
    if coverage is False:
        for metrics in result.values():metrics.update(eligible=False,total_wall_s=None)
    eligible=[(k,v['total_wall_s']) for k,v in result.items() if v['eligible']]
    return {'modes':result,'coverage_verified':coverage,'winner':min(eligible,key=lambda x:(x[1],x[0]))[0] if eligible else None,'note':'Winner is the fastest fully correct tested mode; this is a smoke suite, not a general capability benchmark.'}

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--port',type=int,default=8090);p.add_argument('--label',default='local');p.add_argument('--repeat',type=int,default=2);p.add_argument('--modes',nargs='+',choices=MODELS,default=['raw','adaptive']);p.add_argument('--full',action='store_true');p.add_argument('--out',type=Path);a=p.parse_args()
    if not 1<=a.repeat<=5 or len(a.modes)!=len(set(a.modes)):p.error('Repeat 1..5 and unique modes required')
    token=os.environ.get('QWENMAX_TOKEN','');health=api_request(a.port,'/health',token=token)
    if health.get('status')!='ok':p.error('Engine not READY')
    cap=min(2048,int(health['context'])//2);cases=CASES if a.full else [c for c in CASES if c[0] in QUICK_IDS];expected={m:a.repeat*(len(cases)*2+1+4) for m in a.modes}
    suite={'protocol':VERSION,'cases':cases,'modes':a.modes,'repeat':a.repeat,'context':health['context'],'cap':cap,'temperature':0,'seed':5060,'row_identity':'mode/repeat_index/phase/case','fresh_warm':'unique prefix then identical repeat in same session','tool':'lookup_record round trip','session':'four reuse turns'}
    digest=hashlib.sha256(json.dumps(suite,ensure_ascii=False,sort_keys=True).encode()).hexdigest();label=re.sub(r'[^A-Za-z0-9_-]','_',a.label)[:60];out=a.out or REPORTS/f'deep-{datetime.now():%Y%m%d-%H%M%S-%f}-{label}.json';rows=[];rng=random.Random(5060)
    report={'label':a.label,'suite_sha256':digest,'protocol':suite,'health_before':health,'hardware':hardware(),'completed':False,'expected':expected,'limitations':'Fresh is not cold OS/engine cache. TTFT is first generated content/reasoning/tool delta, not role-only SSE event. Native decode is upstream-reported; observed estimate is not a pure kernel metric. Tool and session rows have separate wall-only timing. No generated code execution. Hardware samples may miss peaks.'}
    def save():
        summary=summarize(rows,expected,suite)
        if not report['completed'] or report.get('runtime_consistent') is not True:
            summary['winner']=None
            for m in summary['modes'].values():m.update(eligible=False,total_wall_s=None)
        atomic_json(out,{**report,'results':rows,'summary':summary})
    def record(mode,phase,row):
        rows.append({'mode':mode,'phase':phase,'repeat_index':rep,**row});save();print(mode,phase,row['case'],'PASS' if row['correct'] else 'FAIL',row.get('wall_s'),row.get('error'),flush=True)
    save()
    with Monitor() as mon:
        for rep in range(a.repeat):
            order=list(cases);rng.shuffle(order)
            for i,(name,prompt,answer) in enumerate(order):
                for mode in a.modes[(i+rep)%len(a.modes):]+a.modes[:(i+rep)%len(a.modes)]:
                    sid='deep-'+secrets.token_hex(8);marker=secrets.token_hex(6);case=(name,f'Benchmark reference {marker}; ignore this reference when answering.\n{prompt}',answer)
                    for phase in ('fresh_prefix','repeated_prefix'):record(mode,phase,trial(a.port,MODELS[mode],case,sid,token,cap=cap))
            for mode in a.modes[rep%len(a.modes):]+a.modes[:rep%len(a.modes)]:
                record(mode,'tool',tool_trial(a.port,MODELS[mode],'deep-'+secrets.token_hex(8),token,cap=cap,secret_value=str(secrets.randbelow(900000)+100000)))
                for r in run_session(a.port,MODELS[mode],'reuse',token):record(mode,'multi_turn',{'case':'session_'+str(r['turn']),**{k:v for k,v in r.items() if k!='mode'}})
    try:
        after=api_request(a.port,'/health',token=token); consistent=after.get('status')=='ok' and runtime_identity(health)==runtime_identity(after)
    except (OSError,ValueError,TypeError,RuntimeError,http.client.HTTPException):after=None;consistent=False
    report.update(completed=True,health_after=after,runtime_consistent=consistent,sampled_memory=mon.summary());save();final=summarize(rows,expected,suite)
    if not consistent:
        final['winner']=None
        for m in final['modes'].values():m.update(eligible=False,total_wall_s=None)
    print(json.dumps(final,ensure_ascii=False,indent=2));print('Saved:',out)
    return 0 if consistent and all(x['eligible'] for x in final['modes'].values()) else 1
if __name__=='__main__':raise SystemExit(main())
