"""One entry point; no change to default engine or installed model."""
from pathlib import Path
from datetime import datetime
import json,sys,webbrowser
import mission_lab as m
import staging_lab as st
import build_candidate as build
import experience_memory as em
import mission_report
from cache_console import ask_path,optional_pack,slots_prompt
from max_paths import REPORTS,BASALT

def out(tag):return REPORTS/('engineering-'+tag+'-'+datetime.now().strftime('%Y%m%d-%H%M%S-%f'))
def main():
    print('''\nMAX ULTRA 6.3 / ENGINEERING LAB
Обычный Basalt и настройки не изменяются. Для тестов останови MAX и модель.
 1  — Профилирование реального Basalt (decode, waits, draft, trace)
 2  — MTP/dMTP: короткая калибровка + ABBA
 3  — MTP/dMTP/DFlash2: полный перебор + ABBA
 4  — Проверка жизненного цикла staging на CPU (C++17)
 5  — CUDA SM120: pinned DMA + Events (нужен nvcc)
 6  — CUDA SM120: экспериментальное weighted expert reduction
 7  — Подготовить отдельный исходный checkout с MAX swap patch
 8  — A/B byte-cap на отдельно собранном Basalt
 9  — Добавить подтверждённый локальный отчёт в базу знаний
 10 — Разобрать имеющийся draft.log
 11 — AVX2 микробенчмарки с Zen 3 tune
 12 — Нативный ранжировщик: исходник vs MAX (C++20)
 13 — Подготовить отдельный checkout с rank patch
 14 — Сравнить две сборки Basalt (ABBA)
 15 — Разобрать размещение экспертов по engine.log
 16 — Подготовить отдельный контрольный checkout (без патчей)
 17 — Глобальное ранжирование: C++20 microbenchmark
 18 — Подготовить отдельный checkout с global-rank patch
 19 — Native Duel с обязательным совпадением видимого текста
 0  — Выход
P0/P1: только реальные аппаратные испытания могут подтвердить ускорение.''')
    mode=input('Выбор [1]: ').strip() or '1'
    try:
        if mode=='0':return 0
        if mode in ('1','2','3','8'):
            exe=ask_path('Исполняемый файл Basalt',None if mode=='8' else BASALT/'bin'/'basalt.exe');pack=ask_path('STQ pack',optional_pack());slots=slots_prompt();d=out('profile' if mode=='1' else 'swap' if mode=='8' else 'spec');exe,pack=m.cache.check_engine(exe,pack);r=m.experiment(exe,pack,slots,d,'profile' if mode=='1' else 'swap' if mode=='8' else 'spec',full=mode=='3');mission_report.write(r,d/'report.html');webbrowser.open((d/'report.html').as_uri());print('Отчёт:',d);return 0 if r['complete'] else 1
        if mode in ('4','5','6'):
            d=out('native');r=st.run(d,cuda=mode=='5',reduce=mode=='6');print(json.dumps(r,indent=2));print('Отчёт:',d);return 0 if r['complete'] else 1
        if mode in ('7','13','16','18'):
            checkout=ask_path('Локальный исходный Git checkout Basalt v0.11.0');d=out('source');print('Подготавливает копию; установленный движок не меняется. Сборка требует MSVC/CUDA Toolkit.');r=build.prepare(checkout,d,kind={'7':'swap','13':'rank','16':'stock','18':'rank-global'}[mode]);print(json.dumps(r,indent=2));print('Папка:',d);return 0 if r['complete'] else 1
        if mode=='9':print(json.dumps(em.publish(ask_path('summary.json подтверждённого A/B')),indent=2));return 0
        if mode=='10':print(json.dumps(m.draft_summary(ask_path('draft.log')),indent=2));return 0
        if mode=='11':
            import subprocess
            return subprocess.call([sys.executable,str(Path(__file__).with_name('native_lab.py')),'--zen3','--out',str(out('zen3'))])
        if mode=='12':
            import rank_lab
            d=out('rank');r=rank_lab.run(d);print(json.dumps(r,indent=2));print('Отчёт:',d);return 0 if r['complete'] else 1
        if mode in ('14','19'):
            import native_duel as nd
            a=ask_path('Контрольный Basalt',BASALT/'bin'/'basalt.exe');b=ask_path('Экспериментальный Basalt');p=ask_path('STQ pack',optional_pack());slots=slots_prompt();d=out('duel')
            a,p=m.cache.check_engine(a,p);b,_=m.cache.check_engine(b,p);r=nd.run(a,b,p,slots,d,text_parity=mode=='19');(d/'report.html').write_text(nd.render(r),encoding='utf-8');webbrowser.open((d/'report.html').as_uri());print('Отчёт:',d);return 0 if r['complete'] else 1
        if mode=='17':
            import rank_global_lab,rank_global_report
            d=out('rank-global');r=rank_global_lab.run(d);(d/'report.html').write_text(rank_global_report.render([r]),encoding='utf-8');webbrowser.open((d/'report.html').as_uri());print('Отчёт:',d);return 0 if r['complete'] else 1
        if mode=='15':
            import placement_log
            print(json.dumps(placement_log.analyze(ask_path('Один свежий engine.log')),indent=2));return 0
        raise ValueError('Неизвестный пункт')
    except (OSError,ValueError,RuntimeError,KeyError,KeyboardInterrupt) as e:print('ОСТАНОВЛЕНО:',e);return 1
if __name__=='__main__':raise SystemExit(main())
