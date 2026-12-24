---
name: benchmark-design
description: "Reproducible model and software benchmarks"
---

# Benchmark Design

## Workflow
1. Freeze workload, versions, hardware and seeds.
2. separate warm/cold runs.
3. alternate order.
4. collect errors and memory.
5. use independent holdout tasks.

## Verification
Report sample sizes, per-case outcomes, latency distributions and uncertainty.

## Guardrail
Do not claim broad superiority from exact-match smoke cases. Follow the user’s scope, client permissions and higher-priority instructions.

## Output
Report result, evidence, unresolved limitations and next actionable step; adapt format to the request.
