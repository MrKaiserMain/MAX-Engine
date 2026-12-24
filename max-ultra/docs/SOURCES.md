# Upstream sources / pins

- Basalt release v0.11.0: https://github.com/jesdga95/basalt/releases/tag/v0.11.0
- Basalt docs: https://github.com/jesdga95/basalt
- Qwen STQ packs and published SHA-256: https://huggingface.co/florian862-art/Qwen4-35B-A3B-STQ-Basalt
- PolyStrata release: https://github.com/simplexai-labs/PolyStrata/releases/tag/v0.2.20-poly.16
- uv release: https://github.com/astral-sh/uv/releases/expanded_assets/0.14.0
- uv configuration: https://docs.astral.sh/uv/reference/environment/
- NVIDIA CUDA redistribution manifest (cuBLAS 13.1.0.3): https://developer.download.nvidia.com/compute/cuda/redist/redistrib_13.0.2.json
- OpenCode CLI optional release: https://github.com/anomalyco/opencode/releases/expanded_assets/v2.6.3
- OpenCode CLI: https://opencode.ai/docs/cli/
- NVIDIA drivers: https://www.nvidia.com/Download/index.aspx
- Microsoft VC++ redistributable: https://learn.microsoft.com/en-us/cpp/windows/latest-supported-vc-redist

Exact URL and SHA-256 pins in app/bootstrap_manifest.json and app/basalt_manifest.json.
PolyStrata is tag-pinned; upstream setup controls its own downloads and verification.
No external binaries redistributed in this package. Third-party licenses apply to
components downloaded directly from their publishers.
