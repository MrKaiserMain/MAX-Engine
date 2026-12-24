---
name: performance
description: "Profile and optimize runtime and memory; производительность"
---

# Performance

## Workflow
1. Establish representative baseline with warmup and repetitions.
2. identify CPU/GPU/I/O bottleneck.
3. optimize dominant cost.
4. measure p50/p95 and peak memory.

## Verification
Use identical workload and compare correctness plus time.

## Guardrail
Do not infer real speed from synthetic peak bandwidth. Follow the user’s scope, client permissions and higher-priority instructions.

## Output
Report result, evidence, unresolved limitations and next actionable step; adapt format to the request.
