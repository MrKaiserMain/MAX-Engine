# 6.2 Native Rank Engineering
- Добавлен исходный патч точного upstream `tier_rank.hpp` для пропуска заведомо бесполезных сортировок.
- Реальный C++20 reference/candidate microbenchmark, ordered parity, GCC/Clang и sanitizers.
- Изолированная подготовка stock/rank checkout с одинаковыми командами сборки.
- Native Duel ABBA двух бинарников с фиксированным общим workload nonce, проверкой identity, placement и quality gates.
- Числовой разбор startup logs и сравнение placement. Отдельный адаптивный HTML-отчёт.
- Без изменения штатных версий Basalt/PolyStrata и обычного процесса установки; без автоматической активации.
- Ограничения: полная сборка Basalt, CUDA, MSVC и аппаратный A/B не выполнены.
