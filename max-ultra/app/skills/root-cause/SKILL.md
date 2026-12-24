---
name: root-cause
description: "Debug errors and identify underlying causes; отладка, первопричина"
---

# Root Cause

## Workflow
1. Reproduce with the smallest input and capture exact error.
2. map observed symptoms to hypotheses.
3. change one variable at a time.
4. instrument boundaries.
5. fix the earliest violated invariant.

## Verification
Run original reproduction and nearby edge cases; compare before/after logs.

## Guardrail
Do not suppress the exception as a substitute for fixing it. Follow the user’s scope, client permissions and higher-priority instructions.

## Output
Report result, evidence, unresolved limitations and next actionable step; adapt format to the request.
