# Windows SM120 paired trial packages

This workflow produces two separate Windows x64, Qwen-only ZIPs from fixed
engine commits, using identical CMake flags and the existing CUDA 13.0.2
toolchain. It does not publish releases or install anything.

- Stock: bd92f13d7d58a0decad2239be552ac69d7df56bd
- Candidate: 3f658eb7b8bb12d6435152b9a24cc363a18d24b4
- Candidate includes rank, prefill and residency scanning work from PR #3.
  It does not include PR #5 or PR #6.

In the successful GitHub Actions run named MAX Windows ABBA artifacts,
download max-abba-stock-windows-x64 and max-abba-candidate-windows-x64.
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
