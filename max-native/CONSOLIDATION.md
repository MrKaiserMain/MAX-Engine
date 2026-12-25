# MAX native consolidation — experimental
Baseline: 222fafda71452c005b3f7da1d6ed3c4545de7aed (integrated ULTRA).
Included source revisions:
- PR #3: max/native-rank-rust — 3f658eb7b8bb12d6435152b9a24cc363a18d24b4
- PR #6: max/residency-span — 53d1379589c76f1a5bb5ede5c864fc37028d77af
- PR #9: max/host-route-groups — 7464a911e3b927191bb0a73acdc79117edae8ec3
- PR #10: max/route-advice-bitset — 250b954ec3d78b6568b240a3292160ead4b523a1
- PR #11: max/relocation-suffix-search — 2e48c7f5236c2b6f528b8966bfcb8b519c2baf38

21 source/test/documentation blobs are reused unchanged. The two dispatch
changes are in separate functions; both headers and all four CTest
registrations are present. PR #3's two line-checker changes are already
identical to the baseline. The native workflow additionally runs the four
CPU parity suites with GCC, Clang and Clang ASan/UBSan.

Local revalidation of the eight helper/test blobs from PRs #6/#9/#10/#11:
12 runs, 43,850 comparisons per compiler/sanitizer configuration, all passed.
This does not validate the integrated engine or GPU kernels.

PR #5 is intentionally excluded: synthetic wall latency regressed despite
lower consumer CPU time. PRs #7/#8 package the earlier PR #3 pair and do not
yet identify this consolidated candidate.

Acceptance gates: full Linux/Windows CI; identical pack/config/placement;
sequential target-hardware ABBA; no correctness or tool-call regression;
measure prefill, TTFT, decode and end-to-end wall time. No automatic
activation or production merge. This is not a speed claim.
