"""Multi-turn local coding-agent benchmark: fresh sessions vs reusable conversation prefixes.
Never executes model output; requires running MAX, measures actual API, not synthetic GPU speed.
"""
import argparse, csv, http.client, json, os, secrets, statistics, time
from pathlib import Path
from datetime import datetime
from compact_mcp import catalog
from ultra_tools import TOOLS
from stream_guard import events, strict_json
ROOT=Path(__file__).resolve().parent
from max_paths import REPORTS

def schema_report():
    full=[x[0] for x in TOOLS.values()]; small=catalog()
    size=lambda x:len(json.dumps(x,ensure_ascii=False,separators=(',',':')).encode('utf-8'))
    a,b=size(full),size(small)
    return {'full_tools':len(full),'compact_tools':len(small),'full_bytes':a,'compact_bytes':b,'reduction_percent':round(100*(a-b)/a,2),'note':'UTF-8 JSON schema bytes, not tokenizer-measured tokens; actual client rendering may differ.'}

def cases(nonce):
    # Distinct but equally shaped contexts; no repeated answer token sequence benchmark.
    rows=[f'component_{i:03d}: owner=team_{i%13:02d}; timeout={100+i*3}; retries={i%5}; status=ready' for i in range(84)]
    system='You are reading a fictional configuration inventory. Answer only the exact requested value without explanations. Session marker '+nonce+'\n'+'\n'.join(rows)
    return system,[('What is timeout for component_037? Return only the integer.','211'),('What is owner for component_071? Return only the exact team identifier.','team_06'),('What is retries for component_082? Return only the integer.','2'),('Return the exact session marker from the system message.',nonce)]

def request(port,model,messages,session,token='',timeout=180):
    conn=http.client.HTTPConnection('127.0.0.1',port,timeout=timeout); start=time.monotonic();first=None;visible=None;content=[];usage={};finish=None;done=False
    headers={'Content-Type':'application/json','x-session-id':session}
    if token:headers['Authorization']='Bearer '+token
    try:
        body={'model':model,'messages':messages,'stream':True,'temperature':0,'max_tokens':256,'reasoning_effort':'off','stream_options':{'include_usage':True}}
        conn.request('POST','/v1/chat/completions',json.dumps(body).encode(),headers);r=conn.getresponse()
        if r.status!=200:raise RuntimeError('HTTP '+str(r.status))
        if 'text/event-stream' not in r.getheader('Content-Type',''):raise RuntimeError('Backend did not provide SSE')
        for frame,v in events(r,total_limit=8*1024*1024,deadline=start+timeout):
            if v is None:continue
            if v==b'[DONE]':done=True;break
            if first is None:first=time.monotonic()-start
            d=strict_json(v)
            if d.get('error'):raise RuntimeError('Backend stream reported an error')
            if isinstance(d.get('usage'),dict):usage.update(d['usage'])
            for choice in d.get('choices',[]):
                delta=choice.get('delta') or {};c=delta.get('content')
                if isinstance(c,str) and c:
                    if visible is None:visible=time.monotonic()-start
                    content.append(c)
                if choice.get('finish_reason'):finish=choice['finish_reason']
        if not done or finish not in ('stop','length','tool_calls'):raise RuntimeError('Incomplete SSE stream')
        details=usage.get('prompt_tokens_details') or {}; cached=details.get('cached_tokens',usage.get('cached_tokens')) if isinstance(details,dict) else None
        return {'answer':''.join(content).strip(),'wall_s':round(time.monotonic()-start,4),'first_event_s':first,'first_visible_s':visible,'finish':finish,'prompt_tokens':usage.get('prompt_tokens'),'completion_tokens':usage.get('completion_tokens'),'cached_tokens':cached}
    finally:conn.close()

def run_session(port,model,mode,token,requester=request,nonce=None):
    nonce=nonce or secrets.token_hex(8)[:-1]+'f';system,qs=cases(nonce);messages=[{'role':'system','content':system}];rows=[];sid='maxbench-'+nonce
    for i,(prompt,expected) in enumerate(qs):
        # Cold-style mode forces new session and a distinct system prefix each turn,
        # but keeps the semantic conversation and its length. Engine-global caching may still apply.
        prefix=messages if mode=='reuse' else [{**messages[0],'content':messages[0]['content'].replace(nonce,nonce[:-1]+str(i),1)},*messages[1:]]
        query=[*prefix,{'role':'user','content':prompt}];target=expected if i!=3 or mode=='reuse' else nonce[:-1]+str(i)
        try:
            result=requester(port,model,query,sid if mode=='reuse' else sid+'-'+str(i),token)
            result['correct']=result['answer']==target and result['finish']=='stop';result['error']=None
        except (OSError,ValueError,RuntimeError,http.client.HTTPException) as e:result={'answer':'','correct':False,'error':str(e)[:300]}
        # Never persist raw prompts or answers; expected control values are not needed in report.
        rows.append({'mode':mode,'turn':i+1,**{k:v for k,v in result.items() if k!='answer'}})
        if result['error']:break
        messages.extend([{'role':'user','content':prompt},{'role':'assistant','content':result['answer']}])
    return rows

def summarize(rows):
    out={}
    for mode in ('fresh','reuse'):
        r=[x for x in rows if x['mode']==mode];later=[x for x in r if x['turn']>1 and x['correct']];good=[x for x in r if x['correct']]
        vals=[x['first_visible_s'] for x in later if x.get('first_visible_s') is not None]; walls=[x['wall_s'] for x in later if x.get('wall_s') is not None]
        out[mode]={'passed':len(good),'attempted':len(r),'median_followup_first_visible_s':statistics.median(vals) if vals else None,'median_followup_wall_s':statistics.median(walls) if walls else None}
    comparable=all(out[m]['passed']==out[m]['attempted']==8 for m in ('fresh','reuse'))
    a,b=out['fresh']['median_followup_wall_s'],out['reuse']['median_followup_wall_s']
    out['comparison']={'eligible':comparable,'wall_speedup':round(a/b,3) if comparable and a and b else None,'note':'No speedup reported unless every answer in both arms is correct.'}
    return out

def save_report(path,data):
    tmp=path.with_name(path.name+'.tmp');tmp.write_text(json.dumps(data,indent=2),encoding='utf-8');os.replace(tmp,path)

def main():
    p=argparse.ArgumentParser();p.add_argument('--port',type=int,default=8090);p.add_argument('--model',choices=['qwen-base','qwen-max','qwen-max-fast','qwen-max-deep'],default='qwen-base');p.add_argument('--schema-only',action='store_true');p.add_argument('--out');a=p.parse_args();print(json.dumps(schema_report(),indent=2))
    if a.schema_only:return
    rows=[];token=os.environ.get('QWENMAX_TOKEN','');out=Path(a.out) if a.out else REPORTS/('session-'+datetime.now().strftime('%Y%m%d-%H%M%S-%f')+'.json');out.parent.mkdir(parents=True,exist_ok=True)
    for mode in ('fresh','reuse','reuse','fresh'):
        print('Running',mode,flush=True);rows.extend(run_session(a.port,a.model,mode,token));save_report(out,{'model':a.model,'rows':rows,'summary':summarize(rows),'schema':schema_report(),'note':'ABBA workload. Fresh session is not a guaranteed cold cache. No GPU or backend cache-hit claim without upstream counters.'})
    print(json.dumps(summarize(rows),indent=2));print('Report:',out)
    if len(rows)!=16 or not all(r['correct'] for r in rows):raise SystemExit(1)
if __name__=='__main__':main()
