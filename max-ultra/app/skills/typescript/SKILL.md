---
name: typescript
description: "TypeScript and JavaScript implementation"
---

# Typescript

## Workflow
1. Read tsconfig and lockfile.
2. preserve runtime contracts.
3. model unions explicitly.
4. validate external data at runtime.
5. handle async cancellation.

## Verification
Run typecheck, unit tests and production build if available.

## Guardrail
Avoid any casts hiding invalid external data. Follow the user’s scope, client permissions and higher-priority instructions.

## Output
Report result, evidence, unresolved limitations and next actionable step; adapt format to the request.
