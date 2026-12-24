"""Offline HTML report. Reports native CPU rank timing only, never GPU inference."""
from html import escape
import statistics,math,json,argparse
from pathlib import Path
MODES=('Стабильный кеш','Часть слоёв меняется','Активная перестройка','Равные оценки','Только once-fill','Нет кандидатов','Чередование каждого вызова','Длинные стабильные / активные фазы')
def render(reports):
    sections=[]
    for r in reports:
        name=escape(str(r.get('compiler','—')));san=bool(r.get('sanitizer'));data=r.get('result',{})
        if r.get('complete') is not True or data.get('pass') is not True:
            sections.append(f'<section><h2>{name}</h2><p>Проверка не завершена: {escape(str(r.get("error","—")))}</p></section>');continue
        rows=[]
        for item in data.get('rows',[]):
            mode=item['mode'];a=statistics.median(item['reference_us']);b=statistics.median(item['candidate_us'])
            if not (math.isfinite(a) and math.isfinite(b) and a>0 and b>0):continue
            delta=(b/a-1)*100;scale=max(a,b);label=MODES[mode] if 0<=mode<len(MODES) else str(mode)
            rows.append(f'<tr><th scope="row">{escape(label)}</th><td><span class="bar"><i style="width:{a/scale*100:.3f}%"></i></span>{a:.2f}</td><td><span class="bar candidate"><i style="width:{b/scale*100:.3f}%"></i></span>{b:.2f}</td><td class="{"gain" if delta<0 else "loss"}">{delta:+.2f}%</td></tr>')
        sections.append(f'<section><header><h2>{name}{" / ASan + UBSan" if san else ""}</h2><p>{int(data.get("comparisons",0)):,} сравнений · ordered parity PASS</p></header><div class="scroll"><table><thead><tr><th>Сценарий</th><th>Basalt, мкс</th><th>MAX, мкс</th><th>Δ времени</th></tr></thead><tbody>{"".join(rows)}</tbody></table></div></section>')
    return '''<!doctype html><html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>MAX 6.3 / Global Rank Lab</title><style>:root{color-scheme:dark;--bg:#101619;--card:#1b2529;--line:#36484e;--text:#e9f0f2;--muted:#a9b8bf;--gain:#91d6ad;--loss:#f0a29b}*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--text);font:15px/1.55 system-ui,Segoe UI,sans-serif}main{max-width:1120px;margin:auto;padding:38px 24px 60px}.label{letter-spacing:.13em;color:var(--gain);font-size:11px;font-weight:700}h1{font-size:clamp(28px,5vw,46px);letter-spacing:-.04em;line-height:1.13;margin:10px 0}h2{font-size:20px;margin:0}p{color:var(--muted);margin:7px 0}section{margin-top:16px;background:var(--card);border:1px solid var(--line);border-radius:12px;padding:20px}section header{margin-bottom:13px}.scroll{overflow-x:auto}table{width:100%;border-collapse:collapse;min-width:560px}th,td{text-align:left;padding:10px;border-bottom:1px solid var(--line);font-size:13px}thead th{color:var(--muted);font-size:12px}tbody th{font-weight:500}.bar{height:5px;width:100%;max-width:150px;display:block;background:#2e3b41;margin-bottom:4px;border-radius:4px;overflow:hidden}.bar i{display:block;height:100%;background:#889ba4}.candidate i{background:#75b699}.gain{color:var(--gain)}.loss{color:var(--loss)}.notice{border-left:3px solid #91a6b0;padding:12px 14px;background:#1a2226;margin:22px 0;overflow-wrap:anywhere}footer{margin-top:24px;color:var(--muted);font-size:12px}@media(max-width:600px){main{padding:22px 12px}section{padding:12px}th,td{padding:8px}}</style></head><body><main><div class="label">QWEN MAX ULTRA / 6.3 · ENGINEERING LAB</div><h1>Глобальное ранжирование экспертов</h1><p>Исходный Basalt v0.11.0 / SwapRanker::across · C++20</p><div class="notice"><strong>Исследовательский результат, не ускорение Qwen.</strong><p>Синтетические снимки маршрутизации, 40×256, 8 пар замеров. Отрицательная Δ означает меньше времени. Патч не активируется автоматически; регрессии показываются наравне с выигрышами.</p></div>'''+''.join(sections)+'''<footer>Оригинальный заголовок сверяется с Git blob. Санитайзеры предназначены для проверки корректности, а не для оценки производительности. CUDA, Windows, MSVC и физическая RTX 5060 не проверены.</footer></main></body></html>'''
def main():
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('reports',nargs='+',type=Path);p.add_argument('--out',required=True,type=Path);a=p.parse_args();a.out.write_text(render([json.loads(f.read_text()) for f in a.reports]),encoding='utf-8')
if __name__=='__main__':main()
