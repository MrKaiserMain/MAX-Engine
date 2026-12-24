"""Guided local Cache Lab. No new dependencies, no changes to installed model."""
from pathlib import Path
from datetime import datetime
import json
import sys
import webbrowser
import cache_planner as p
import cache_ab as ab
import prefetch_lab as pf
import prefetch_native_lab as pn
import byte_prefetch as bp
import byte_native_lab as bn
from pack_layout import inspect_pack
from max_paths import BASALT,BASALT_MODELS,CONFIG,REPORTS,LOGS
from ultra_engine import PACKS

def newdir(tag):return REPORTS/('cache-'+tag+'-'+datetime.now().strftime('%Y%m%d-%H%M%S-%f'))
def ask_path(label,default=None):
    s=input(label+(f' [Enter: {default}]' if default else '')+': ').strip().strip('"')
    if not s and default is None:raise ValueError('Путь не указан')
    return Path(s or default).resolve()
def pack_path():
    s=json.loads((CONFIG/'basalt-selected.json').read_text(encoding='utf-8-sig'))
    return BASALT_MODELS/PACKS[s['quant']][0]
def optional_pack():
    try:return pack_path()
    except (OSError,ValueError,KeyError):return None
def slots_prompt():
    for log in sorted(LOGS.glob('*/engine.log'),key=lambda x:x.stat().st_mtime,reverse=True)[:5]:
        n=ab.observed_slots(log)
        if n:print(f'В журнале {log.parent.name} найдено {n} слотов. Проверь, что это тот же квант и контекст.');break
    s=int(input('Введи подтверждённое число слотов из журнала Basalt (не объём ГБ): '))
    if not 1<=s<10240:raise ValueError('Недопустимый размер кеша')
    return s

def open_report(out):
    print('Отчёт:',out)
    if (out/'report.html').is_file():webbrowser.open((out/'report.html').resolve().as_uri())
