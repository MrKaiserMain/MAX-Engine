---
name: database
description: "SQL schema, migrations and transactions"
---

# Database

## Workflow
1. Inspect schema and existing queries.
2. define constraints and indexes.
3. plan reversible migration and backups.
4. parameterize values.
5. avoid destructive defaults.

## Verification
Test fresh and upgraded DB, rollback and query plans.

## Guardrail
Never run destructive migrations without explicit authorization. Follow the user’s scope, client permissions and higher-priority instructions.

## Output
Report result, evidence, unresolved limitations and next actionable step; adapt format to the request.
