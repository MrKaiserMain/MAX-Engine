---
name: refactor
description: "Refactor without changing behavior; рефакторинг"
---

# Refactor

## Workflow
1. Record public behavior and contracts.
2. add characterization tests.
3. separate mechanical moves from logic changes.
4. keep commits narrow.

## Verification
Compare API, outputs and existing tests before and after.

## Guardrail
Avoid combining format-only edits with behavioral changes. Follow the user’s scope, client permissions and higher-priority instructions.

## Output
Report result, evidence, unresolved limitations and next actionable step; adapt format to the request.
