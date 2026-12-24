"""Local, allowlisted support snapshot. No prompts, raw logs, secrets or absolute paths.
Runs without third-party dependencies. No upload, filesystem mutation except the report.
"""
import argparse
import json
import math
import platform
import re
import shutil
import socket
import time
from datetime import datetime, timezone
from pathlib import Path
from benchmark_ultra import hardware
from max_paths import HOME, APP, REPORTS
from service_manager import atomic_json
from stream_guard import strict_json

LIMIT=256*1024
STATES={'starting','loading','ready','degraded','stopping','stopped','failed','stale','not_started','unknown'}
TASKS={'InstallBasalt','InstallBase','InstallSwift','StartSelected','Stop','InstallOpenCode','OpenCode','Connect','Diagnostics','SelfTest','Smoke','Bench','Calibrate','StartTuned','Verify','Import','Support'}
REASONS=(('hash_mismatch',r'sha.?256|hash mismatch|checksum'),('gpu_driver',r'\bdriver\b|nvidia-smi|blackwell'),('memory_pressure',r'out of memory|\boom\b|memory pressure|not enough memory|ram headroom|\bvram\b'),('cuda_runtime',r'cublas|cuda|dll|redistributable|visual c\+\+'),('disk_space',r'disk space|no space|disk full'),('port_conflict',r'port.*(?:busy|occupied|remains)|address already in use'),('download',r'download|curl|partial retained'),('timeout',r'timeout|timed out|did not report|did not become'),('configuration',r'config|profile|invalid|version differs'),('process_exit',r'exited|exit code|supervisor'),('api',r'http|api|backend|stream|tool call'))

def category(value):
    if not value:return None
    if not isinstance(value,str):return 'unknown'
    for key,pat in REASONS:
        if re.search(pat,value[:8000],re.I):return key
    return 'unknown'

def finite_number(v):return v if type(v) in (int,float) and math.isfinite(v) and 0<=v<=10**12 else None

def choice(v,allowed,default=None):return v if isinstance(v,str) and v in allowed else default

def read_obj(path):
    try:
        # Do not follow an explicitly redirected status file. Controlled path only.
        if path.is_symlink() or path.stat().st_size>LIMIT:return {}
        with path.open('rb') as f:raw=f.read(LIMIT+1)
        if len(raw)>LIMIT:return {}
        d=strict_json(raw);return d if isinstance(d,dict) else {}
    except (OSError,ValueError,TypeError,RecursionError):return {}

def file_state(path):
    try:
        if path.is_symlink() or not path.is_file():return {'present':False,'bytes':None}
        return {'present':True,'bytes':path.stat().st_size}
    except OSError:return {'present':False,'bytes':None}

def safe_hardware(d):
    out={k:finite_number(d.get(k)) for k in ('ram_total_mib','ram_available_mib','vram_total_mib','vram_used_mib','gpu_util_pct','commit_used_mib','commit_limit_mib')}
    # Only conventional GPU model names and numeric driver versions; no free text.
    gpu=d.get('gpu');driver=d.get('driver')
    out['gpu']=gpu if isinstance(gpu,str) and re.fullmatch(r'(?:NVIDIA|GeForce|RTX|Tesla|Quadro)[A-Za-z0-9 .()+_-]{1,90}',gpu) else None
    out['driver']=driver if isinstance(driver,str) and re.fullmatch(r'\d{2,5}(?:\.\d{1,5}){0,3}',driver) else None
    return out

def port_open(port):
    try:
        with socket.create_connection(('127.0.0.1',port),timeout=.25):return True
    except OSError:return False

