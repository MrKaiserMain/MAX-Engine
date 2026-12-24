---
name: moe-placement
description: "MoE expert placement, SSD tiers and cache hits; размещение экспертов"
---

# Moe Placement

## Workflow
Separate PLE row reads from expert streaming. Use a single pack, automatic VRAM expert cache, and sweep resident budget. Compare mapped and resident modes independently. Inspect log placement and profile reuse.

## Verification
Record exact tier sizes and correctness; reject configurations that swap excessively or produce corrupted output.

## Guardrail
Expert frequency is not importance; do not prune or quantize based on frequency alone.

## Output
Report evidence, configuration, limitations and the next reproducible action.
