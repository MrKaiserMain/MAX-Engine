---
name: resource-budget
description: "Optimize limited 8 GB VRAM and 16 GB RAM PCs"
---

# Resource Budget

## Workflow
1. Check actual free VRAM and RAM.
2. reserve OS headroom.
3. one active slot.
4. prefer direct PLE on NVMe.
5. profile mmap and pinned memory separately.

## Verification
Observe hard page faults, disk traffic, OOM and latency; choose stable profile.

## Guardrail
Do not disable pagefile or reduce safety reserves solely for benchmarks. Follow the user’s scope, client permissions and higher-priority instructions.

## Output
Report result, evidence, unresolved limitations and next actionable step; adapt format to the request.
