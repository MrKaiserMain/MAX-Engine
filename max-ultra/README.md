# Qwen MAX ULTRA / MAX Engine

This directory contains the complete ULTRA 6.3 application, imported without modifying its original files. The root of MAX Engine remains the Basalt inference-engine source tree. Runtime, models, personal data and logs are local to this directory and are excluded from Git.

## Start on Windows

1. Check out the integration branch in a folder on an NVMe drive.
2. Open `max-ultra/START_RU.txt` for the Russian quick start.
3. Run `max-ultra/VERIFY_PACKAGE.bat` to verify the original release files.
4. Run `max-ultra/START_MAX.bat` to open the existing installer and launcher.

The installer still uses the original pinned runtime and model manifests. The fork's native executable is **not** automatically built or selected by this import. No model weights or installed executables are committed. A future, separately tested adapter can select a local build from MAX Engine without replacing the stock runtime.

## Development and verification

Run from the `max-ultra/app` directory with Python 3.11 or later:

```sh
python -m unittest discover -v
```

The original package manifest covers the 310 release files other than the manifest itself. The Git-only files `.gitignore`, `.gitattributes` and this README are intentionally outside that historical manifest. The local attributes disable line-ending conversion to preserve the manifest hashes, including UTF-8 BOMs.

Application documentation is in `docs/README_RU.md`. Experimental native code is isolated in `engine_lab/`; none of its patches has been applied to the root engine by this import. Do not treat historical CPU or synthetic experiments as measured GPU inference performance.

## Integration boundary

- Root `src/`, `include/`, `serve/`, CMake and existing upstream workflows remain unchanged.
- `max-ultra/` contains the launcher, API gateway, tools, skills, tests and engineering experiments.
- Engine changes should be developed separately, compared with the stock build using fixed placement, and kept opt-in until correctness and real hardware performance are demonstrated.
