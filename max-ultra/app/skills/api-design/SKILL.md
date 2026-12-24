---
name: api-design
description: "HTTP APIs, streaming and tool calling"
---

# Api Design

## Workflow
1. Define request schema, status codes, idempotency and error envelope.
2. preserve streaming event framing.
3. separate auth and validation.
4. cap payloads.

## Verification
Test malformed requests, cancellation, timeout, SSE tool arguments and auth.

## Guardrail
Do not replay non-idempotent operations automatically. Follow the user’s scope, client permissions and higher-priority instructions.

## Output
Report result, evidence, unresolved limitations and next actionable step; adapt format to the request.
