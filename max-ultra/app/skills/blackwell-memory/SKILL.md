---
name: blackwell-memory
description: "Blackwell memory diagnostics; VRAM, RAM, commit, WDDM"
---

# Blackwell Memory

## Workflow
Record GPU dedicated used/total, available physical RAM, commit limit/used, file cache and engine logs. Separate steady-state and peak measurements. Keep a system reserve and close competing processes.

## Verification
Compare identical workload with cold/warm state noted; record minimum available RAM and whether the engine guard fired.

## Guardrail
Do not treat shared GPU memory, commit or process working set as physical RAM consumed; do not disable pagefile.

## Output
Report evidence, configuration, limitations and the next reproducible action.
