---
name: linux-windows
description: "Cross-platform CLI and filesystem compatibility"
---

# Linux Windows

## Workflow
1. Check shell, encoding, path separators, quoting and case sensitivity.
2. use argv arrays.
3. handle signals and subprocess exit codes.

## Verification
Test paths containing spaces and non-ASCII; report untested platforms.

## Guardrail
Do not assume POSIX shell syntax works in PowerShell. Follow the user’s scope, client permissions and higher-priority instructions.

## Output
Report result, evidence, unresolved limitations and next actionable step; adapt format to the request.
