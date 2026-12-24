# ULTRA 5.1 — Recovery Edition (2026-12-24)

## Provenance
This is a new branch from the accessible 4.0 archive, not a byte-for-byte upgrade of 5.0. The 5.0 research report was available but its reported ZIP was not available in the active runtime. No 5.0 source-code audit is claimed. Preserve any separately obtained 5.0 installation.

## Changes
- PolyStrata: upstream arguments are preserved by default. Separate explicit mapped/direct modes; atomic configuration copy, source file remains unchanged. This corrects the unconditional direct-PLE behavior in 4.0. Upstream mode still respects flags present in the user's original config.
- Basalt: 21 calibration variants in total; 19 in non-agent full sweep, 12 in quick agent sweep. Added dMTP depth 8 and prefill CPU sharing 0/0.3/0.6 candidates. Existing defaults, INT8 KV, memory guards and lossy-profile exclusion preserved. All candidates remain subject to the installed engine's config check and actual tests.
- Benchmark: SSE completion and error validation, first generated and first visible event latency, reported token usage/native decode, p50/p95 distributions, fresh/repeated prefixes, four-turn session and full synthetic tool roundtrip. Quality-gated ranking requires all planned tasks to pass. Reports are checkpointed after each result; incomplete reports cannot declare a winner. compare_deep.py groups completed reports by protocol and hardware signature and recomputes eligibility from rows.
- Gateway: stricter request framing, header/body timeout, incomplete payload handling, symlink refusal in basic config installer, stream completion tracking, cache-control and MIME-sniff protection for SSE. No new network exposure. SSE success requires DONE and a finish reason, without upstream errors.
- Dashboard: responsive layout, focus/hover affordances, p95 metrics, no truncated answer added to conversation, rejects incomplete SSE and unexpected completion reasons. No external fonts or assets. Existing modes, skills, local tools and session IDs retained.
- Tests: 21 additional checks over the 117-test baseline, including local HTTP fixture, fragmented structured tool calls, full tool result roundtrip, invalid/partial streams, invalid framing, profile configuration, p95 and report comparison.

## Limits
No Windows, physical GPU, actual Qwen inference, real OpenCode, native engine launch or model-pack download was performed. No measured inference speedup is claimed. The real-browser localhost test is blocked by environment policy; offline Chromium UI fixture and independent loopback HTTP tests passed. JSONC manual merge limitation remains. Engine downloads and model formats are inherited from 4.0; upstream release assets were not downloaded or rehashed in this iteration. No CUDA kernel merge. Keep backups before updating. See TEST_RESULTS.txt and README_RU.md.
