---
name: benchmark-fairness
description: "Controlled inference experiments; честное сравнение"
---

# Benchmark Fairness

## Workflow
Predeclare success criteria. Fix checkpoint, prompt template, context, sampling, output limit and task set; rotate order and repeat. Distinguish warm cache from cold starts.

## Verification
Score exact or externally verified results before speed; include failed trials and sample counts.

## Guardrail
Do not compare different quantized weights as an engine-only effect or treat one run as conclusive.

## Output
Report evidence, configuration, limitations and the next reproducible action.
