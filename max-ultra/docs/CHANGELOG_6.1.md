# 6.1 — Evidence & Native Engineering

- Engineering Lab: аппаратное профилирование Basalt, draft-log и rolling trace, отдельные скоростные arms.
- Fixed-slot MTP/dMTP/DFlash2 screening + quality-gated ABBA; отдельный эксперимент byte-cap для патченного бинарника.
- C++17 staging ownership, byte admission, quarantine/drain; два standalone CUDA SM120 прототипа (не собраны в текущей среде).
- Opt-in source hook Basalt v0.11.0 и отдельный build workflow. Не заменяет runtime.
- Zen 3 tune для нативных тестов; неоднозначный Q15 результат, default unchanged.
- Опциональный bounded fuzzy search; явно импортируемые проверенные числовые отчёты; final synthesis в локальном agent loop.
- Единый лаунчер, offline HTML-отчёт, 16 новых unit-тестов. Никаких обещаний измеренного прироста скорости Qwen.
