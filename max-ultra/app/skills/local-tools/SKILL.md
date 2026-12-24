---
name: local-tools
description: "Use MAX tools for deterministic checks"
---

# Local Tools

## Workflow
1. List available tools only when needed.
2. call arithmetic, JSON, CSV, diff, dates or syntax tools with bounded inputs.
3. interpret result.
4. use OpenCode native tools for authorized project access.

## Verification
Check isError and tool result before making claims.

## Guardrail
MAX MCP intentionally cannot execute arbitrary commands or browse the web. Follow the user’s scope, client permissions and higher-priority instructions.

## Output
Report result, evidence, unresolved limitations and next actionable step; adapt format to the request.
