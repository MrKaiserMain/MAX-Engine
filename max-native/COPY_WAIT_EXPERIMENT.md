# Experimental CPU copy waiting

This research candidate is disabled by default. It changes no CUDA operations or
weight selection. The stock acquire/release polling path remains selected
unless MAX_ENGINE_EXPERIMENTAL_COPY_PARK is defined consistently across the
whole engine build. The candidate yields up to 32 times and then waits on the
publication atomic. Publication notifies waiters, including the failure sentinel.
The existing single-producer, monotonically increasing publication contract
must hold. It does not change issuer-side ring backpressure.

## Reproduction (Linux CPU only)

    g++ -std=c++20 -O3 -pthread -I src/models/qwen4exp/prefill max-native/copy_progress_test.cpp -o /tmp/copy-progress-test
    /tmp/copy-progress-test

Pass "check" to run only correctness checks. Each compiler run exercises 81,920
ordered payload observations across both policies, plus 200 failure trials.
These are not independent model inference trials.

Measured median seconds over five repetitions of 500 handoffs, synthetic
producer sleep delays, in the development container:

| Compiler | Sleep us | Stock wall | Candidate wall | Stock consumer CPU | Candidate consumer CPU |
|---|---:|---:|---:|---:|---:|
| GCC | 0 | 0.000189 | 0.000278 | 0.000187 | 0.000263 |
| GCC | 25 | 0.047705 | 0.054232 | 0.047703 | 0.005591 |
| GCC | 100 | 0.087509 | 0.094253 | 0.087187 | 0.005215 |
| GCC | 500 | 0.293611 | 0.306840 | 0.293491 | 0.006995 |
| Clang | 0 | 0.000143 | 0.000169 | 0.000143 | 0.000153 |
| Clang | 25 | 0.048201 | 0.054047 | 0.048199 | 0.005071 |
| Clang | 100 | 0.086759 | 0.094606 | 0.086410 | 0.005765 |
| Clang | 500 | 0.292895 | 0.312625 | 0.292112 | 0.006081 |

Consumer CPU time is not whole-process CPU time. Synthetic wall time regressed;
there is no evidence of improved inference speed. Windows CPU timing in this
standalone benchmark is not implemented. No CUDA execution or real model
evaluation was performed. Do not select this build as a production winner
without target-hardware ABBA, parity, and end-to-end throughput evidence.
