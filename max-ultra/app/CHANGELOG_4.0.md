# MAX ULTRA 4.0 — Performance Edition

- Upgrades v3.0 in place, retaining both engines, all 49 bundled skills and 39 deterministic functions.
- Compact OpenCode integration: nine visible MCP tool schemas, 12 native skills, discovery/dispatch to the complete local tool registry. Exact generated skills can be archived; custom skills and configurations are preserved. Full mode is reversible.
- Multi-turn session benchmark (ABBA, exact-answer gates) and agent-oriented Basalt calibration. Adds spec32 and checkpoint-count variants; lossy KV stays excluded from automatic selection. Cache-count variants require agent workload.
- Local bounded request metrics, stable browser session header, forwarding supported session headers, frame-coalesced text rendering, no prompt logging, bounded backend response/event size.
- SQLite KB schema 4: six source-attributed technical records; retains user and calibration records.
- Reproducible software-only SSE overhead and schema-size measurements.
- Keeps v0.11.0 Basalt pinned; no unverified upgrade to main branch. No new trained weights or native CUDA code.
- References: https://github.com/jesdga95/basalt/releases/tag/v0.11.0 ; https://github.com/jesdga95/basalt/blob/main/docs/running.md ; https://github.com/simplexai-labs/PolyStrata/releases ; https://opencode.ai/docs/compaction/ ; https://opencode.ai/docs/mcp-servers/ .
