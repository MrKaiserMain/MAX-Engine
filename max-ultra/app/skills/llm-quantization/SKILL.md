---
name: llm-quantization
description: "Quantization, STQ, GSQ, NVFP4 and expert precision"
---

# Llm Quantization

## Workflow
1. Distinguish total vs active parameters and weight vs cache memory.
2. preserve sensitive projections.
3. compare quality against same reference.
4. choose highest quality that fits.

## Verification
Measure task accuracy, token fidelity, peak VRAM/RAM and fallback.

## Guardrail
Do not claim quantization improves intelligence from a tiny noisy suite. Follow the user’s scope, client permissions and higher-priority instructions.

## Output
Report result, evidence, unresolved limitations and next actionable step; adapt format to the request.
