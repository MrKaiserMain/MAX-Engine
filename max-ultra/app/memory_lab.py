"""MAX Memory Lab: measure, don't infer GPU performance from RAM budgets.
Only local API calls; launches the explicitly installed Basalt pack one at a time.
"""
import argparse, copy, csv, ctypes, http.client, json, math, os, secrets, hashlib, shutil, socket, statistics, subprocess, sys, threading, time
from pathlib import Path
from datetime import datetime
from ultra_engine import profile, PACKS, RELEASE, hash_file
from benchmark_ultra import hardware, grade
from stream_guard import events, strict_json
ROOT=Path(__file__).resolve().parent
from max_paths import CONFIG, REPORTS, PROFILES, BASALT
# Ordered screening candidates. Most differ from anchor by one factor; mapped differs from auto.
VARIANTS={
 'anchor':{'resident-budget-gib':6},
 'ram4':{'resident-budget-gib':4},
 'ram8':{'resident-budget-gib':8},
 'auto':{},
 'mapped':{'mmap-experts':True},
 'spec0':{'resident-budget-gib':6,'spec':0},
 'spec8':{'resident-budget-gib':6,'spec':8},
 'spec16':{'resident-budget-gib':6,'spec':16},
 'workers4':{'resident-budget-gib':6,'pool-workers':4},
 'workers6':{'resident-budget-gib':6,'pool-workers':6},
 'kv4':{'resident-budget-gib':6,'kv':'nvfp4'},
 'dflash':{'resident-budget-gib':6,'drafter':'dflash2'},
 'dmtp':{'resident-budget-gib':6,'drafter':'dmtp'},
 'dmtp8':{'resident-budget-gib':6,'drafter':'dmtp','spec':8},
 'cpu0':{'resident-budget-gib':6,'prefill-cpu-share':0.0},
 'cpu03':{'resident-budget-gib':6,'prefill-cpu-share':0.3},
 'cpu06':{'resident-budget-gib':6,'prefill-cpu-share':0.6},
 'ctx16':{'resident-budget-gib':6,'max-context':16384},
 'spec32':{'resident-budget-gib':6,'spec':32},
 'cacheoff':{'resident-budget-gib':6,'prompt-cache':0},
 'cache4':{'resident-budget-gib':6,'prompt-cache':4,'checkpoint-pool-mib':768},
}
QUICK=('ram4','anchor','mapped','auto','ram8')
# Lossy cache is intentionally excluded. Cache-count profiles require the agent workload.
LOSSY={'kv4'}
SESSION_ONLY={'cacheoff','cache4'}
CHECKS=[('math','Вычисли 137*29-48. Верни только целое число.',3925),('logic','Все A являются B. Некоторые B являются C. Обязательно ли некоторые A являются C? Только ДА или НЕТ.','НЕТ'),('code','Что напечатает Python: print(sum(x*x for x in range(5)))? Только число.',30),('json','Верни строго JSON {"ok":true,"n":3}.',{'ok':True,'n':3})]
# Exact-answer work prevents a shorter but wrong response from winning on speed.
WORKLOAD=[
 ('ru','Верни строго JSON-массив всех целых чисел от 1 до 160, которые делятся на 3 или 5, по возрастанию без повторов.',[x for x in range(1,161) if x%3==0 or x%5==0]),
 ('code','Что вернёт Python: [((i*7)%23) for i in range(100)] ? Выведи только JSON-массив.',[(i*7)%23 for i in range(100)]),
 ('prefill','Контекст: '+('Запись о состоянии системы: измерение завершено, температура штатная.\n'*180)+'\nКонтрольный код: MAX-8-ALPHA. Верни только контрольный код.','MAX-8-ALPHA')
]

def configuration(pack,variant,port=8080,learn=None):
    p=profile(pack,'safe',port); m=p['models'][0];m.update(VARIANTS[variant]);m['expert-cache']='auto';m['ple-io']='direct';m['ram-reserve-mib']=3072
    if learn is not None:
        f=Path(learn).resolve();m['expert-profile-save']=str(f);m['expert-profile-save-every']=10
        if f.is_file():m['expert-profile']=str(f)
    return p

def atomic_json(path,data):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True);tmp=path.with_suffix('.tmp');tmp.write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n',encoding='utf-8');os.replace(tmp,path)

