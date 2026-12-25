# MAX native experiments

This branch changes the actual Qwen4 expert ranker in the engine. Previous quiet
layers use a fresh exact no-profitable-swap proof; profitable layers retain the
stock sorting and tie ordering. State is a performance hint only. The change is
experimental and must not be merged on microbench results alone.

Local CPU tests (Xeon Platinum 8573C, x86-64-v3, znver3 tuning):
4,848 ordered comparisons per compiler, zero mismatches. Median time reduction
for stable layers: GCC 85.56%, Clang 85.12%; mixed: 61.43%, 62.33%.
Active: 0.55%, -2.36%; ties: -1.86%, -5.84%. Negative reduction means slower.
These are synthetic snapshots, not end-to-end inference measurements.
Use the existing Native Duel for fixed-placement hardware ABBA and text parity.

## Rust routing audit

```sh
rustc --edition=2021 --test max-native/routing_audit.rs -o routing-tests
rustc --edition=2021 -O max-native/routing_audit.rs -o routing-audit
```

Pass a complete little-endian Qwen4 routing dump to the executable. It emits
counts and temporal repeats per layer as JSON, uses bounded streaming memory,
rejects invalid records, and never modifies a model or runtime. No external
Rust dependencies and no unsafe code. It is an offline measurement tool, not
an inference accelerator. Rust compiler unavailable in the local test environment;
CI is the first compilation and test gate.
