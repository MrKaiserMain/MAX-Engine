---
name: memory-efficiency
description: "Manage prompt, context, caching and reasoning budget"
---

# Memory Efficiency

## Workflow
1. Keep stable system prefix.
2. retrieve only a few relevant snippets.
3. use explicit context limits.
4. reserve output room.
5. do not silently truncate tool history.

## Verification
Measure first-token latency, cache reuse, truncation and accuracy.

## Guardrail
Byte heuristic is not exact tokenizer output. Follow the user’s scope, client permissions and higher-priority instructions.

## Output
Report result, evidence, unresolved limitations and next actionable step; adapt format to the request.
