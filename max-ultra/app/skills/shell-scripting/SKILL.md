---
name: shell-scripting
description: "Write safe command-line scripts and launchers"
---

# Shell Scripting

## Workflow
1. Quote arguments, check exit codes, use explicit paths, avoid shell interpolation.
2. handle partial downloads and cleanup.
3. provide informative errors.

## Verification
Run syntax check and isolated smoke tests; cover spaces and permission errors.

## Guardrail
Do not silently elevate privileges or execute downloaded unverified scripts. Follow the user’s scope, client permissions and higher-priority instructions.

## Output
Report result, evidence, unresolved limitations and next actionable step; adapt format to the request.
