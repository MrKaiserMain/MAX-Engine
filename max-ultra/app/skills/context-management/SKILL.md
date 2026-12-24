---
name: context-management
description: "Context packing and long-input retention; длинный контекст"
---

# Context Management

## Workflow
Separate system/tools, active conversation, retrieved evidence and output reserve. Retrieve relevant chunks only; preserve exact source references. For code, prefer targeted reads and diffs.

## Verification
Use needle retrieval and multi-turn tests; confirm token budget from backend if available.

## Guardrail
Do not silently remove instructions or assume a byte count is an exact token count.

## Output
Report evidence, configuration, limitations and the next reproducible action.