def snapshot():
    d=hardware()
    if os.name=='nt':
        class Perf(ctypes.Structure):
            _fields_=[('cb',ctypes.c_ulong)]+[(k,ctypes.c_size_t) for k in ('CommitTotal','CommitLimit','CommitPeak','PhysicalTotal','PhysicalAvailable','SystemCache','KernelTotal','KernelPaged','KernelNonpaged','PageSize')]+[(k,ctypes.c_ulong) for k in ('HandleCount','ProcessCount','ThreadCount')]
        p=Perf();p.cb=ctypes.sizeof(p)
        if ctypes.windll.psapi.GetPerformanceInfo(ctypes.byref(p),p.cb):
            for k,n in [('commit_used_mib','CommitTotal'),('commit_limit_mib','CommitLimit'),('system_cache_mib','SystemCache')]:d[k]=getattr(p,n)*p.PageSize//1048576
    try:
        d['disk_free_gib']=round(shutil.disk_usage(ROOT).free/2**30,2)
    except OSError:pass
    return d

def pressure(d):
    return d.get('ram_available_mib',999999)<1280 or (d.get('commit_limit_mib',999999)-d.get('commit_used_mib',0)<1024)

def preflight(d):
    issues=[]
    if not d.get('gpu'):issues.append('NVIDIA GPU not detected by nvidia-smi.')
    if d.get('vram_total_mib',0)<7500:issues.append('At least 8 GB class VRAM required for these profiles.')
    if d.get('vram_total_mib',0)-d.get('vram_used_mib',0)<6500:issues.append('Close GPU-heavy applications: less than 6500 MiB dedicated VRAM free.')
    if d.get('ram_available_mib',0)<7000:issues.append('Close memory-heavy applications: less than 7000 MiB RAM available.')
    if d.get('commit_limit_mib',999999)-d.get('commit_used_mib',0)<8192:issues.append('Windows commit headroom below 8 GiB; keep system-managed pagefile enabled.')
    return issues

def busy(port):
    with socket.socket() as s:s.settimeout(.3);return s.connect_ex(('127.0.0.1',port))==0

def api(port,path,body=None,timeout=10):
    c=http.client.HTTPConnection('127.0.0.1',port,timeout=timeout)
    try:
        c.request('GET' if body is None else 'POST',path,None if body is None else json.dumps(body,ensure_ascii=False).encode(),{'Content-Type':'application/json','Accept-Encoding':'identity'});r=c.getresponse();raw=r.read(8*1024*1024+1)
        if r.status!=200 or len(raw)>8*1024*1024:raise RuntimeError('HTTP '+str(r.status)+': '+raw[:200].decode(errors='replace'))
        return json.loads(raw)
    finally:c.close()

def ask(port,prompt,cap=384):
    c=http.client.HTTPConnection('127.0.0.1',port,timeout=180);start=time.monotonic();first=None;last=None;parts=[];usage={};finish=None;done=False
    try:
        payload={'model':'qwen4','messages':[{'role':'user','content':prompt}],'max_tokens':cap,'temperature':0,'reasoning_effort':'off','stream':True,'stream_options':{'include_usage':True}}
        c.request('POST','/v1/chat/completions',json.dumps(payload,ensure_ascii=False).encode(),{'Content-Type':'application/json','Accept-Encoding':'identity'});r=c.getresponse()
        if r.status!=200:raise RuntimeError('HTTP '+str(r.status)+': '+r.read(512).decode(errors='replace'))
        if 'text/event-stream' not in r.getheader('Content-Type',''):raise RuntimeError('Backend did not provide SSE')
        for frame,v in events(r,total_limit=8*1024*1024,deadline=start+300):
            if v is None:continue
            if v==b'[DONE]':done=True;break
            j=strict_json(v)
            if j.get('error'):raise RuntimeError(str(j['error'])[:200])
            if isinstance(j.get('usage'),dict):usage=j['usage']
            for ch in j.get('choices',[]):
                delta=ch.get('delta',{});text=delta.get('content') or '';reason=delta.get('reasoning_content') or ''
                if text or reason:
                    last=time.monotonic()
                    if first is None:first=last
                if text:parts.append(text)
                if ch.get('finish_reason'):finish=ch['finish_reason']
        if not done or finish not in ('stop','length') or not parts:raise RuntimeError('Incomplete or empty SSE response')
        elapsed=time.monotonic()-start;n=usage.get('completion_tokens');return {'seconds':round(elapsed,3),'ttft_seconds':round(first-start,3) if first else None,'completion_tokens':n,'effective_tps':round(n/elapsed,3) if isinstance(n,int) and n>0 and elapsed>0 else None,'finish':finish,'answer':''.join(parts)[:20000]}
    finally:c.close()

