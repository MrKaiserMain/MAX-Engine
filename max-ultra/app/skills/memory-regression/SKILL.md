---
name: memory-regression
description: "Investigate WDDM, commit and allocator regressions; регрессии памяти"
---

# Memory Regression

## Workflow
Record engine release and driver. Reproduce using same pack and clean process. Compare available RAM, commit headroom, cache, load phases and errors. Revert one variable at a time.

## Verification
Keep a working fallback; compare same prompts after restart, preserve logs with sensitive content removed.

## Guardrail
Do not interpret a successful gpu-plan as proof of allocation or disable safety guards.

## Output
Report evidence, configuration, limitations and the next reproducible action.
