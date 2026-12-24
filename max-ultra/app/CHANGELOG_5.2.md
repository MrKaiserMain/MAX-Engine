# ULTRA 5.2 — Workspace Edition

Baseline: exact available Qwen MAX ULTRA 5.1 Recovery archive. No model weights or native CUDA code changed.

- Desktop-style local workspace (Codex-inspired session navigation and OpenCode-inspired task workflow), separate session IDs, optional bounded local persistence, Markdown export, code blocks with safe text rendering, task templates, context character indicator, explicit knowledge search and attachment. One active inference remains the default.
- Windows WinForms setup launcher, read-only diagnostics independent of Python, Edge app window with browser fallback, Russian quick-start guide, package checksum verifier. Native Windows execution remains untested.
- Copy-on-write request preparation, shorter stable policy, adaptive default output limits, per-request pure-tool memoization. Client explicit settings and standard tool calls retained.
- SQLite migration preserves user/calibration records, 8 source-linked technical notes, Russian prefix fallback and match-mode metadata, weighted FTS5 rank optimization, exact duplicate result removal, idempotent SHA-256 import.
- Complete provider + MCP fallback fragment for existing JSONC; no automatic rewrite of comments or existing custom config.
- 15 additional unit tests (153 total), browser fixture interaction checks, reproducible CPU microbenchmark. Real Windows/GPU/OpenCode results remain unmeasured.

Sources consulted (2026-12-24):
- https://openai.com/index/introducing-the-codex-app/ — separate threads / task supervision, UI inspiration.
- https://opencode.ai/docs/skills/ — lazy skill load.
- https://opencode.ai/docs/mcp-servers/ — MCP Code Mode/context and legacy servers.
- https://opencode.ai/docs/config/ — configuration layering and JSONC.
- https://github.com/jesdga95/basalt/releases — release capabilities.
- https://github.com/simplexai-labs/PolyStrata/releases — 8 GB WDDM/prefill optimizations.

No new runtime dependencies for Python gateway or browser UI. Basalt/PolyStrata versions remain pinned from 5.1. No claims of improved model accuracy or decode t/s without target-PC benchmark.
