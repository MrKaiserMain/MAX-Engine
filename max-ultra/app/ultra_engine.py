"""Basalt v0.11.0 / STQ v3 manifests and reproducible profile generation."""
import argparse, hashlib, json, os, stat, sys
from pathlib import Path
RELEASE='v0.11.0'
ASSET='basalt-v0.11.0-windows-x64.zip'
ASSET_SHA='9858b53058cb57808cb44b49049cc90360767dee3efe430eceeefa06fdb1db65'
REPO='florian862-art/Qwen4-35B-A3B-STQ-Basalt'
PACKS={'2.00':('Qwen4-35B-A3B-STQ-2.000bpw-6GB-8GB.basalt','41ad456ae5041dcb445e7176f10ad5f04c5b05e569d8eaa1a2ee0eee07662985',22.80),'2.50':('Qwen4-35B-A3B-STQ-2.500bpw-8GB.basalt','2b43b76944a5e5f2f2403db5a8868b5981d1a39c7733f8aa27f47525dae49d87',24.68)}
PROFILES={'safe':{'context':8192,'spec':4,'drafter':'mtp','kv':'int8','mmap':False},'balanced':{'context':16384,'spec':8,'drafter':'mtp','kv':'int8','mmap':False},'mapped':{'context':8192,'spec':4,'drafter':'mtp','kv':'int8','mmap':True},'dflash':{'context':8192,'spec':4,'drafter':'dflash2','kv':'int8','mmap':False},'nvfp4-kv':{'context':8192,'spec':4,'drafter':'mtp','kv':'nvfp4','mmap':False}}
def hash_file(path):
    h=hashlib.sha256()
    with open(path,'rb') as f:
        for chunk in iter(lambda:f.read(8*1024*1024),b''):h.update(chunk)
    return h.hexdigest()
def model_stamp(path):
    """Fast change detector, not a content hash or authentication of model weights."""
    info=Path(path).stat()
    if not stat.S_ISREG(info.st_mode) or info.st_size<=0:
        raise ValueError('Model pack is not a nonempty regular file')
    fields=(info.st_dev,info.st_ino,info.st_size,info.st_mtime_ns,info.st_ctime_ns)
    return hashlib.sha256(':'.join(map(str,fields)).encode('ascii')).hexdigest()

def profile(pack,mode='safe',port=8080):
    p=PROFILES[mode];pack=Path(pack).resolve()
    if not 1<=port<=65535:raise ValueError('Invalid port')
    m={'model':str(pack),'alias':'qwen4','gpu':'0','max-context':p['context'],'kv':p['kv'],'max-running':1,'vision':'off','drafter':p['drafter'],'spec':p['spec'],'ple-io':'direct','vram-reserve-mib':700,'ram-reserve-mib':3072,'prompt-cache':2,'checkpoint-pool-mib':512,'conversation-cache-mib':0,'grammar':True,'fit-max-tokens':True}
    if p['mmap']:m['mmap-experts']=True
    return {'version':2,'models':[m],'server':{'host':'127.0.0.1','port':port,'max-queue':1,'queue-timeout':60,'health-loading':503,'max-payload-mib':8,'debug':False}}
def main():
    p=argparse.ArgumentParser();p.add_argument('action',choices=['manifest','config','verify']);p.add_argument('--quant',choices=PACKS,default='2.00');p.add_argument('--profile',choices=PROFILES,default='safe');p.add_argument('--pack');p.add_argument('--out');p.add_argument('--port',type=int,default=8080);a=p.parse_args()
    name,sha,size=PACKS[a.quant]
    if a.action=='manifest':print(json.dumps({'asset':ASSET,'asset_sha256':ASSET_SHA,'release':RELEASE,'repo':REPO,'pack':name,'sha256':sha,'size_gib':size,'context':PROFILES[a.profile]['context']}));return
    if not a.pack:p.error('--pack required')
    if a.action=='verify':
        got=hash_file(a.pack);print(got);sys.exit(0 if got==sha else 1)
    if not Path(a.pack).is_file() or not a.out:p.error('existing --pack and --out required')
    dest=Path(a.out);tmp=dest.with_suffix('.tmp');tmp.write_text(json.dumps(profile(a.pack,a.profile,a.port),indent=2)+'\n',encoding='utf-8');os.replace(tmp,dest)
if __name__=='__main__':main()
