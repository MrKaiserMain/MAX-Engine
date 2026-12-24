# Engine Engineering Lab 5.7 — эксперименты с исходным кодом Basalt

**Статус:** экспериментальная ветка. Не готовая сборка модифицированного Basalt. Текущий `runtime/Basalt` и его модель не меняются. Для первого реального теста 5.3–5.6 продолжайте пользоваться текущей установкой. Не смешивайте результаты разных бинарников.

## Что реализовано

- `engine_lab/fwht_bench.cpp`: сравнение исходной AVX2 FWHT128 из Basalt v0.11.0, sign-XOR и развёрнутых стадий; побитовое сравнение 16 384 блоков по 128 float. Дополнительно сравнение STQ prep (FP16 scaling, FWHT, Q15, block scale) и finish. Крайние и субнормальные входы проверяются на parity, но не используются в замерах обычной производительности.
- `engine_lab/q15_bench.cpp`: исходные `prep_block_q` и `prep_block_q_split` и кандидаты с `vpermq`/`vpshufb`. 16 конфигураций 1–8 токенов, 512 сравнений блоков, 1 769 472 байта выходов на компилятор; независимый скалярный oracle проверяет все выходные элементы. В v0.11.0 split реально вызывается для NT=1; NT>1 здесь исследовательский тест, а не утверждение о реальном dispatch.
- `engine_lab/native_lab.py`: локальная компиляция AVX2-only (не AVX-512), замеры, JSON, проверка покрытия и кандидатный gate. Не устанавливает или обновляет Basalt. Компилятор уже должен быть доступен.
- `engine_lab/stq_q15_split.patch`: кандидат меняет **только** `prep_block_q_split` в `src/kernels/cpu/stq_pair_avx2.cpp`. Целочисленная перестановка сохраняет layout, веса, квант, активации. Non-split исключён из патча из-за нестабильных/отрицательных замеров Clang.
- `engine_lab/make_patch.py`: проверяет точный Git blob `0f869df1890372b4859ce80271d057ab2ee794e4` из v0.11.0, нормализует CRLF, требует уникальных контекстов и создаёт отдельный patch file. Исходник не изменяет, существующий файл не перезаписывает. Совпадение обоих якорей подтверждено на полученном через GitHub полном исходнике; `git apply --check` и apply проверены на fixture с точной функцией. Полный checkout не скачан, полный исходный движок не компилировался.

## Как запустить на Ryzen 5 5600

1. Остановите модель, OpenCode и тяжёлые программы. Лаборатория не требует весов, GPU или CUDA.
2. Если есть MSVC, откройте **x64 Native Tools Command Prompt for VS** и перейдите в папку `Qwen-MAX`. Если компилятора нет, установите официальные Visual Studio Build Tools с workload «Desktop development with C++»; это отдельная системная установка (MAX её не выполняет). Можно использовать доступный x64 g++/clang++ вместо MSVC. Требуется x86-64 с AVX2/FMA/F16C, как Ryzen 5600. Windows wrapper проверяет наличие AVX2 у ОС, а не все CPUID-флаги.
3. Выполните `ENGINE_LAB.bat`. Если MAX уже установил локальный Python, он будет использован. Иначе используется штатный Bootstrap MAX (может загрузить Python). При ручном запуске достаточно Python 3.10+: `python engine_lab/native_lab.py --compiler auto`.
4. Откройте свежий `reports/engine_lab/run-.../report.json`. Там компилятор, команды, сырые замеры, parity, результаты oracle и gate. Windows/MSVC в среде разработки не запускался. Не запускайте бенчмарк одновременно с инференсом. Linux результаты получены с закреплением одного логического CPU; Windows wrapper не закрепляет CPU.

Если `q15_eligible_for_engine_ab=false`, патч не стоит принимать на этом компьютере. Если `true`, это **только допуск к дальнейшему A/B всего движка**, не автоматическое обновление и не гарантия ускорения. `fwht_experimental_only` всегда true.

## Как собрать отдельный кандидат (для разработчика)

Используйте отдельный checkout официального Basalt, не папку установленного runtime. Нужны Git, C++ toolchain, CUDA Toolkit, требования upstream. Инструкция сборки: https://github.com/jesdga95/basalt/tree/v0.11.0 (README и инструкции релиза).