def main():
    print('\nMAX ULTRA 6.0 / EXPERT CACHE LAB\n1 — Демо алгоритма (CPU, без Qwen)\n2 — Собрать 3 трассы из token-ID fixtures Basalt и построить профиль\n3 — Построить профиль из имеющихся дампов\n4 — Аппаратный A/B профиля (4 запуска; модель остановлена)\n5 — Prefetch: искусственная демонстрация\n6 — Prefetch: анализ трёх независимых дампов\n7 — Prefetch: C++ микробенчмарк (нужен компилятор)\n8 — Byte Lab: демо с неодинаковыми экспертами\n9 — Byte Lab: анализ установленной модели и трёх дампов\n10 — Byte Lab: нативный C++ контроллер (нужен компилятор)\n11 — Инспекция размеров экспертов в .basalt (без загрузки модели)\n0 — Выход\nНи один режим не заменяет действующую конфигурацию.')
    mode=input('Выбор [1]: ').strip() or '1';exe=BASALT/'bin'/'basalt.exe';base=BASALT/'data'/'profiles'/'qwen4exp-40x256.prof'
    try:
        if mode=='0':return 0
        if mode=='1':
            out=newdir('demo');rc=p.main(['demo','--out',str(out)]);open_report(out);return rc
        if mode in ('2','3'):
            slots=slots_prompt();base=ask_path('Исходный .prof',base);out=newdir('plan')
            if mode=='2':
                pack=pack_path();p.read_profile(base,*p.QWEN[:2]);root=newdir('capture');root.mkdir(parents=True,exist_ok=False);paths=[]
                for name in ('conv','struct','prose'):
                    ids=ask_path('Независимый token-ID файл '+name,BASALT/'data'/'bench'/(name+'.ids'))
                    if not ids.is_file():raise ValueError('Нет fixture. Укажи подходящий файл токенов или используй готовые дампы в пункте 3.')
                    paths.append(ids)
                if len({ab.hash_file(x) for x in paths})!=3:raise ValueError('Нужны три разных набора токенов')
                for i,ids in enumerate(paths):
                    print('Capture',i+1,'/ 3',flush=True);d=root/str(i+1);r=ab.capture(exe,pack,ids,base,slots,d)
                    if not r['complete']:raise RuntimeError('Сбор трассы остановлен: '+str(d/'capture.json'))
                train=root/'1'/'routing.bin';hold=[root/str(i)/'routing.bin' for i in (2,3)]
            else:
                train=ask_path('Обучающий dump');hold=[ask_path('Отдельный контрольный dump')];extra=input('Второй контрольный dump (Enter — пропуск): ').strip().strip('"')
                if extra:hold.append(Path(extra).resolve())
            args=['plan','--train',str(train),'--baseline',str(base),'--slots',str(slots),'--out',str(out)]
            for h in hold:args+=['--holdout',str(h)]
            rc=p.main(args);open_report(out);return rc
        if mode=='5':
            out=newdir('prefetch-demo');rc=pf.main(['demo','--out',str(out)]);open_report(out);return rc
        if mode=='6':
            slots=slots_prompt();base=ask_path('Исходный .prof',base);train=ask_path('Обучающий dump');holds=[ask_path('Контрольный dump 1'),ask_path('Контрольный dump 2')];out=newdir('prefetch')
            args=['analyze','--train',str(train),'--baseline',str(base),'--slots',str(slots),'--out',str(out)]
            for h in holds:args+=['--holdout',str(h)]
            rc=pf.main(args);open_report(out);return rc
        if mode=='7':return pn.main(['--out',str(newdir('prefetch-native'))])
        if mode=='8':
            out=newdir('byte-demo');rc=bp.main(['demo','--out',str(out)]);open_report(out);return rc
        if mode=='9':
            print('Это офлайн-модель. GB/s, задержка и свободное окно должны быть введены отдельно; они не измеряются автоматически.')
            pack=ask_path('Файл модели .basalt',optional_pack());slots=slots_prompt();base=ask_path('Исходный .prof',base);train=ask_path('Обучающий dump');holds=[ask_path('Контрольный dump 1'),ask_path('Контрольный dump 2')];out=newdir('byte-plan')
            link=input('Предполагаемая полезная пропускная способность, GB/s [10]: ').strip() or '10'
            launch=input('Предполагаемая задержка одной передачи, мкс [3]: ').strip() or '3'
            idle=input('Предполагаемое свободное окно канала на слой, мкс [180]: ').strip() or '180'
            stage=input('Дополнительный staging на слой, МиБ [2]: ').strip() or '2'
            args=['analyze','--pack',str(pack),'--train',str(train),'--baseline',str(base),'--slots',str(slots),'--out',str(out),'--link-gbps',link,'--launch-us',launch,'--idle-us',idle,'--stage-mib',stage]
            for h in holds:args+=['--holdout',str(h)]
            rc=bp.main(args);open_report(out);return rc
        if mode=='10':return bn.main(['--out',str(newdir('byte-native'))])
        if mode=='11':
            layout,meta=inspect_pack(ask_path('Файл модели .basalt',optional_pack()));out=newdir('pack-layout');out.mkdir(parents=True,exist_ok=False)
            result={**meta,'layer_slot_bytes':list(layout.slot_bytes),'sizes':layout.sizes,'min_blob_bytes':min(map(min,layout.sizes)),'max_blob_bytes':max(map(max,layout.sizes))}
            p.dump_json(out/'report.json',result);print(json.dumps({k:v for k,v in result.items() if k!='sizes'},indent=2));print('Отчёт:',out/'report.json');return 0
        if mode=='4':
            folder=ask_path('Папка отчёта, прошедшего proxy gate');out=newdir('ab');rc=ab.main(['ab','--pack',str(pack_path()),'--plan',str(folder),'--out',str(out)]);print('Отчёт:',out);return rc
        raise ValueError('Неизвестный пункт')
    except (OSError,ValueError,RuntimeError,KeyError,KeyboardInterrupt) as e:print('ОСТАНОВЛЕНО:',e);return 1
if __name__=='__main__':raise SystemExit(main())
