# Qwen MAX ULTRA / MAX Engine

This directory contains the ULTRA 6.3 application and subsequent MAX Engine integration changes. The root of MAX Engine remains the Basalt inference-engine source tree. Runtime, models, personal data and logs are local to this directory and are excluded from Git.

## Start on Windows

1. Check out the integration branch in a folder on an NVMe drive.
2. Open `max-ultra/START_RU.txt` for the Russian quick start.
3. Run `max-ultra/VERIFY_PACKAGE.bat` to check the package files against the local manifest.
4. Run `max-ultra/START_MAX.bat` to open the existing installer and launcher.

The installer uses pinned runtime and model manifests. The native MAX Engine runtime is opt-in; the stock runtime remains the default. No model weights or installed executables are committed.

## Development and verification

Run from the `max-ultra/app` directory with Python 3.11 or later:

```sh
python verify_package.py --tracked
python -m unittest discover -v
```

The package manifest covers the tracked package files. The Git-only files `.gitignore`, `.gitattributes`, this README and the manifest itself are excluded from coverage. The local attributes disable line-ending conversion to preserve the manifest hashes, including UTF-8 BOMs.

Application documentation is in `docs/README_RU.md`. Experimental native code is isolated in `engine_lab/`; none of its patches has been applied to the root engine by this import. Do not treat historical CPU or synthetic experiments as measured GPU inference performance.

The pre-install Windows verifier checks the generated manifest's literal-string schema, validates portable paths, rejects duplicate keys and reparse points, and checks file hashes without requiring Python. It does not authenticate the manifest itself. The Git-aware Python verifier additionally checks repository coverage.

## Workspace verification

The browser fixture runs in Chromium on Linux CI with a mocked local API. It covers session recovery, streaming, tools, review, persistence, offline CPU mode and narrow/short viewports. Screenshots are saved as CI artifacts. Interrupted, truncated or rejected first responses restore the submitted prompt; a failed review keeps a successfully completed first answer. These checks do not measure real model quality or latency.

## Backend response integrity

Complete chat responses and all opt-in tool-loop responses share a bounded UTF-8 JSON reader. The gateway rejects truncated bodies, malformed JSON and unexpected media types; ordinary successful chat completions also require a message and recognized finish reason. Valid ordinary completion bodies and structured upstream errors are preserved byte-for-byte, with normalized content types. These checks do not validate the factual accuracy of generated text.

Health probes use the same strict JSON boundary with a separate 64 KiB limit. Invalid or incomplete readiness responses are treated as backend offline. Telemetry records only known effort labels; unknown client settings are passed to the backend unchanged but summarized as `other` in status and performance reports.

## Gateway overload handling

The loopback gateway admits at most 16 concurrent HTTP handlers, including connections waiting to send headers. Excess connections receive a best-effort HTTP 503 with `Retry-After: 1` and are closed without reading their bodies. A connection reset is also possible if the client has already sent data. The separate inference gate still permits one active generation and returns HTTP 429 when busy. Clients should limit concurrency and retry with backoff; neither status implies that the model has failed. The worker limit is not a request-wide deadline or a guarantee of availability against a local client holding all slots.

## Integration boundary

- Root `src/`, `include/`, `serve/` and CMake contain the native engine; application changes belong in `max-ultra/`.
- `max-ultra/` contains the launcher, API gateway, tools, skills, tests and engineering experiments.
- Engine changes should be developed separately, compared with the stock build using fixed placement, and kept opt-in until correctness and real hardware performance are demonstrated.
