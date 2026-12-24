"""Local process supervisor. Only starts/stops the two children it owns.
No network listeners, shell commands from model output, or PID-based adoption.
"""
from __future__ import annotations
import argparse, contextlib, http.client, json, os, re, signal, socket, subprocess, sys, time, uuid
from pathlib import Path
from max_paths import APP, CONFIG, LOGS
from ultra_engine import hash_file, model_stamp

ACTIVE = {'starting','loading','ready','degraded','stopping'}
TERMINAL = {'stopped','failed'}
RUN_ID = re.compile(r'^[0-9a-f]{32}$')

def atomic_json(path, data):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    tmp=path.with_name(f'.{path.name}.{uuid.uuid4().hex}.tmp')
    try:
        tmp.write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
        # Windows readers may briefly hold the file open. Do not lose status over a transient sharing violation.
        for attempt in range(10):
            try: os.replace(tmp,path);break
            except PermissionError:
                if attempt==9:raise
                time.sleep(.025*(attempt+1))
    finally:tmp.unlink(missing_ok=True)

def read_json(path):
    try:
        data=json.loads(Path(path).read_text(encoding='utf-8-sig'))
        return data if isinstance(data,dict) else None
    except (OSError,ValueError):return None

@contextlib.contextmanager
def exclusive(path):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    with open(path,'a+b') as f:
        f.seek(0,os.SEEK_END)
        if f.tell()==0:f.write(b'0');f.flush()
        f.seek(0)
        if os.name=='nt':
            import msvcrt
            msvcrt.locking(f.fileno(),msvcrt.LK_NBLCK,1)
            try:yield
            finally:f.seek(0);msvcrt.locking(f.fileno(),msvcrt.LK_UNLCK,1)
        else:
            import fcntl
            fcntl.flock(f.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
            try:yield
            finally:fcntl.flock(f.fileno(),fcntl.LOCK_UN)

def port_open(port):
    try:
        with socket.create_connection(('127.0.0.1',port),timeout=.3):return True
    except OSError:return False

def health(port, engine, expected_instance=None):
    conn=http.client.HTTPConnection('127.0.0.1',port,timeout=4)
    try:
        conn.request('GET','/health');r=conn.getresponse();data=json.loads(r.read(65536))
        if (r.status!=200 or not isinstance(data,dict) or data.get('engine')!=engine
                or data.get('instance_id')!=expected_instance or not isinstance(data.get('version'),str)):
            return None
        return data.get('status')=='ok'
    except (OSError,ValueError,http.client.HTTPException):return None
    finally:conn.close()

def runtime_identity(spec, verify=False):
    identity = spec.get('runtime_identity')
    if identity is None:
        return {'kind': 'standard'}
    if (not isinstance(identity, dict) or set(identity) != {'kind', 'engine_sha256', 'config_sha256', 'model_stamp'}
            or identity.get('kind') != 'local-max-engine' or spec.get('engine') != 'basalt'
            or any(not isinstance(identity.get(key), str) or not re.fullmatch(r'[0-9a-f]{64}', identity[key])
                   for key in ('engine_sha256', 'config_sha256', 'model_stamp'))):
        raise ValueError('Invalid native runtime identity')
    cmd = spec['engine_command']
    if len(cmd) != 4 or cmd[1:3] != ['serve', '--config'] or not Path(cmd[3]).is_absolute():
        raise ValueError('Unexpected native engine command')
    if verify:
        if hash_file(cmd[0]) != identity['engine_sha256'] or hash_file(cmd[3]) != identity['config_sha256']:
            raise ValueError('Native binary or config changed after preflight')
        native_model_path(spec, identity)
    return dict(identity)


def native_model_path(spec, identity):
    """Bind the actual configured model to the stat snapshot captured by preflight."""
    try:
        models=json.loads(Path(spec['engine_command'][3]).read_text(encoding='utf-8'))['models']
        if not isinstance(models,list) or len(models)!=1:
            raise ValueError('Expected exactly one native model')
        path=Path(models[0]['model'])
        if not path.is_absolute():raise ValueError('Expected absolute native model path')
        if model_stamp(path)!=identity['model_stamp']:
            raise ValueError('Native model pack changed after preflight')
        return path
    except (OSError, KeyError, TypeError, IndexError) as exc:
        raise ValueError('Native model pack or configuration unavailable after preflight') from exc


def validate_spec(spec):
    if not isinstance(spec,dict) or spec.get('engine') not in ('basalt','polystrata'):
        raise ValueError('Invalid engine')
    if not RUN_ID.fullmatch(str(spec.get('id',''))):raise ValueError('Invalid run ID')
    for key in ('engine_command','gateway_command'):
        cmd=spec.get(key)
        if not isinstance(cmd,list) or not cmd or not all(isinstance(s,str) and s and '\x00' not in s for s in cmd):
            raise ValueError('Invalid command')
        if not Path(cmd[0]).is_absolute() or not Path(cmd[0]).is_file():raise ValueError('Executable missing: '+key)
    for key in ('engine_cwd','gateway_cwd'):
        p=spec.get(key)
        if not isinstance(p,str) or not Path(p).is_absolute() or not Path(p).is_dir():raise ValueError('Working directory missing: '+key)
    a,b=spec.get('backend_port',8080),spec.get('gateway_port',8090)
    if type(a) is not int or type(b) is not int or not (1024<=a<=65535 and 1024<=b<=65535) or a==b:
        raise ValueError('Invalid ports')
    runtime_identity(spec)
    return a,b

def launch(cmd,cwd,log,env):
    kwargs={'creationflags':subprocess.CREATE_NEW_PROCESS_GROUP} if os.name=='nt' else {'start_new_session':True}
    return subprocess.Popen(cmd,cwd=cwd,stdin=subprocess.DEVNULL,stdout=log,stderr=subprocess.STDOUT,env=env,shell=False,**kwargs)

def kill_owned(proc, grace=3):
    """Best-effort tree shutdown. Never adopts another process by listening port."""
    if proc is None:return
    if os.name!='nt':
        try:os.killpg(proc.pid,signal.SIGTERM)
        except ProcessLookupError:return
        try:proc.wait(timeout=grace)
        except subprocess.TimeoutExpired:pass
        # Kill surviving group members, not other groups.
        try:os.killpg(proc.pid,signal.SIGKILL)
        except ProcessLookupError:pass
    elif proc.poll() is None:
        # Target only a still-live child with a process handle retained by Popen.
        try:
            proc.send_signal(signal.CTRL_BREAK_EVENT)
            proc.wait(timeout=grace)
        except (OSError,subprocess.TimeoutExpired):
            if proc.poll() is None:
                try:subprocess.run(['taskkill.exe','/PID',str(proc.pid),'/T','/F'],stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=8,check=False)
                except (OSError,subprocess.TimeoutExpired):pass
                if proc.poll() is None:proc.kill()
    try:proc.wait(timeout=3)
    except subprocess.TimeoutExpired:pass

class WindowsJob:
    """Best-effort kill-on-close Job Object for Windows children and their descendants.
    The supervisor itself is not assigned. If an external Job policy disallows
    nesting, the explicit child termination path remains available.
    """
    def __init__(self):
        self.handle=None
        if os.name!='nt':return
        import ctypes as c
        from ctypes import wintypes as w
        self.c=c;self.k=c.WinDLL('kernel32',use_last_error=True)
        class BASIC(c.Structure):
            _fields_=[('PerProcessUserTimeLimit',c.c_longlong),('PerJobUserTimeLimit',c.c_longlong),('LimitFlags',w.DWORD),('MinimumWorkingSetSize',c.c_size_t),('MaximumWorkingSetSize',c.c_size_t),('ActiveProcessLimit',w.DWORD),('Affinity',c.c_size_t),('PriorityClass',w.DWORD),('SchedulingClass',w.DWORD)]
        class IO(c.Structure):_fields_=[(n,c.c_ulonglong) for n in ('ReadOperationCount','WriteOperationCount','OtherOperationCount','ReadTransferCount','WriteTransferCount','OtherTransferCount')]
        class EXTENDED(c.Structure):_fields_=[('BasicLimitInformation',BASIC),('IoInfo',IO),('ProcessMemoryLimit',c.c_size_t),('JobMemoryLimit',c.c_size_t),('PeakProcessMemoryUsed',c.c_size_t),('PeakJobMemoryUsed',c.c_size_t)]
        self.k.CreateJobObjectW.argtypes=[c.c_void_p,w.LPCWSTR];self.k.CreateJobObjectW.restype=w.HANDLE
        self.k.SetInformationJobObject.argtypes=[w.HANDLE,c.c_int,c.c_void_p,w.DWORD];self.k.SetInformationJobObject.restype=w.BOOL
        self.k.AssignProcessToJobObject.argtypes=[w.HANDLE,w.HANDLE];self.k.AssignProcessToJobObject.restype=w.BOOL
        self.k.CloseHandle.argtypes=[w.HANDLE];self.k.CloseHandle.restype=w.BOOL
        h=self.k.CreateJobObjectW(None,None)
        if not h:return
        info=EXTENDED();info.BasicLimitInformation.LimitFlags=0x2000 # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if not self.k.SetInformationJobObject(h,9,c.byref(info),c.sizeof(info)):
            self.k.CloseHandle(h);return
        self.handle=h
    def assign(self,process):
        if not self.handle:return False
        return bool(self.k.AssignProcessToJobObject(self.handle,int(process._handle)))
    def close(self):
        if self.handle:self.k.CloseHandle(self.handle);self.handle=None

def run(spec,config=CONFIG,logs=LOGS,poll=1.,startup_timeout=1800.):
    backend_port,gateway_port=validate_spec(spec)
    identity=runtime_identity(spec)
    config,logs=Path(config),Path(logs);rid=spec['id'];directory=logs/rid
    directory.mkdir(parents=True,exist_ok=False)
    status_file=directory/'status.json';stop_file=directory/'stop.json'
    state={'id':rid,'engine':spec['engine'],'state':'starting','gateway_port':gateway_port,'backend_port':backend_port,'started_at':time.time(),'heartbeat':time.time(),'owned':True,'error':None,'runtime_identity':identity}
    engine=gateway=None;job=None;error=None;final='stopped'
    def publish(phase=None,**extra):
        if phase:state['state']=phase
        state.update(extra,heartbeat=time.time());atomic_json(status_file,state)
    def stopped():return (read_json(stop_file) or {}).get('id')==rid
    try:
        with exclusive(config/'supervisor.lock'):
            atomic_json(config/'active.json',{'id':rid})
            publish('starting')
            try:
                if port_open(backend_port) or port_open(gateway_port):raise RuntimeError('Port occupied; no external process will be stopped.')
                env=os.environ.copy();env['PYTHONUNBUFFERED']='1';env['QWENMAX_INSTANCE_ID']=rid
                env['QWENMAX_RUNTIME_KIND']=identity['kind']
                env['QWENMAX_ENGINE_SHA256']=identity.get('engine_sha256','')
                env['QWENMAX_CONFIG_SHA256']=identity.get('config_sha256','')
                env['QWENMAX_MODEL_STAMP']=identity.get('model_stamp','')
                job=WindowsJob()
                with open(directory/'engine.log','ab',buffering=0) as elog,open(directory/'gateway.log','ab',buffering=0) as glog:
                    runtime_identity(spec, verify=True)
                    native_pack=native_model_path(spec,identity) if identity['kind']=='local-max-engine' else None
                    engine=launch(spec['engine_command'],spec['engine_cwd'],elog,env);ej=job.assign(engine)
                    gateway=launch(spec['gateway_command'],spec['gateway_cwd'],glog,env);gj=job.assign(gateway)
                    publish('loading',engine_pid=engine.pid,gateway_pid=gateway.pid,windows_job=bool(ej and gj))
                    deadline=time.monotonic()+startup_timeout;last=0;seen_ready=False
                    while True:
                        if stopped():break
                        if engine.poll() is not None:raise RuntimeError(f'Engine exited with code {engine.returncode}. See engine.log.')
                        if gateway.poll() is not None:raise RuntimeError(f'Gateway exited with code {gateway.returncode}. See gateway.log.')
                        now=time.monotonic()
                        if now-last>=max(8. if seen_ready else 2.,poll):
                            if native_pack is not None and model_stamp(native_pack)!=identity['model_stamp']:
                                raise RuntimeError('Native model pack changed during run')
                            h=health(gateway_port,spec['engine'],rid);last=now
                            if h is True:seen_ready=True;publish('ready')
                            elif seen_ready:publish('degraded')
                            else:publish('loading')
                        if not seen_ready and now>deadline:raise RuntimeError('Model did not report READY within startup timeout. See engine.log.')
                        time.sleep(poll)
            except KeyboardInterrupt:pass
            except Exception as exc:error=str(exc);final='failed'
            finally:
                try:publish('stopping',error=error)
                finally:
                    try:kill_owned(gateway)
                    finally:
                        try:kill_owned(engine)
                        finally:
                            if job:job.close()
                # Check that ports are free; do not kill processes we do not own.
                if port_open(backend_port) or port_open(gateway_port):
                    error=(error+'; ' if error else '')+'A port remains occupied. Check logs and close remaining engine manually.';final='failed'
                publish(final,error=error,ended_at=time.time())
    except (OSError,RuntimeError) as exc:
        # Lock failure must not overwrite the currently active run.
        publish('failed',error=str(exc),ended_at=time.time());return 1
    return 0 if final=='stopped' else 1

def active_status(config=CONFIG,logs=LOGS):
    rid=(read_json(Path(config)/'active.json') or {}).get('id','')
    if not isinstance(rid,str) or not RUN_ID.fullmatch(rid):return {'state':'not_started'}
    obj=read_json(Path(logs)/rid/'status.json') or {'id':rid,'state':'starting','heartbeat':0}
    if obj.get('id')!=rid:return {'state':'unknown'}
    if obj.get('state') in ACTIVE and (type(obj.get('heartbeat')) not in (int,float) or time.time()-obj['heartbeat']>40):
        return {**obj,'state':'stale','error':'Supervisor heartbeat expired. Check logs and occupied ports; no process was killed.'}
    return obj

def stop(config=CONFIG,logs=LOGS,timeout=25.):
    obj=active_status(config,logs)
    if obj.get('state') in {'stopped','not_started'}:return True
    if obj.get('state')=='failed':return False
    if obj.get('state') not in ACTIVE:return False
    rid=obj['id'];atomic_json(Path(logs)/rid/'stop.json',{'id':rid})
    end=time.monotonic()+timeout
    while time.monotonic()<end:
        state=read_json(Path(logs)/rid/'status.json') or {}
        if state.get('state') in TERMINAL:return state.get('state')=='stopped'
        time.sleep(.2)
    return False

def main():
    p=argparse.ArgumentParser();p.add_argument('action',choices=['run','status','stop']);p.add_argument('--spec',type=Path);p.add_argument('--startup-timeout',type=float,default=1800.);a=p.parse_args()
    if a.action=='status':print(json.dumps(active_status(),ensure_ascii=False));return 0
    if a.action=='stop':
        ok=stop();print('Stopped.' if ok else 'Stop not confirmed. Inspect logs; unknown processes were not terminated.');return 0 if ok else 1
    if a.spec is None:p.error('--spec required')
    return run(read_json(a.spec),startup_timeout=a.startup_timeout)
if __name__=='__main__':raise SystemExit(main())
