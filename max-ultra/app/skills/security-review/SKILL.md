---
name: security-review
description: "Defensive security review, hardening and threat models"
---

# Security Review

## Workflow
1. Inventory assets, trust boundaries and inputs.
2. inspect authorization, injection, secrets and filesystem/network exposure.
3. prioritize reproducible defensive fixes.

## Verification
Test denied paths and allowed workflows; redact credentials.

## Guardrail
No unauthorized targets or exploit deployment. Follow the user’s scope, client permissions and higher-priority instructions.

## Output
Report result, evidence, unresolved limitations and next actionable step; adapt format to the request.
