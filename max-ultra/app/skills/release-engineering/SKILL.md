---
name: release-engineering
description: "Package, install, upgrade and rollback software"
---

# Release Engineering

## Workflow
1. Pin versions and hashes.
2. stage downloads and verify.
3. use reversible config migration.
4. test clean install and upgrade.
5. write recovery steps.

## Verification
Check archive integrity, smoke tests, dependency versions and rollback.

## Guardrail
Do not claim Windows install tested when only Linux tests ran. Follow the user’s scope, client permissions and higher-priority instructions.

## Output
Report result, evidence, unresolved limitations and next actionable step; adapt format to the request.
