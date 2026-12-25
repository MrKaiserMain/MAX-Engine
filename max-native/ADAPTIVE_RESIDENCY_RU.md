# MAX Adaptive Residency Replay

Экспериментальная лаборатория, не изменение runtime. В отличие от прежнего
статического Cache Lab и одношагового Prefetch Lab здесь исследуется
динамическая смена состава резидентного кеша при неизменном количестве
слотов в каждом слое. Учитываются размеры payload из experts.layout.

Алгоритм оценивает частоту использования с затуханием, сравнивает
ранжирование по количеству и по байтам, требует ожидаемой окупаемости
перемещения и ограничивает копирование десятью процентами ранее
наблюдавшегося статического cold payload. Смена состава происходит
только после обработки полного окна (8, 32 или 128 строк), максимум
одна или две замены за окно на слой. Каждая замена оплачивается отдельно.
Выбор из 13 конфигураций делается на одном обучающем дампе и замораживается
для 2–4 независимых проверочных дампов. Требуется минимум 5% снижения
суммарного proxy на каждом. Нулевой baseline не считается улучшением.

Из корня репозитория:

    python max-native/residency_replay.py --demo --out synthetic.json

Реальные дампы: используйте существующий Cache Lab / cache_ab.py с
--dump-routing, один и тот же pack, профиль, размещение и полный охват
слоёв. Не смешивайте прогоны или модели. Нужно не менее 512 строк на слой.

    python max-native/residency_replay.py --train train.bin --holdout test1.bin --holdout test2.bin --profile baseline.prof --pack model.basalt --slots 640 --out report.json

640 — пример, подставьте измеренное число слотов. Результат — новый
JSON-файл, существующие файлы не перезаписываются. Полный хеш весов не
вычисляется, routing dump не содержит идентичности модели. Сопоставление
реальных входов и независимость задач остаются обязанностью экспериментатора.

Cold payload + promotion payload — условная метрика, не физический PCIe
трафик, не измерение задержки или t/s: CPU может обслуживать miss без DMA,
перемещения требуют синхронизации, а slot capacity предполагается равной
максимальному размеру эксперта слоя. Слои моделируются независимо, без
общего планировщика шины. Не сравнение с действующим адаптивным Basalt.
Не генерирует активный профиль, не запускает GPU, не меняет модель.

Синтетический контроль 40 x 256 x 8, 512 строк на слой показывает, что
байтовая политика может выигрывать при локальности, но проигрывает
на равномерном распределении. Общий gate остаётся отрицательным.
Не применять политику до проверки реальных трасс и аппаратного ABBA.

## Guarded mode — second iteration

    python max-native/residency_replay.py --demo --guarded --out guarded.json

Optional mode, default remains the original replay. Require evidence in two
completed windows before promoting an expert. Reserve the cost of restoring
all evicted original experts and one worst-case subsequent row. Charge
restorations explicitly; restore the initial placement if the next unknown
row could violate the budget. The modeled cumulative payload per layer is
bounded to 101% of the static baseline at every row; copy plus reserved
rollback cost remains at most 10% of the baseline. This follows from
unique expert IDs in each validated row and the fixed-slot replay assumptions.
It is not a bound on physical latency, PCIe traffic, SSD I/O or GPU speed.

Local checks: 17/17 unit tests, including 120 randomized phase-change
replays. Synthetic held-out reductions (positive = less modeled payload):
62.935%, 62.706%, 0.062%, 0%. The uniform test triggers three restorations.
The original all-holdout 5% improvement gate still fails; no active policy
is exported or enabled. The bound is relative to static placement, not
Basalt's adaptive runtime. No GPU validation performed.
