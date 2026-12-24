"""Compare distinct Basalt builds on exactly the same synthetic workload, ABBA.
Requires the installed model and GPU. No auto activation; no raw prompts shared.
"""
from pathlib import Path
import argparse,hashlib,json,secrets,statistics,time,sys,math,subprocess
import mission_lab as m
import placement_log as pl
import text_parity as tp
from ultra_engine import hash_file
from html import escape
VERSION='native-duel-1'

def decision(rows,hashes,slots,text_parity=False):
    if not isinstance(rows,list) or len(rows)!=4 or not all(isinstance(r,dict) for r in rows) or [r.get('arm') for r in rows]!=list('ABBA'):
        return {'accepted':False,'reason':'Incomplete ABBA'}
    if not isinstance(hashes,dict) or set(hashes)!= {'A','B'} or not all(isinstance(x,str) and len(x)==64 and all(c in '0123456789abcdef' for c in x) for x in hashes.values()) or hashes.get('A')==hashes.get('B') or any(r.get('exe_sha256')!=hashes.get(r['arm']) for r in rows):return {'accepted':False,'reason':'Binary identity gate failed'}
    if not pl.compatible([r.get('placement') for r in rows],slots):return {'accepted':False,'reason':'Startup allocation gate failed; inspect placement logs'}
    if text_parity:
        parity=tp.compare([r.get('diagnostics') for r in rows])
        if parity['passed'] is not True:return {'accepted':False,'reason':parity['reason'],'text_parity':parity}
    vals=[m.score(r,slots) for r in rows]
    if any(v is None for v in vals):return {'accepted':False,'reason':'Quality, exact coverage, memory or slot gate failed'}
    a,b,c,d=vals;g=[1-b/a,1-c/d,1-statistics.median([b,c])/statistics.median([a,d])]
    return {'accepted':min(g)>=.05,'reason':'Paired >=5% reduction on this suite' if min(g)>=.05 else 'Gain below paired 5% threshold','paired_reduction_percent':[round(x*100,3) for x in g[:2]],'median_reduction_percent':round(g[2]*100,3),'baseline_seconds':[a,d],'candidate_seconds':[b,c]}

def run(baseline,candidate,pack,slots,out,port=8080,runner=m.lab.run_candidate,check=None,delay=3,origin='local hardware procedure',text_parity=False):
    exe={'A':Path(baseline).resolve(),'B':Path(candidate).resolve()};pack=Path(pack).resolve();out=Path(out).resolve()
    config=m.cfg(pack,slots,m.BASE,port);hashes={k:hash_file(v) for k,v in exe.items()}
    if hashes['A']==hashes['B']:raise ValueError('Two distinct binary hashes required')
    if check is None:check=lambda:m.lab.preflight(m.lab.snapshot())
    hw=m.lab.snapshot();ident={k:m.hybrid.identity(pack,v,hw) for k,v in exe.items()}
    out.mkdir(parents=True,exist_ok=False)
    nonce=secrets.token_hex(8);report={'protocol':VERSION,'origin':origin,'text_parity_required':bool(text_parity),'complete':False,'installed':False,'slots':slots,'hashes':hashes,'identity':ident,'fixture_nonce_sha256':hashlib.sha256(nonce.encode()).hexdigest(),'config_sha256':hashlib.sha256(json.dumps(config,sort_keys=True).encode()).hexdigest(),'rows':[],'decision':None,'note':'Same fixed pack, config and synthetic challenge in every arm. Rounded startup allocation parity, not exact allocator bytes. No GPU/KLD equivalence claim or auto activation. Same compiler, source revision and flags are a separate user responsibility.'}
    def save():m.lab.atomic_json(out/'summary.json',report)
    save()
    try:
        for i,k in enumerate('ABBA'):
            issues=check()
            if issues:raise RuntimeError('; '.join(issues))
            if any(m.hybrid.identity(pack,v,m.lab.snapshot())!=ident[key] for key,v in exe.items()):raise RuntimeError('Binary, pack or hardware identity changed')
            d=out/f'{i+1}-{k}';d.mkdir();print('Native ABBA',i+1,k,flush=True)
            row=runner(exe[k],pack,'auto',port,d,agent=True,config_override=config,extra_workloads=m.hybrid.EXTRA,launch_env=m.clean_env(),fixture_nonce=nonce,after_workload=tp.capture if text_parity else None)
            if any(m.hybrid.identity(pack,v,m.lab.snapshot())!=ident[key] for key,v in exe.items()):raise RuntimeError('Identity changed during run')
            log=d/'auto.log';row.update(arm=k,exe_sha256=hashes[k],observed_slots=m.cache.observed_slots(log),placement=pl.analyze(log));row['score_seconds']=m.score(row,slots);report['rows'].append(row);save()
            if row['score_seconds'] is None:raise RuntimeError('Quality, memory, or slot gate failed; see report')
            if delay:time.sleep(delay)
        report['decision']=decision(report['rows'],hashes,slots,text_parity);
        if text_parity:report['text_parity']=tp.compare([r.get('diagnostics') for r in report['rows']]);
        report['complete']=True
    except (Exception,KeyboardInterrupt) as e:report['error']=str(e) or type(e).__name__
    finally:save()
    return report

