# Qwen MAX ULTRA / MAX Engine

MAX ULTRA 6.3 is the local application, gateway, tools, skills and engineering lab in this directory. The repository root contains the Basalt inference-engine source tree. Runtime, models, personal data and logs are local and excluded from Git.

## Start and verify on Windows

1. Use a separate checkout on a local NTFS/NVMe drive; stop the old MAX processes before starting another instance.
2. Read `START_RU.txt` and `docs/README_RU.md`.
3. Run `VERIFY_PACKAGE.bat`. The current manifest covers 320 tracked package files; the manifest itself, `.gitignore`, `.gitattributes` and this README are deliberately excluded.
4. To test the CPU-only workbench without weights, use the local laboratory entry described in the launcher/documentation. For real inference, use `START_MAX.bat` and the existing pinned stock runtime. Do not copy or overwrite a working installation just to test a candidate.

The installer uses pinned runtime/model manifests and does not include model weights or installed executables. The optional sibling-source adapter in `app/native_runtime.py` validates the local executable, Python environment, model and configuration and prepares a separate one-run launch; it does not install or automatically select a new engine. Test native builds independently of application changes.

## Development and verification

From `max-ultra/app`, using Python 3.11 or later:

```sh
python verify_package.py --tracked
python -m unittest discover -v
```

Optional browser regression tests use Playwright 1.57.0 and its Chromium:

```sh
python -m pip install playwright==1.57.0
python -m playwright install chromium
python test_ui_offline.py
python test_browser.py
```

The browser tests use fixtures and a loopback mock backend. They are not real-model or GPU tests. Package line endings are preserved by local Git attributes. Do not regenerate the manifest simply to accept unexpected modifications.

## PC validation snapshot

This branch combines the Basalt HTTP authentication/body-parser candidates and the MAX ULTRA gateway, workspace, browser and fuzzy retrieval candidates in a separate test snapshot. It deliberately excludes native C++/CUDA candidates and the unverified CI planner change. Do not merge this integration-only snapshot into main instead of reviewing its individual PRs.

For a real Windows SM120 native comparison, use the **separate** matched stock/candidate build artifacts from [run 51737057213](https://github.com/MrKaiserMain/MAX-Engine/actions/runs/51737057213) and the [pinned trial-pair instructions](https://github.com/MrKaiserMain/MAX-Engine/blob/876b10e0cf27aef107b43d052b0df6dfd1dcbccc/max-native/TRIAL_PAIR_RU.md). The trial runner belongs to the PR #13 checkout, not this snapshot. Verify both archives, use the same model, observed fixed expert placement and GPU power settings, stop other model servers, and retain ABBA reports. Never install a candidate as the default solely because its offline tests or builds passed.

## Integration boundary

- Keep runtime, models, configuration and personal data separate from source revisions.
- Keep experimental native changes opt-in until real hardware performance and correctness are demonstrated.
- Synthetic CPU timings and mock responses are not GPU throughput, model quality or KLD measurements.