В командной строке из папки MAX с доступным Python:

```
git clone --branch v0.11.0 --depth 1 https://github.com/jesdga95/basalt.git runtime/Basalt-source-57
python engine_lab/make_patch.py runtime/Basalt-source-57 --out reports/q15-candidate.patch
```

Из каталога исходного репозитория запустите `git apply --check <абсолютный путь к reports/q15-candidate.patch>`, затем `git apply <тот же путь>` только при успехе. Сборку A (неизменённый исходник) и B (патч) выполняйте в разных каталогах с одинаковым компилятором и флагами. Используйте upstream `stq_pair1_parity` и CPU-тесты проекта. После CPU parity — официальный `basalt-bench` с одинаковой моделью, seed, параметрами, экспертным профилем, контекстом, power limit и свежими процессами в последовательности A/B/B/A. Смотрите ms/window, passes/s и t/s, prefill, совпадение вывода и quality suite. Не заменяйте штатный runtime до успешного A/B; перед сборкой сверяйте документацию тега.

## Результаты и отрицательные эксперименты

Измерены GCC 14.2.0 и Clang 17.0.0, виртуализированный Intel Xeon Platinum 8573C, Linux, AVX2/FMA/F16C, AVX-512 запрещён флагом компилятора. Без модели и GPU. Сравнение Q15 делалось чередующимися порядками AB/BA по 65 536 вызовов, 12 выборок; FWHT — 15 чередующихся троек и отдельные 12 пар для prep/finish. Сырые выборки в `engine_lab/evidence`; для чётного числа наблюдений медианы пересчитаны как среднее двух центральных исходных замеров, код использует то же определение.

- Q15 split: побитное совпадение и скалярный oracle без ошибок; локальный выигрыш в двух компиляторах. Патч только для этой операции.
- Q15 non-split: часть Clang замеров регрессирует. Не переносится в движок.
- FWHT unroll: у GCC значительный локальный эффект, но у Clang нестабильный; оставить в лаборатории. XOR также не принят: результаты зависят от рабочего набора и компилятора. Численная эквивалентность проверена на конечных тестовых входах, не является глобальным доказательством для NaN/Inf и всех режимов округления.
- Микробенчмарки не дают значения t/s Qwen. Изолированная Q15 prep может быть малой долей полного CPU expert matmul. Даже существенное относительное ускорение этой операции может дать пренебрежимо малое ускорение полного инференса. Нужны профиль настоящей генерации и полный A/B.

## Что важнее следующего микропатча

Реальная приоритизация: native `--profile`, `basalt-bench` и traces на твоей системе; per-layer экспертный cache, время CPU experts и GPU idle, SSD/PCIe stall, draft acceptance. Изученная работа по cache re-split (issue #1351) показывает 4–6% для другой модели Qwen3.8-Flash-Next и другого железа. Это кандидат на собственный алгоритм после получения реальных routing traces, не реализованное улучшение. Не включайте случайные флаги, не смешивайте данные с NVFP4/другим квантом, не отключайте файл подкачки/защиту Windows.

## Источники и лицензия

- https://github.com/jesdga95/basalt/blob/v0.11.0/src/kernels/cpu/stq_pair_avx2.cpp — исходник целевого примитива, blob выше.
- https://github.com/jesdga95/basalt/blob/v0.11.0/src/kernels/cpu/exl3_avx2.cpp — FWHT и STQ prep/finish, blob `0a734ac4bd0d8f03090ac6ec129b4ffbb90098b0`.
- https://github.com/jesdga95/basalt/pull/4293 — upstream STQ rows 2–8 токенов (не наш патч).
- https://github.com/jesdga95/basalt/pull/4302 — upstream EXL3 prefetch (не наш патч).
- https://github.com/jesdga95/basalt/pull/4306 — upstream SSD staging alignment (не наш патч).
- https://github.com/jesdga95/basalt/issues/1351 — layer cache re-split.
- https://github.com/jesdga95/basalt/blob/v0.11.0/docs/configuration/diagnostics.md — native diagnostics.
- https://github.com/jesdga95/basalt/blob/main/CONTRIBUTING.md — parity, quality, ABBA requirements.

Код Basalt под MIT; копии фрагментов и модификации сопровождаются `engine_lab/LICENSE.basalt`.
