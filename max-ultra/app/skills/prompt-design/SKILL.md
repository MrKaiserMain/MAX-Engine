---
name: prompt-design
description: "Design concise reliable system prompts"
---

# Prompt Design

## Workflow
1. Specify task, constraints, tool policy and output contract.
2. remove redundant instructions.
3. use examples only when they help.
4. preserve client priority.

## Verification
A/B test same tasks and settings; inspect tool use and failures.

## Guardrail
Prompting is not a new trained checkpoint. Follow the user’s scope, client permissions and higher-priority instructions.

## Output
Report result, evidence, unresolved limitations and next actionable step; adapt format to the request.
