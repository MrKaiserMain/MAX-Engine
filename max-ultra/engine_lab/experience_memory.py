"""Explicit import of a locally generated, structurally validated hardware ABBA summary.
No model-generated answer or raw prompt is indexed; reports are not cryptographically attested.
"""
from pathlib import Path
import argparse,hashlib,json,math
import mission_lab as m
import ultra_tools as kb

def publish(file,db=kb.DB):
    file=Path(file).resolve()
    if file.stat().st_size>8*1024**2:raise ValueError('Oversized report')
    raw=file.read_bytes();r=json.loads(raw);v=r.get('candidate');b=r.get('baseline');slots=r.get('slots');identity=r.get('identity')
    if r.get('protocol')!=m.VERSION or r.get('origin')!='local hardware procedure' or r.get('mode') not in ('spec','swap') or r.get('complete') is not True or r.get('installed') is not False or type(slots)is not int or not 1<=slots<10240 or not isinstance(identity,dict):raise ValueError('Requires a completed local timing experiment')
    m.valid_variant(b);m.valid_variant(v);dec=m.decision(r.get('confirmation'),b,v,slots)
    if dec.get('accepted') is not True or r.get('decision')!=dec:raise ValueError('No verified paired win')
    # This validates report consistency, not hardware authenticity. Keep identity
    # hashes and numeric results only; never index arbitrary paths or prompts.
    sha=identity.get('exe_sha256')
    if not isinstance(sha,str) or len(sha)!=64 or any(c not in '0123456789abcdef' for c in sha):raise ValueError('Missing binary identity')
    size=identity.get('pack_size');mtime=identity.get('pack_mtime_ns');
    if type(size)is not int or size<=0 or type(mtime)is not int or mtime<=0:raise ValueError('Missing pack identity')
    source='max-report:sha256:'+hashlib.sha256(raw).hexdigest();title='Basalt local ABBA evidence / '+r['mode']
    body='Локальный отчёт, структурная проверка; подлинность аппаратного измерения не аттестована. Не является универсальной рекомендацией.\n'+json.dumps({'baseline':b,'candidate':v,'slots':slots,'median_reduction_percent':dec['median_reduction_percent'],'paired_reduction_percent':dec['paired_reduction_percent'],'binary_sha256':sha,'pack_bytes':size,'pack_mtime_ns':mtime},ensure_ascii=False,sort_keys=True)
    kb.ensure_seed(db);c=kb.connect_db(db)
    try:
        with c:
            c.execute('BEGIN IMMEDIATE');c.execute("DELETE FROM knowledge WHERE source=? AND kind='calibration'",(source,));c.execute('INSERT INTO knowledge(title,body,source,kind) VALUES(?,?,?,?)',(title,body,source,'calibration'))
    finally:c.close()
    return {'source':source,'indexed':True,'note':'Explicit import, structural check only. No raw prompts, no automatic profile activation.'}

def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('file',type=Path);a=p.parse_args(argv)
    try:print(json.dumps(publish(a.file),indent=2));return 0
    except (OSError,ValueError,TypeError,KeyError) as e:print('FAILED:',e);return 1
if __name__=='__main__':raise SystemExit(main())