def render(r):
    def esc(s):return escape(str(s),quote=True)
    def num(x):return f'{x:.2f}' if type(x) in (float,int) and math.isfinite(x) else '—'
    d=r.get('decision') or {}; rows=[]
    parity=r.get('text_parity') or {}; parity_label=('PASS' if parity.get('passed') is True else 'FAIL / неполный тест') if r.get('text_parity_required') else 'Не запрошено'
    parity_section=f'<section><h2>Проверка видимого текста: {esc(parity_label)}</h2><p>{esc(parity.get("reason","Не является проверкой logits или KLD."))}</p><p>Несовпадения: {esc(", ".join(parity.get("mismatches",[])) or "—")}</p></section>'
    for i,x in enumerate(r.get('rows',[]),1):
        p=x.get('placement',{}).get('records',{});rows.append(f'<tr><td>{i} / {esc(x.get("arm"))}</td><td>{num(x.get("score_seconds"))}</td><td>{esc(x.get("observed_slots"))}</td><td>{num(p.get("cache_gib"))}</td><td>{num(p.get("ram_gib"))}</td><td>{num(p.get("ssd_gib"))}</td></tr>')
    return '''<!doctype html><html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>MAX 6.3 · Native Duel</title><style>:root{color-scheme:dark;--bg:#111417;--card:#1b2228;--line:#35434b;--fg:#e8eef0;--muted:#a3b2bb;--accent:#8bd5b3}*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);font:15px/1.6 system-ui,Segoe UI,sans-serif}main{max-width:1080px;margin:auto;padding:36px 22px 60px}header{border-bottom:1px solid var(--line);padding-bottom:20px;margin-bottom:22px}.eyebrow{font-size:11px;color:var(--accent);letter-spacing:.16em;font-weight:700}h1{font-size:clamp(28px,5vw,46px);letter-spacing:-.04em;margin:8px 0;line-height:1.15}p{color:var(--muted);margin:8px 0 0}.grid{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:12px}.metric,section{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:18px}.metric span{display:block;color:var(--muted);font-size:12px}.metric strong{display:block;font-size:23px;margin-top:8px;overflow-wrap:anywhere}section{margin-top:16px}h2{font-size:18px;margin:0}table{border-collapse:collapse;width:100%;min-width:620px;margin-top:12px}th,td{text-align:left;padding:11px;border-bottom:1px solid var(--line);font-size:13px}th{color:var(--muted);font-size:11px}.scroll{overflow-x:auto}.note{border-left:3px solid #6f8791;padding-left:12px;margin:20px 0;overflow-wrap:anywhere}footer{margin-top:26px;font-size:12px;color:var(--muted)}@media(max-width:670px){main{padding:20px 12px}.grid{grid-template-columns:1fr}.metric,section{padding:14px}.metric strong{font-size:21px}}</style></head><body><main>'''+f'<header><div class="eyebrow">QWEN MAX ULTRA / 6.3 · NATIVE DUEL</div><h1>Сравнение двух сборок Basalt</h1><p>{esc(r.get("origin","unknown"))} · ABBA · {esc(r.get("protocol",VERSION))}</p></header><div class="grid"><div class="metric"><span>Статус</span><strong>{"Порог пройден" if r.get("complete") is True and d.get("accepted") is True else "Без активации"}</strong></div><div class="metric"><span>Слоты GPU</span><strong>{esc(r.get("slots","—"))}</strong></div><div class="metric"><span>Медианное снижение времени, %</span><strong>{num(d.get("median_reduction_percent"))}</strong></div></div><p class="note">{esc(d.get("reason") or r.get("error") or "Нет решения")}. Рабочий движок не изменён.</p><section><h2>Четыре независимых запуска</h2><p>Секунды выполнения одинаковых задач; размещение по startup log. Округление GiB не означает равенства физических аллокаций.</p><div class="scroll"><table><thead><tr><th>Запуск</th><th>Время, с</th><th>Слоты</th><th>Cache GiB</th><th>RAM GiB</th><th>SSD GiB</th></tr></thead><tbody>{"".join(rows)}</tbody></table></div></section>{parity_section}<footer>{esc(r.get("note",""))}</footer></main></body></html>'

def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--baseline',required=True,type=Path);p.add_argument('--candidate',required=True,type=Path);p.add_argument('--pack',required=True,type=Path);p.add_argument('--slots',required=True,type=int);p.add_argument('--out',required=True,type=Path);p.add_argument('--text-parity',action='store_true');a=p.parse_args(argv)
    try:
        a.baseline,pack=m.cache.check_engine(a.baseline,a.pack);a.candidate,_=m.cache.check_engine(a.candidate,pack);r=run(a.baseline,a.candidate,pack,a.slots,a.out,text_parity=a.text_parity);(a.out/'report.html').write_text(render(r),encoding='utf-8');print(json.dumps(r.get('decision') or {'error':r.get('error')},indent=2));return 0 if r['complete'] else 1
    except (OSError,ValueError,RuntimeError,subprocess.SubprocessError) as e:print('FAILED:',e);return 1
if __name__=='__main__':raise SystemExit(main())
