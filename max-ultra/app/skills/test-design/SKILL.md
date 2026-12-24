---
name: test-design
description: "Design regression, unit and integration tests; тестирование"
---

# Test Design

## Workflow
1. Map invariants, normal cases, boundary values, invalid input and concurrency.
2. use deterministic fixtures.
3. test public behavior.
4. isolate external services.

## Verification
Confirm test fails against the relevant defect when feasible and passes after fix.

## Guardrail
Never claim tests ran without observed output. Follow the user’s scope, client permissions and higher-priority instructions.

## Output
Report result, evidence, unresolved limitations and next actionable step; adapt format to the request.
