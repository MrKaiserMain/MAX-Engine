---
name: structured-output
description: "JSON schema, extraction and formatting"
---

# Structured Output

## Workflow
1. Read exact schema and constraints.
2. emit only requested fields.
3. validate parse, types and required values.
4. preserve null semantics.

## Verification
Use JSON validation; compare values with source.

## Guardrail
Do not wrap strict JSON in Markdown fences. Follow the user’s scope, client permissions and higher-priority instructions.

## Output
Report result, evidence, unresolved limitations and next actionable step; adapt format to the request.
