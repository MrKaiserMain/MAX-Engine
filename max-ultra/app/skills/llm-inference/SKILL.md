---
name: llm-inference
description: "Local LLM engines, GGUF, Basalt, PolyStrata, CUDA"
---

# Llm Inference

## Workflow
1. Identify exact checkpoint, format, engine build, GPU and actual free RAM.
2. start with conservative context and one slot.
3. compare prefill/decode, quality and memory.
4. tune one parameter.

## Verification
Log exact flags and warm/cold state; verify tool calls and Russian prompts.

## Guardrail
Do not compare different weights as an engine-only benchmark. Follow the user’s scope, client permissions and higher-priority instructions.

## Output
Report result, evidence, unresolved limitations and next actionable step; adapt format to the request.
