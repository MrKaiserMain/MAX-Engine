"""Add project-local MAX skills and MCP without overwriting existing project files."""
import argparse, json, os, secrets, shutil, sys, time
from pathlib import Path
from qwenmax import config
ROOT=Path(__file__).resolve().parent
CORE_SKILLS=frozenset(('root-cause','repo-audit','implementation','test-design','code-review','performance','security-review','api-design','context-management','evidence-verification','git-workflow','tool-verification'))

def atomic(path,data):
    tmp=path.with_name('.'+path.name+'-'+secrets.token_hex(6)+'.tmp')
    try:tmp.write_bytes(data);os.replace(tmp,path)
    finally:tmp.unlink(missing_ok=True)

def integration_fragment(version=2,context=8192,python=sys.executable,token='',compact=False):
    """Complete manual fallback (provider and MCP), without writing to a project."""
    result=config(version,8090,context,token)
    script=ROOT/('compact_mcp.py' if compact else 'ultra_tools.py')
    command=[str(Path(python).resolve()),str(script)]+([] if compact else ['mcp'])
    entry={'type':'local','command':command,**({'protocol':'legacy','disabled':False} if version==2 else {'enabled':True})}
    result['mcp']={'servers':{'qwenmax-tools':entry}} if version==2 else {'qwenmax-tools':entry}
    return result

def integrate(project,version=2,context=8192,python=sys.executable,token='',compact=False):
    project=Path(project).resolve();path=project/'opencode.json'
    if not project.is_dir():raise ValueError('Project must exist')
    if (project/'opencode.jsonc').exists():raise ValueError('Existing JSONC: manual merge only; unchanged')
    if path.is_symlink():raise ValueError('Config symlink refused')
    orig=path.read_bytes() if path.exists() else None
    cur=json.loads(orig.decode('utf-8-sig')) if orig is not None else {'$schema':'https://opencode.ai/config.json'}
    if not isinstance(cur,dict):raise ValueError('Invalid existing config')
    key='providers' if version==2 else 'provider';other='provider' if version==2 else 'providers'
    if other in cur:raise ValueError('Version mismatch')
    providers=cur.setdefault(key,{})
    if not isinstance(providers,dict):raise ValueError('Invalid providers')
    new=config(version,8090,context,token)[key]['qwenmax'];old=providers.get('qwenmax')
    if old is not None and old!=new:
        # Upgrade only known v1 package-generated provider, preserving all other custom config.
        known=any(old==config(version,8090,c,token)[key]['qwenmax'] for c in (8192,16384,32768))
        if not known:raise ValueError('Custom qwenmax provider exists; manual merge required')
    providers['qwenmax']=new
    mcp=cur.setdefault('mcp',{})
    if not isinstance(mcp,dict):raise ValueError('Invalid MCP config')
    servers=mcp.setdefault('servers',{}) if version==2 else mcp
    if not isinstance(servers,dict):raise ValueError('Invalid MCP server map')
    fullcmd=[str(Path(python).resolve()),str(ROOT/'ultra_tools.py'),'mcp']
    compactcmd=[str(Path(python).resolve()),str(ROOT/'compact_mcp.py')]
    cmd=compactcmd if compact else fullcmd
    entry={'type':'local','command':cmd,**({'protocol':'legacy','disabled':False} if version==2 else {'enabled':True})}
    if 'qwenmax-tools' in servers and servers['qwenmax-tools']!=entry:
        previous=servers['qwenmax-tools']
        if previous not in ({**entry,'command':fullcmd},{**entry,'command':compactcmd}):raise ValueError('Existing qwenmax-tools differs; manual merge required')
    servers['qwenmax-tools']=entry
    skillroot=project/'.opencode'/'skills'
    if any(p.is_symlink() for p in (project/'.opencode',skillroot)):raise ValueError('Skill directory symlink refused')
    planned=[];skipped=[];archive=[]
    for src in sorted((ROOT/'skills').glob('*/SKILL.md')):
        target=skillroot/('max-'+src.parent.name)/'SKILL.md';raw=src.read_text(encoding='utf-8').replace('name: '+src.parent.name+'\n','name: max-'+src.parent.name+'\n',1).encode()
        if target.parent.is_symlink() or target.is_symlink():raise ValueError('Skill symlink refused')
        if target.exists():
            if target.read_bytes()!=raw:skipped.append(str(target))
            elif compact and src.parent.name not in CORE_SKILLS:archive.append((target,raw))
        elif not compact or src.parent.name in CORE_SKILLS:planned.append((target,raw))
    payload=(json.dumps(cur,ensure_ascii=False,indent=2)+'\n').encode();backup=None;created=[];archived=[];archive_root=None
    try:
        for target,raw in planned:
            target.parent.mkdir(parents=True,exist_ok=True)
            with target.open('xb') as f:f.write(raw)
            created.append(target)
        if archive:
            base=project/'.qwenmax-skill-backups'
            if base.is_symlink():raise ValueError('Skill backup directory symlink refused')
            archive_root=base/str(time.time_ns());archive_root.mkdir(parents=True,exist_ok=False)
            for target,raw in archive:
                # Preserve byte-identical generated files only; custom/extra files stay in place.
                if target.read_bytes()!=raw:skipped.append(str(target));continue
                dest=archive_root/target.parent.name/'SKILL.md';dest.parent.mkdir()
                if target.is_symlink():raise ValueError('Skill symlink refused')
                os.replace(target,dest);archived.append((target,dest))
        if orig!=payload:
            if orig is not None:
                backup=path.with_name(f'opencode.json.qwenmax-ultra-{time.time_ns()}.bak');backup.write_bytes(orig)
            atomic(path,payload)
    except BaseException:
        for target,dest in reversed(archived):
            if not target.exists():os.replace(dest,target)
        for t in created:t.unlink(missing_ok=True)
        raise
    return {'config':str(path),'backup':str(backup) if backup else None,'skills_added':len(created),'skills_preserved_custom':skipped,'mcp':'qwenmax-tools','compact':compact,'skills_archived':len(archived),'skill_backup':str(archive_root) if archive_root else None}
def main():
    p=argparse.ArgumentParser();p.add_argument('project',nargs='?');p.add_argument('--fragment',action='store_true');p.add_argument('--version',type=int,choices=[1,2],default=2);p.add_argument('--context',type=int,choices=[8192,16384,32768],default=8192);p.add_argument('--compact',action='store_true');a=p.parse_args()
    if a.fragment:
        print(json.dumps(integration_fragment(a.version,a.context,token=os.environ.get('QWENMAX_TOKEN',''),compact=a.compact),ensure_ascii=False,indent=2));return
    if not a.project:p.error('Project folder required')
    try:print(json.dumps(integrate(a.project,a.version,a.context,token=os.environ.get('QWENMAX_TOKEN',''),compact=a.compact),ensure_ascii=False,indent=2))
    except (OSError,ValueError,TypeError) as e:p.exit(1,str(e)+'\n')
if __name__=='__main__':main()
