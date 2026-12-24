# 5.7 — Engine Engineering Preview

- Native AVX2 research harness: two microbenchmark executables (source only), bitwise parity, scalar oracle and local compiler gate.
- Source-level candidate patch for Basalt v0.11.0, restricted to split Q15 preparation; exact source blob check and safe patch generation.
- FWHT and non-split Q15 experiments retained for reproducibility, not enabled by default because results vary by compiler.
- Engine Lab entry in launcher and standalone BAT. No GPU runtime replacement. No weight download required for native experiments (existing Python/compiler needed or local Python bootstrap).
- Existing 5.6 runtime/weights/Hybrid Lab/API/skills/tools/data layout retained. Experimental candidate does not change standard model output or speed because it is not installed.
- 11 new tooling tests plus repeated original 243 tests. Native C++ tests under GCC and Clang, no CUDA/Windows hardware test.
