# ULTRA 3.0 — Adaptive Memory

- Retains both engine adapters and previous BAT entry points.
- 14 Basalt memory and speculation profiles, 5-profile quick screening, reverse-order finalist confirmation.
- Physical RAM, Windows commit and dedicated VRAM diagnostics; pressure watchdog for owned calibration process; native config check before launches.
- Exact-answer screening, tool calling, SSE, per-run reports, no automatic NVFP4 selection.
- Last calibrated profile persisted for normal start; validation against exact pack path, file size, modification time and pinned engine version.
- Routing profile persistence during ordinary inference only.
- 49 skills, 39 MCP tools, 69 bundled FTS records, optional local measurement records; existing imported knowledge retained.
- Memory Lab result in responsive dashboard.
- Bounded request handoff eliminates observed intermittent HTTP 429 on sequential requests in repeated tests.

No new weights, no CUDA merge, no claim of actual hardware performance. See README_RU.md and TEST_RESULTS.txt.