def snapshot(root=HOME, hw=hardware, port_check=port_open):
    root=Path(root);app=root/'app';config=root/'config';logs=root/'logs';reports=root/'reports'
    manifest=read_obj(app/'basalt_manifest.json');layout=read_obj(root/'MAX_LAYOUT.json')
    packs={}
    for quant in ('2.00','2.50'):
        info=manifest.get('packs',{}).get(quant,{}) if isinstance(manifest.get('packs'),dict) else {}
        name=info.get('name') if isinstance(info,dict) else None
        if isinstance(name,str) and re.fullmatch(r'[A-Za-z0-9._-]+\.basalt',name):
            path=root/'models'/'Basalt'/name
            packs[quant]={'complete_file':file_state(path),'partial_file':file_state(path.with_name(name+'.partial')),'hash_verified':None}
    paths={'uv':'runtime/uv/uv.exe','cublas':'runtime/cublas/cublas64_13.dll','cublas_lt':'runtime/cublas/cublasLt64_13.dll','basalt':'runtime/Basalt/bin/basalt.exe','basalt_python':'runtime/Basalt/.venv/Scripts/python.exe','polystrata':'runtime/PolyStrata/terminal/setup.py','poly_python':'runtime/PolyStrata/terminal/.venv/Scripts/python.exe','opencode':'runtime/OpenCode/opencode.exe'}
    rid=read_obj(config/'active.json').get('id');status={}
    if isinstance(rid,str) and re.fullmatch(r'[0-9a-f]{32}',rid):status=read_obj(logs/rid/'status.json')
    state=choice(status.get('state'),STATES,'not_started');beat=finite_number(status.get('heartbeat'))
    if state in {'starting','loading','ready','degraded','stopping'} and (beat is None or time.time()-beat>40):state='stale'
    task=read_obj(config/'task-status.json');sel=read_obj(config/'basalt-selected.json');poly=read_obj(config/'selected.json')
    first={}
    try:
        candidates=[p for p in reports.glob('first-run-*.json') if not p.is_symlink() and p.is_file()]
        if candidates:first=read_obj(max(candidates,key=lambda p:p.stat().st_mtime_ns))
    except OSError:pass
    checks=[]
    for row in first.get('checks',[]) if isinstance(first.get('checks'),list) else []:
        if isinstance(row,dict):checks.append({'case':choice(row.get('case'),{'math','tool_roundtrip'},'other'),'correct':row.get('correct') is True,'wall_s':finite_number(row.get('wall_s')),'error_category':category(row.get('error'))})
    try:disk=round(shutil.disk_usage(root).free/2**30,2)
    except OSError:disk=None
    try:hw_data=safe_hardware(hw())
    except Exception:hw_data={}
    version=layout.get('version')
    return {'schema':1,'created_utc':datetime.now(timezone.utc).isoformat(),'version':version if isinstance(version,str) and re.fullmatch(r'\d+\.\d+\.\d+',version) else None,'os':{'system':choice(platform.system(),{'Windows','Linux','Darwin'},'other'),'release':platform.release() if re.fullmatch(r'[A-Za-z0-9._-]{1,40}',platform.release()) else None},'hardware':hw_data,'disk_free_gib':disk,'ports_occupied':{str(p):bool(port_check(p)) for p in (8080,8090)},'components':{k:file_state(root/v)['present'] for k,v in paths.items()},'basalt_packs':packs,'selection':{'basalt_quant':choice(sel.get('quant'),{'2.00','2.50'}),'basalt_profile':choice(sel.get('profile'),{'safe','balanced','mapped','dflash','nvfp4-kv'}),'poly_family':choice(poly.get('family'),{'qwen4','qwen4-gsq-swift'}),'poly_model':choice(poly.get('model'),{'UD-IQ2_XS','IQ2_S'})},'service':{'state':state,'engine':choice(status.get('engine'),{'basalt','polystrata'}),'error_category':category(status.get('error')),'windows_job':status.get('windows_job') if type(status.get('windows_job')) is bool else None},'task':{'action':choice(task.get('action'),TASKS),'state':choice(task.get('state'),{'running','completed','failed'}),'error_category':category(task.get('message')) if task.get('state')=='failed' else None},'first_run':{'present':bool(first),'passed':first.get('passed') is True if first else None,'completed':first.get('completed') if type(first.get('completed')) is bool else None,'error_category':category(first.get('error')),'checks':checks[:8]},'privacy':'Allowlisted metadata only. No raw logs, prompts, knowledge, project paths, command lines or credentials. Review before sharing. File presence does not prove a valid checksum.'}

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--out',type=Path);a=p.parse_args();out=a.out or REPORTS/f'support-{datetime.now():%Y%m%d-%H%M%S-%f}.json'
    atomic_json(out,snapshot());print('Support report (review before sharing):',out);return 0
if __name__=='__main__':raise SystemExit(main())
