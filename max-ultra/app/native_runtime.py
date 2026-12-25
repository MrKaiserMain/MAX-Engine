"""Explicit, one-run adapter for the sibling MAX Engine source build.
No downloads, copying executables, selection writes or calibration reuse.
"""
from __future__ import annotations

import argparse
from pathlib import Path
import re
import subprocess
import sys
import uuid

from max_paths import APP, HOME, CONFIG, BASALT_MODELS
from service_manager import atomic_json
from ultra_engine import PACKS, RELEASE, hash_file, model_stamp, profile


def contained_file(root: Path, rel: str) -> Path:
    """Reject absent files, symlinks/junctions escaping the expected root."""
    path = (root / rel).resolve(strict=True)
    if not path.is_relative_to(root) or not path.is_file():
        raise ValueError(f'Unexpected file outside engine root: {rel}')
    return path


def source_layout(home: Path):
    home = home.resolve(strict=True)
    if home.name.casefold() != 'max-ultra' or not (home / 'MAX_LAYOUT.json').is_file():
        raise ValueError('Native launch requires the max-ultra folder inside MAX-Engine.')
    root = home.parent
    cmake = contained_file(root, 'CMakeLists.txt')
    if not re.search(r'(?im)^project\(basalt\s+VERSION\s+' + re.escape(RELEASE.lstrip('v')) + r'\s', cmake.read_text(encoding='utf-8')):
        raise ValueError('Source version does not match the supported configuration schema.')
    if not (root / 'serve').is_dir() or not (root / 'uv.lock').is_file():
        raise ValueError('The complete source tree is required, not just basalt.exe.')
    exe = contained_file(root, 'bin/basalt.exe')
    # The venv executable may link to its managed base interpreter. Retain the
    # venv path (resolving it would lose Python's virtual-environment context).
    py = root / '.venv' / 'Scripts' / 'python.exe'
    if not py.is_file():
        raise ValueError('Build the fork including its Python environment first.')
    return root, exe, py


def checked_run(args, cwd, timeout=90):
    result = subprocess.run([str(x) for x in args], cwd=cwd, stdin=subprocess.DEVNULL,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            encoding='utf-8', errors='replace', timeout=timeout, shell=False)
    if result.stdout:
        print(result.stdout.rstrip(), flush=True)
    if result.returncode:
        raise RuntimeError(f'{Path(str(args[0])).name} {args[1]} failed ({result.returncode})')
    return result.stdout or ''


def prepare(quant, *, home=HOME, config=CONFIG, models=BASALT_MODELS, app=APP, run=checked_run):
    root, exe, py = source_layout(Path(home))
    if quant not in PACKS:
        raise ValueError('Unsupported STQ quantization.')
    pack = contained_file(Path(models).resolve(strict=True), PACKS[quant][0])
    stamp = model_stamp(pack)
    config = Path(config).resolve(strict=True)
    if not config.is_relative_to(Path(home).resolve(strict=True)):
        raise ValueError('Config directory must be inside MAX ULTRA.')
    gateway = contained_file(Path(app).resolve(strict=True), 'qwenmax.py')
    sha = hash_file(exe)
    version = run([exe, '--version'], root)
    if not re.search(r'(?<![\d.])v?' + re.escape(RELEASE.lstrip('v')) + r'(?![\d.])', version):
        raise ValueError('Candidate version does not match the pinned profile schema.')
    run([py, '-c', 'import sys; assert sys.version_info >= (3,10)'], root)
    run([exe, 'doctor'], root)
    cfg = config / ('native-' + uuid.uuid4().hex + '.json')
    try:
        atomic_json(cfg, profile(pack, 'safe', 8080))
        config_sha = hash_file(cfg)
        run([exe, 'config', 'check', cfg], root)
        if hash_file(exe) != sha or hash_file(cfg) != config_sha:
            raise RuntimeError('Candidate or configuration changed during preflight.')
        if model_stamp(pack) != stamp:
            raise RuntimeError('Model pack changed during preflight.')
        return {'engine_command': [str(exe), 'serve', '--config', str(cfg)],
                'engine_cwd': str(root), 'python': str(py),
                'gateway_command': [str(py), str(gateway), 'serve',
                                    '--engine', 'basalt', '--upstream-model', 'qwen4',
                                    '--context', '8192', '--backend-port', '8080', '--port', '8090'],
                'runtime_identity': {'kind': 'local-max-engine', 'engine_sha256': sha,
                                     'config_sha256': config_sha, 'model_stamp': stamp}}
    except BaseException:
        cfg.unlink(missing_ok=True)
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--quant', choices=PACKS, required=True)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    try:
        output = args.out.resolve()
        if output.parent != CONFIG.resolve() or not re.fullmatch(r'native-launch-[0-9a-f]{32}\.json', output.name) or output.exists():
            raise ValueError('Unexpected launch output path.')
        spec = prepare(args.quant)
        atomic_json(output, spec)
        print('Native preflight passed. SHA-256:', spec['runtime_identity']['engine_sha256'])
        return 0
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        print('Native preflight failed:', exc, file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