def tool_probe(port):
    body={'model':'qwen4','messages':[{'role':'user','content':'Call the tool echo_number with integer n=314159. Do not output text.'}],'tools':[{'type':'function','function':{'name':'echo_number','description':'Echo a test integer; no side effects.','parameters':{'type':'object','properties':{'n':{'type':'integer'}},'required':['n'],'additionalProperties':False}}}],'tool_choice':{'type':'function','function':{'name':'echo_number'}},'temperature':0,'reasoning_effort':'off','max_tokens':256,'stream':False}
    try:
        d=api(port,'/v1/chat/completions',body,timeout=180);c=d['choices'][0];calls=c['message'].get('tool_calls') or []
        if len(calls)!=1 or c.get('finish_reason')!='tool_calls':return False
        f=calls[0]['function'];args=strict_json(f['arguments']);return f['name']=='echo_number' and type(args)==dict and set(args)=={'n'} and type(args['n'])==int and args['n']==314159
    except (OSError,ValueError,TypeError,KeyError,IndexError,RuntimeError,http.client.HTTPException):return False

def capture_metrics(port,dest):
    # Optional upstream metrics: preserve raw values and HELP lines, do not invent SSD counters.
    c=http.client.HTTPConnection('127.0.0.1',port,timeout=5)
    try:
        c.request('GET','/metrics');r=c.getresponse();data=r.read(1024*1024+1)
        if r.status==200 and len(data)<=1024*1024:Path(dest).write_bytes(data)
    except (OSError,http.client.HTTPException):pass
    finally:c.close()

class Watch:
    def __init__(self,proc,extended=False):self.proc=proc;self.samples=[];self.stop=threading.Event();self.trip=False;self.start=time.monotonic();self.extended=extended
    def __enter__(self):
        def run():
            streak=0;previous=None
            while not self.stop.is_set():
                try:
                    d=snapshot();d['elapsed_seconds']=round(time.monotonic()-self.start,3)
                    if self.extended:
                        from hybrid_telemetry import cpu_ticks,cpu_percent,process_read_bytes
                        current=cpu_ticks();pct=cpu_percent(previous,current);previous=current
                        if pct is not None:d['system_cpu_busy_pct']=pct
                        count=process_read_bytes(self.proc.pid)
                        if count is not None:d['root_process_logical_read_bytes']=count
                    self.samples.append(d);streak=streak+1 if pressure(d) or 'ram_available_mib' not in d else 0
                except Exception:streak+=1
                if streak>=2:
                    self.trip=True
                    try:stop_process(self.proc)
                    except (OSError,subprocess.SubprocessError):pass
                    return
                self.stop.wait(2)
        self.thread=threading.Thread(target=run,daemon=True);self.thread.start();return self
    def __exit__(self,*args):self.stop.set();self.thread.join(6)
    def summary(self):
        def stat(k,f):
            a=[x[k] for x in self.samples if k in x];return f(a) if a else None
        return {'samples':len(self.samples),'min_available_ram_mib':stat('ram_available_mib',min),'peak_vram_mib':stat('vram_used_mib',max),'peak_commit_mib':stat('commit_used_mib',max),'peak_system_cache_mib':stat('system_cache_mib',max),'pressure_abort':self.trip}

