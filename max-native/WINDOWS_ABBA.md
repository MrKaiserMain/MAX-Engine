# Windows SM120 paired trial packages

This workflow produces two separate Windows x64, Qwen-only ZIPs from fixed
engine commits, using identical CMake flags and the existing CUDA 13.0.2
toolchain. It does not publish releases or install anything.

- Stock: 222fafda71452c005b3f7da1d6ed3c4545de7aed
- Candidate: 5a6382db1d26ec92f2a78509596e2cb65abf151e
- Candidate consolidates PRs #3, #6, #9, #10 and #11 over the exact stock revision.
  PR #5 is deliberately excluded. See CONSOLIDATION.md for the source identities.

In the successful GitHub Actions run named MAX consolidated Windows ABBA artifacts,
download max-consolidated-abba-stock-windows-x64 and max-consolidated-abba-candidate-windows-x64.
Each artifact contains a ZIP and a manifest. Check the ZIP SHA-256 using
PowerShell Get-FileHash -Algorithm SHA256, then extract each ZIP into its own
directory. Compare the extracted bin/basalt.exe hash with the manifest.
The two packages intentionally omit model weights, CUDA runtime libraries
and the Python environment, matching the existing release packaging policy.
They are unsigned trial builds, not a production release.

For benchmark use, keep the same absolute model and configuration paths,
expert placement, power limit, draft settings, context and seed. Shut down
other model servers before testing. Run stock, candidate, candidate, stock
sequentially in one session, retaining raw output and errors. Use the
basalt-bench.exe from each corresponding archive. Read its --help and
--print-command output before testing. A minimal common invocation is:

    bin\basalt-bench.exe --config C:\path\to\test-config.toml -p 2048 -t conv,struct,prose -r 1 --seed 12345 -o json

Use the actual config format and path used by your existing engine; the
example path is a placeholder. Record the engine version and GPU driver,
power limit, placement and the model hash. Check prefill, decode window
latency, tokens/s and greedy output identity. Do not select a winner if
placement differs or quality regresses.

The GitHub runner does not have a Blackwell GPU. Packaging verifies archive
integrity, source identity and executable hashes, not real GPU performance.
The packages do not replace the normal MAX ULTRA runtime automatically.
The application and weights are not included; use separate directories.
