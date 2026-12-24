---
name: automation-safety
description: "Design safe automation and recovery"
---

# Automation Safety

## Workflow
1. Define authorized scope, input schema and idempotence.
2. use dry run and explicit permissions.
3. bound retries.
4. log non-sensitive outcomes.

## Verification
Test failure, duplicate request and cancellation; verify rollback.

## Guardrail
Never give a model unrestricted execution privileges by default. Follow the user’s scope, client permissions and higher-priority instructions.

## Output
Report result, evidence, unresolved limitations and next actionable step; adapt format to the request.
