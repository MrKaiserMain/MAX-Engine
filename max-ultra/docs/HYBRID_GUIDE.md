# Hybrid Lab 5.6: вычисления одновременно, а не просто offload

Цель — найти режим с меньшим полным временем решения, не просто большей загрузкой GPU/CPU. GPU исполняет горячие эксперты, CPU — часть экспертов из RAM, SSD — выборочные PLE-строки и холодные отображённые данные. CPU prefill share не является долей всех вычислений и не отключает CPU decode. SSD и RAM не выполняют математику. На 16 ГБ RAM ускорение не гарантируется.

## Запуск
1. Установите Basalt STQ 2.00 через START_MAX.bat и пройдите первый тест. Стабильный штатный профиль обязателен для сравнения.
2. Остановите модель. Не запускайте другие GPU/CPU/дисковые задачи, включая второй движок. Оставьте файл подкачки Windows включённым. Не меняйте power limit или настройки памяти между прогонами.
3. Запустите HYBRID_LAB.bat (до 8 screening, до 4 confirmation) либо HYBRID_FULL.bat (до 14 + 4). Каждый запуск перезагружает движок. Это долго; Ctrl+C останавливает текущую калибровку. Отчёт сохраняется после каждого кандидата.
4. Если получен подтверждённый выигрыш, HYBRID_START.bat. Если нет — сохраните прежний профиль. Кнопки в графическом лаунчере доступны после установки Basalt и остановки двигателя. Откат — app/BASALT_SAFE.bat при остановленном сервере. Новая калибровка не меняет engine-selected.txt.
5. Проверьте Deep Benchmark и реальные задачи OpenCode. При проблеме вернитесь к штатному профилю. Длинный контекст и разные MTP/DFlash-параметры оптимизируются отдельно, не одновременно с этой лабораторией.

## Алгоритм
- Reference: Basalt safe, INT8 KV, 8192, MTP4, один слот, vision off, PLE direct, expert-cache auto, RAM reserve 3072 MiB, VRAM reserve 700 MiB.
- Memory: reference, resident-budget 4/6 GiB, mmap + resident CPU experts 4 GiB; full добавляет 8 GiB и plain mmap. Бюджет — предел экспертов, не всей RAM.
- Compute: на лучшем измеренном кандидате prefill-cpu-share 0/0.3; full добавляет 0.6 + 4/6 workers. Штатный CPU share 0.6, если отсутствует. У Ryzen 5600 6 физических ядер; больше workers не обязательно лучше.
- I/O: на новом лучшем кандидате PLE inflight 128 или 64 + row cache 262144. Full также проверяет 32 adapt-swaps и 1024 MiB VRAM reserve. Штатные 256 inflight и 1048576 cache rows по документации Basalt.
- Каждый профиль сначала проверяет штатный `basalt config check`. Нет lossy flags, NVFP4 KV или relaxed drafting. Отказ/ошибка — непригодный кандидат, при критическом давлении памяти прекращается перебор. Если reference не проходит, результат ускорения не вычисляется.
- 4 контрольных задачи, принудительный tool call, 3 рабочих задачи, 4 связанные реплики, новый префилл с 160 различными строками, полный tool roundtrip с меняющимся контрольным значением. Сравнение по сумме времени 3+4+1+1 рабочих эпизодов; проверки качества обязательны. Требуется >=2048 MiB доступной RAM по выборкам; watchdog останавливает после двух критических измерений. Пиковое потребление может быть пропущено.
- Лучший screening-кандидат сравнивается с reference в порядке A B B A. Обе соседние пары и отношение медиан должны показать сокращение wall time >=5%. Это защитный порог, не статистический доверительный интервал. Равный результат предпочитает профиль с меньшим числом overrides. Не глобальный поиск всех комбинаций. OS file cache не сбрасывается, результаты warm-ish.
- Только принятый результат записывается в отдельный config/hybrid-winner.json. Проверяются SHA-256 исполняемого файла, размер/mtime pack, название GPU/драйвер, размер RAM/VRAM, идентификатор CPU и логические ядра. При изменении окружения повторите калибровку. Полный hash pack не пересчитывается перед каждым стартом; первоначальный installer проверяет его.
- Реальный запуск использует ту же начальную политику, что и ABBA. Штатная адаптация движка остаётся, но внешний learned placement не подменяет измеренный профиль.

## Телеметрия и ограничения
`reports/hybrid-*/`: конфигурация каждого запуска, лог, samples CSV/JSON, необработанный upstream /metrics при доступности, summary. CPU busy — системный показатель, GPU utilization — nvidia-smi, root_process_logical_read_bytes — счётчик I/O корневого процесса (на Windows включает не только диск), не физический SSD bandwidth и не все дочерние процессы. Пропущенные измерения не заменяются нулём. TTFT и wall time не тождественны pure prefill/decode. Панель Workspace показывает только исторический принятый результат, не текущую скорость; native benchmark и реальная модель остаются обязательными для аппаратной проверки. Данные не отправляются наружу. Логи могут содержать локальные пути, не публикуйте без проверки.

## Проверенные upstream источники
- https://github.com/jesdga95/basalt/blob/v0.11.0/docs/configuration/index.md — поля resident-budget-gib, mmap-experts, resident-cpu-experts, prefill-cpu-share, pool-workers, ple-inflight, ple-row-cache, adapt-swaps.
- https://github.com/jesdga95/basalt/blob/v0.11.0/docs/configuration/diagnostics.md — native basalt-bench --hardware, --decode-timing, ABBA и limitations. При доступном native basalt-bench можно отдельно запустить `runtime/Basalt/bin/basalt-bench.exe --hardware` из каталога runtime/Basalt при остановленном двигателе; не требуется для Hybrid Lab.
- https://github.com/simplexai-labs/PolyStrata/blob/v0.2.20-poly.16/docs/models/qwen4.md — отдельные warm pin, overlap, expert profile и mapped RAM стратегии; не копировать флаги между движками.
- https://arxiv.org/abs/2402.07033 — Fiddler, CPU/GPU orchestration.
- https://arxiv.org/abs/2504.05897 — HybriMoE.
- https://arxiv.org/abs/2411.01433 — HOBBIT, mixed-precision tiering. Новый low-precision runtime не реализован.