# Serializes the watchdog and finally-block cleanup. Never touches unrelated processes.
_CLEANUP_LOCK=threading.Lock()
def stop_process(p):
    with _CLEANUP_LOCK:
        if p.poll() is not None:return
        if os.name=='nt':
            try:subprocess.run(['taskkill','/PID',str(p.pid),'/T','/F'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=10,check=False)
            except (OSError,subprocess.SubprocessError):pass
        if p.poll() is None:p.terminate()
        try:p.wait(10)
        except subprocess.TimeoutExpired:p.kill();p.wait(5)


def positive_finite(x):return type(x) in (int,float) and math.isfinite(x) and x>0

def eligible(row):
    m=row.get('memory') or {}
    return (row.get('variant') in VARIANTS and row.get('variant') not in LOSSY and (row.get('variant') not in SESSION_ONLY or row.get('agent') is True) and (not row.get('agent') or (row.get('session_passed')==4 and positive_finite(row.get('session_seconds')))) and not row.get('error') and row.get('passed')==len(CHECKS) and row.get('tool_call_passed') is True and row.get('workloads_completed')==len(WORKLOAD) and row.get('workloads_passed')==len(WORKLOAD) and not m.get('pressure_abort') and (m.get('min_available_ram_mib') or 0)>=2048 and positive_finite(row.get('workload_seconds')))

def rankings(rows,min_runs=1):
    groups={}
    for r in rows:groups.setdefault(r.get('variant'),[]).append(r)
    scored=[]
    modes={bool(r.get('agent')) for r in rows}
    if len(modes)>1:return [] # never rank mixed workload protocols
    for variant,rr in groups.items():
        if len(rr)>=min_runs and all(eligible(r) for r in rr):
            scored.append((variant,statistics.median(r['workload_seconds']+(r['session_seconds'] if r.get('agent') else 0) for r in rr)))
    return sorted(scored,key=lambda x:(x[1],x[0]))

def pick(rows,min_runs=1):
    ranked=rankings(rows,min_runs);return ranked[0][0] if ranked else None

def run_candidate(exe,pack,variant,port,out,agent=False,config_override=None,extra_workloads=(),after_workload=None,launch_env=None,fixture_nonce=None):
    if fixture_nonce is not None and (not isinstance(fixture_nonce,str) or len(fixture_nonce)!=16 or any(c not in '0123456789abcdef' for c in fixture_nonce)):
        raise ValueError('Invalid shared fixture nonce')
    cfg=out/(variant+'.json');atomic_json(cfg,configuration(pack,variant,port) if config_override is None else config_override);row={'variant':variant,'error':None,'passed':0,'workloads_completed':0,'workloads_passed':0,'tool_call_passed':False,'checks':[],'workloads':[],'before':snapshot()};proc=None;watch=None
    if agent:row['agent']=True;row['session_passed']=0
    try:
        if busy(port) or busy(8090):raise RuntimeError('Close existing local engines and MAX before calibration.')
        with (out/(variant+'.log')).open('wb') as log:
            env_kw={} if launch_env is None else {'env':launch_env}
            validation=subprocess.run([str(exe),'config','check',str(cfg)],cwd=exe.parent.parent,stdout=log,stderr=subprocess.STDOUT,timeout=60,check=False,**env_kw)
            if validation.returncode:raise RuntimeError('Basalt config check failed; see log')
            proc=subprocess.Popen([str(exe),'serve','--config',str(cfg)],cwd=exe.parent.parent,stdout=log,stderr=subprocess.STDOUT,**env_kw)
            with Watch(proc,extended=bool(extra_workloads)) as watch:
                start=time.monotonic()
                while time.monotonic()-start<300:
                    if proc.poll() is not None:raise RuntimeError('Basalt exited during loading; see log')
                    try:
                        if api(port,'/health',timeout=2).get('loaded') is True:break
                    except (OSError,ValueError,RuntimeError,http.client.HTTPException):pass
                    time.sleep(2)
                else:raise TimeoutError('Basalt did not report loaded within 300 s')
                row['load_seconds']=round(time.monotonic()-start,3);ask(port,'Ответь только: OK.',64) # unscored warm-up
                capture_metrics(port,out/(variant+'-metrics-before.txt'))
                for name,prompt,expected in CHECKS:
                    r=ask(port,prompt,256);r['case']=name;r['correct']=r['finish']=='stop' and grade(r['answer'],expected);row['checks'].append(r);row['passed']+=int(r['correct'])
                row['tool_call_passed']=tool_probe(port)
                for name,prompt,expected in WORKLOAD:
                    r=ask(port,prompt,768);r['case']=name;r['correct']=r['finish']=='stop' and grade(r['answer'],expected);row['workloads'].append(r);row['workloads_completed']+=1;row['workloads_passed']+=int(r['correct'])
                if agent:
                    from session_bench import run_session
                    session=run_session(port,'qwen4','reuse','',**({'nonce':fixture_nonce} if fixture_nonce is not None else {}))
                    row['session']=session;row['session_passed']=sum(r['correct'] for r in session);row['session_seconds']=round(sum(r.get('wall_s') or 0 for r in session),3)
                if extra_workloads:
                    from deep_benchmark import tool_trial,stream
                    def request_without_thinking(port,body,session,token):
                        return stream(port,{**body,'reasoning_effort':'off'},session,token)
                    import secrets
                    nonce=fixture_nonce[:8] if fixture_nonce is not None else secrets.token_hex(4)
                    row['hybrid_tool']=tool_trial(port,'qwen4','hybrid-tool-'+nonce,'',requester=request_without_thinking,cap=512,record_id='A'+nonce,secret_value=str(int(nonce,16)))
                    row['hybrid_extra']=[]
                    for name,prompt,expected in extra_workloads:
                        r=ask(port,prompt,256);r['case']=name;r['correct']=r['finish']=='stop' and grade(r['answer'],expected);row['hybrid_extra'].append(r)
                capture_metrics(port,out/(variant+'-metrics.txt'))
                if after_workload is not None:row['diagnostics']=after_workload(port,out)
                row['workload_seconds']=round(sum(r['seconds'] for r in row['workloads']),3)
                speeds=[r['effective_tps'] for r in row['workloads'] if r['effective_tps'] is not None];row['median_effective_tps']=statistics.median(speeds) if speeds else None
    except Exception as e:row['error']=str(e)[:400]
    finally:
        if proc is not None:
            try:stop_process(proc)
            except (OSError,subprocess.SubprocessError) as e:row['error']='Process cleanup failed: '+str(e)[:200]
        if watch:
            row['memory']=watch.summary();atomic_json(out/(variant+'-samples.json'),watch.samples)
            if watch.samples:
                keys=sorted({k for x in watch.samples for k in x})
                with (out/(variant+'-samples.csv')).open('w',encoding='utf-8-sig',newline='') as f:w=csv.DictWriter(f,fieldnames=keys);w.writeheader();w.writerows(watch.samples)
        else:row['memory']={}
        if proc is not None and busy(port):row['error']='Backend port still busy after cleanup; close its console before another run.'
        atomic_json(out/(variant+'-result.json'),row)
    return row

def memory_identity(pack,exe,hardware):
    p=Path(pack).resolve();st=p.stat()
    return {'pack':str(p),'pack_size':st.st_size,'pack_mtime_ns':st.st_mtime_ns,
            'exe_sha256':hash_file(exe),'hardware':{k:hardware.get(k) for k in ('gpu','driver','vram_total_mib','ram_total_mib')}}

def validate_winner(report,pack,exe=None,hardware=None):
    if report.get('release')!=RELEASE or report.get('pack')!=str(Path(pack).resolve()) or report.get('pack_size')!=Path(pack).stat().st_size or report.get('pack_mtime_ns')!=Path(pack).stat().st_mtime_ns:raise ValueError('Tuning report belongs to a different engine or pack.')
    if 'runtime_identity' in report and (exe is None or hardware is None or report['runtime_identity']!=memory_identity(pack,exe,hardware)):
        raise ValueError('Memory report belongs to a different engine or hardware.')
    winner=report.get('winner');rows=report.get('results',[])
    if report.get('sweep_completed') is not True or report.get('selection_min_runs')!=2 or winner not in VARIANTS or winner!=pick(rows,2):raise ValueError('No valid calibrated winner.')
    return winner

def publish_winner(path,report,pack,exe=None,hardware=None):
    """Only a complete confirmed winner may replace last known selection."""
    try:validate_winner(report,pack,exe,hardware)
    except (ValueError,OSError,TypeError,KeyError,AttributeError):return False
    atomic_json(path,report);return True

def main():
    ap=argparse.ArgumentParser();ap.add_argument('action',choices=['doctor','tune','config']);ap.add_argument('--pack');ap.add_argument('--exe',default=str(BASALT/'bin'/'basalt.exe'));ap.add_argument('--port',type=int,default=8080);ap.add_argument('--full',action='store_true');ap.add_argument('--agent',action='store_true');ap.add_argument('--variant',choices=VARIANTS);ap.add_argument('--winner',action='store_true');ap.add_argument('--out');a=ap.parse_args()
    if a.action=='doctor':
        d=snapshot();print(json.dumps({'hardware':d,'warnings':preflight(d),'notes':'Available RAM is not commit. Samples can miss peaks. GPU stats refer to first GPU.'},indent=2));return
    if not a.pack:ap.error('--pack required')
    pack=Path(a.pack).resolve();exe=Path(a.exe).resolve()
    if not pack.is_file():ap.error('Install a Basalt pack first.')
    if a.action=='config':
        if not a.out:ap.error('--out required')
        if a.winner:
            r=json.loads((CONFIG/'memory-winner.json').read_text(encoding='utf-8'));variant=validate_winner(r,pack,exe,snapshot())
        elif a.variant:variant=a.variant
        else:ap.error('--variant or --winner required')
        # Only normal runs learn placement, never calibration trials.
        learn=PROFILES/(pack.name+'-'+variant+'.prof');learn.parent.mkdir(exist_ok=True)
        cfg=configuration(pack,variant,a.port,learn);atomic_json(a.out,cfg);print(cfg['models'][0]['max-context']);return
    if not exe.is_file():ap.error('Basalt executable missing.')
    try:
        v=subprocess.run([str(exe),'--version'],cwd=exe.parent.parent,capture_output=True,text=True,timeout=15,check=True)
    except (OSError,subprocess.SubprocessError) as e:ap.error('Unable to verify engine version: '+str(e))
    if RELEASE not in v.stdout+v.stderr:ap.error('Unexpected Basalt version; use pinned '+RELEASE)
    if busy(a.port) or busy(8090):ap.error('Close existing engines and MAX first.')
    issues=preflight(snapshot());
    if issues:ap.error(' '.join(issues))
    out=REPORTS/('memory-'+datetime.now().strftime('%Y%m%d-%H%M%S-%f'));out.mkdir(parents=True);rows=[];nonce=secrets.token_hex(8);initial=memory_identity(pack,exe,snapshot())
    variants=[a.variant] if a.variant else list(QUICK)+[x for x in VARIANTS if x not in QUICK and (a.agent or x not in SESSION_ONLY)] if a.full else list(QUICK)+(['spec8','dmtp8','dflash','cpu03','ctx16','cacheoff','cache4'] if a.agent else [])
    print('Calibration starts engines sequentially; Ctrl+C stops the current run. Reports:',out,flush=True)
    def run_one(variant,phase):
        issues=preflight(snapshot())
        if issues:print('Stopped before',variant,issues,flush=True);return False
        if memory_identity(pack,exe,snapshot())!=initial:
            print('Engine, model or hardware identity changed. Stopping.',flush=True);return False
        print('Testing',phase,variant,flush=True);trial_dir=out/(phase+'-'+variant);trial_dir.mkdir();row=run_candidate(exe,pack,variant,a.port,trial_dir,agent=a.agent,fixture_nonce=nonce);row['phase']=phase;rows.append(row)
        atomic_json(out/'progress.json',{'results':rows});print(variant,row['passed'],'/',len(CHECKS),'tool:',row['tool_call_passed'],'workload:',row['workloads_passed'],'/',len(WORKLOAD),row.get('workload_seconds'),row['error'],flush=True)
        if memory_identity(pack,exe,snapshot())!=initial:
            print('Identity changed during run. Stopping.',flush=True);return False
        if row.get('memory',{}).get('pressure_abort'):print('Memory guard tripped. Stopping sweep.',flush=True);return False
        time.sleep(3);return True
    completed=True
    for variant in variants:
        if not run_one(variant,'screen'):completed=False;break
    if not a.variant and completed:
        finalists=[v for v,_ in rankings(rows)[:2]]
        for variant in reversed(finalists):
            if not run_one(variant,'confirm'):completed=False;break
    min_runs=1 if a.variant else 2
    result={'release':RELEASE,'pack':str(pack),'pack_size':pack.stat().st_size,'pack_mtime_ns':pack.stat().st_mtime_ns,'runtime_identity':initial,'fixture_nonce_sha256':hashlib.sha256(nonce.encode()).hexdigest(),'results':rows,'winner':pick(rows,min_runs) if completed else None,'selection_min_runs':min_runs,'agent_workload':a.agent,'sweep_completed':completed,'limitations':'Screening plus reverse-order finalist confirmation; OS file cache not cleared; no claim of general quality or pure decode throughput. End-to-end TPS includes prefill. Confirm selected profile with full task benchmark.'}
    atomic_json(out/'summary.json',result)
    if not a.variant:
        if publish_winner(CONFIG/'memory-winner.json',result,pack,exe,snapshot()):
            try:
                from ultra_tools import record_calibration
                record_calibration(result,out/'summary.json')
            except Exception as e:print('Optional knowledge record failed:',str(e)[:200],flush=True)
        else:print('No confirmed winner; previous selection left untouched.',flush=True)
    print('Winner (screening only):',result['winner'],'Report:',out,flush=True)
    if not result['winner'] and not a.variant:sys.exit(1)
if __name__=='__main__':main()
