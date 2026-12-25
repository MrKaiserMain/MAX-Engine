"""Prepare paired MAX Engine trial artifacts and explicitly run Native Duel.
Use only artifacts obtained directly from the trusted repository's Actions run.
Hashes detect corruption and mismatched builds; they are not publisher signatures.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import zipfile

from trial_manifest import EXECUTABLES, REPOSITORY, REVISIONS, file_digest

LIMIT = 2 * 1024**3
REQUIRED = {'pyproject.toml', 'uv.lock', 'serve/server.py', 'serve/__init__.py',
            *('bin/' + x for x in EXECUTABLES)}
ROOT_FILES = REQUIRED | {'LICENSE', 'THIRD_PARTY_LICENSES', 'README.md', 'data/flags.toml',
                         'tools/tokenizer.py', 'tools/model_file.py', 'tools/migrations/config_v1_to_v2.py'}
TREES = ('serve/', 'data/profiles/', 'data/draft-vocab/', 'data/bench/', 'docs/')
RESERVED = re.compile(r'(?i)^(con|prn|aux|nul|conin\$|conout\$|com[0-9¹²³]|lpt[0-9¹²³])$')


def top_name(arm):
    return f'basalt-v0.11.0-{arm}.{REVISIONS[arm][:12]}-windows-x64'


def read_json(path, limit=4 * 1024**2):
    with path.open('rb') as f:
        raw = f.read(limit + 1)
    if len(raw) > limit:
        raise ValueError('JSON exceeds limit')
    result = json.loads(raw)
    if not isinstance(result, dict):
        raise ValueError('Expected JSON object')
    return result


def valid_hash(s):
    return isinstance(s, str) and re.fullmatch(r'[0-9a-f]{64}', s) is not None


def check_manifest(m, arm, run_id):
    expected = dict(schema=1, repository=REPOSITORY, arm=arm,
                    revision=REVISIONS[arm], platform='windows-x64', cuda_arch='120',
                    models='qwen4exp', workflow_run_id=run_id,
                    archive=top_name(arm) + '.zip')
    if not isinstance(m, dict) or type(m.get('schema')) is not int or any(m.get(k) != v for k, v in expected.items()):
        raise ValueError(f'{arm}: artifact identity mismatch')
    hashes = m.get('executables_sha256')
    if (type(m.get('archive_bytes')) is not int or not 0 < m['archive_bytes'] <= LIMIT
            or not valid_hash(m.get('archive_sha256')) or not isinstance(hashes, dict)
            or set(hashes) != set(EXECUTABLES) or not all(map(valid_hash, hashes.values()))
            or not isinstance(m.get('cuda_toolkit'), str) or not m['cuda_toolkit'].strip()):
        raise ValueError(f'{arm}: invalid manifest')


def safe_parts(name):
    parts = name.split('/')
    for p in parts:
        if (not p or p in ('.', '..') or p.endswith((' ', '.'))
                or any(ord(c) < 32 or c in '<>:"\\|?*' for c in p)
                or RESERVED.fullmatch(p.split('.')[0].rstrip(' '))):
            raise ValueError('Unsafe Windows archive path')
    return parts


def allowed(rel):
    return rel in ROOT_FILES or rel.startswith(TREES)


def inventory(z, top):
    files, aliases, dirs = {}, {}, set()
    total = 0
    infos = z.infolist()
    if len(infos) > 20000:
        raise ValueError('Too many archive members')
    for info in infos:
        raw = info.orig_filename
        parts = safe_parts(raw)
        if (raw != info.filename or parts[0] != top or len(parts) < 2
                or info.is_dir() or stat.S_IFMT(info.external_attr >> 16) not in (0, stat.S_IFREG)
                or info.flag_bits & 1):
            raise ValueError('Unexpected archive member')
        rel = '/'.join(parts[1:])
        if not allowed(rel):
            raise ValueError('File outside trial package layout')
        for i in range(2, len(parts) + 1):
            prefix = '/'.join(parts[1:i])
            if aliases.setdefault(prefix.casefold(), prefix) != prefix:
                raise ValueError('Windows path collision')
            if i < len(parts):
                dirs.add(prefix)
        if rel in files:
            raise ValueError('Duplicate archive member')
        files[rel] = info
        total += info.file_size
        if total > LIMIT:
            raise ValueError('Expanded archive exceeds limit')
    if dirs.intersection(files) or not REQUIRED.issubset(files):
        raise ValueError('Conflicting paths or missing runtime files')
    return files, total


def unpack(folder, arm, run_id, dest):
    top = top_name(arm)
    m = read_json(folder / (top + '.manifest.json'))
    check_manifest(m, arm, run_id)
    archive = folder / (top + '.zip')
    hashes = {}
    with archive.open('rb') as f:
        if archive.stat().st_size != m['archive_bytes']:
            raise ValueError('Archive size mismatch')
        h = hashlib.file_digest(f, 'sha256').hexdigest()
        if h != m['archive_sha256']:
            raise ValueError('Archive SHA-256 mismatch')
        f.seek(0)
        with zipfile.ZipFile(f) as z:
            files, size = inventory(z, top)
            if shutil.disk_usage(dest.parent).free < size + 64 * 1024**2:
                raise ValueError('Insufficient free disk space')
            dest.mkdir()
            for rel, info in files.items():
                path = dest.joinpath(*rel.split('/'))
                path.parent.mkdir(parents=True, exist_ok=True)
                h = hashlib.sha256()
                written = 0
                with z.open(info) as src, path.open('xb') as dst:
                    for block in iter(lambda: src.read(1024 * 1024), b''):
                        written += len(block)
                        if written > info.file_size:
                            raise ValueError('Unexpected expansion')
                        h.update(block)
                        dst.write(block)
                if written != info.file_size:
                    raise ValueError('Incomplete extraction')
                hashes[rel] = h.hexdigest()
    if any(hashes['bin/' + n] != h for n, h in m['executables_sha256'].items()):
        raise ValueError('Extracted executable mismatch')
    return {'manifest': m, 'files': hashes}


def validate_pair(record, run_id):
    if record.get('run_id') != run_id or record.get('schema') != 1:
        raise ValueError('Pair identity mismatch')
    for arm in REVISIONS:
        check_manifest(record[arm]['manifest'], arm, run_id)
    a, b = (record[k]['manifest'] for k in REVISIONS)
    if a['cuda_toolkit'] != b['cuda_toolkit']:
        raise ValueError('Different compiler toolkit reports')
    if a['executables_sha256']['basalt.exe'] == b['executables_sha256']['basalt.exe']:
        raise ValueError('Identical engine binaries')


def prepare(stock, candidate, out, run_id):
    if not re.fullmatch(r'[0-9]+', run_id):
        raise ValueError('Specify exact Actions run ID')
    out = out.resolve()
    out.mkdir(parents=False, exist_ok=False)
    try:
        record = {'schema': 1, 'run_id': run_id}
        for arm, folder in (('stock', stock), ('candidate', candidate)):
            record[arm] = unpack(folder.resolve(), arm, run_id, out / arm)
        validate_pair(record, run_id)
        (out / 'trial-pair.json').write_text(json.dumps(record, indent=2) + '\n', encoding='utf-8')
        return record
    except BaseException:
        shutil.rmtree(out)
        raise


def verify_prepared(pair, run_id):
    pair = pair.resolve(strict=True)
    record = read_json(pair / 'trial-pair.json')
    validate_pair(record, run_id)
    for arm in REVISIONS:
        root = pair / arm
        if root.resolve(strict=True) != root:
            raise ValueError('Trial directory redirected')
        hashes = record[arm]['files']
        if not isinstance(hashes, dict) or not REQUIRED.issubset(hashes):
            raise ValueError('Incomplete file inventory')
        for rel, sha in hashes.items():
            path = root.joinpath(*safe_parts(rel))
            if (not valid_hash(sha) or path.resolve(strict=True) != path
                    or not allowed(rel) or not path.is_file() or file_digest(path) != sha):
                raise ValueError(f'Modified trial file: {rel}')
        # Unexpected DLLs or Python modules must not silently enter a trial.
        # uv and Python may create an isolated environment and bytecode caches.
        for base, dirs, names in os.walk(root, followlinks=False):
            base = Path(base)
            if base == root and '.venv' in dirs:
                if (base / '.venv').resolve(strict=True) != base / '.venv':
                    raise ValueError('Trial environment redirected')
                dirs.remove('.venv')
            # Skip only bytecode cache directories; no importable source files.
            for name in dirs + names:
                path = base / name
                if path.resolve(strict=True) != path:
                    raise ValueError('Redirected package entry')
            for name in names:
                rel = (base / name).relative_to(root).as_posix()
                if rel not in hashes and not ('__pycache__' in Path(rel).parts and name.endswith('.pyc')):
                    raise ValueError(f'Unexpected trial file: {rel}')
        for name, sha in record[arm]['manifest']['executables_sha256'].items():
            if hashes['bin/' + name] != sha:
                raise ValueError('Engine identity mismatch')
    return record


def duel_command(pair, pack, slots, out):
    if type(slots) is not int or not 1 <= slots < 10240:
        raise ValueError('Use the observed fixed expert cache slot count')
    if not pack.is_file() or out.exists() or out.resolve().is_relative_to(pair.resolve()):
        raise ValueError('Use an existing model and a new report directory outside the pair')
    runner = Path(__file__).resolve().parents[1] / 'max-ultra/engine_lab/native_duel.py'
    if not runner.is_file():
        raise ValueError('Run from the complete MAX Engine repository')
    return [sys.executable, str(runner), '--baseline', str(pair / 'stock/bin/basalt.exe'),
            '--candidate', str(pair / 'candidate/bin/basalt.exe'), '--pack', str(pack),
            '--slots', str(slots), '--out', str(out), '--text-parity']


def isolated_uv_env(root):
    # Never allow inherited settings to redirect uv to an active installation.
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith('UV_')
           and k.upper() not in ('VIRTUAL_ENV', 'CONDA_PREFIX', 'PYTHONHOME', 'PYTHONPATH')}
    env['UV_PROJECT_ENVIRONMENT'] = str(root / '.venv')
    return env


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='action', required=True)
    p = sub.add_parser('prepare')
    for k in ('stock', 'candidate', 'out'):
        p.add_argument('--' + k, type=Path, required=True)
    p.add_argument('--run-id', required=True)
    p = sub.add_parser('run')
    for k in ('pair', 'pack', 'out'):
        p.add_argument('--' + k, type=Path, required=True)
    p.add_argument('--run-id', required=True)
    p.add_argument('--slots', type=int, required=True)
    p.add_argument('--sync', action='store_true', help='Explicitly create both separate locked uv environments')
    a = parser.parse_args(argv)
    try:
        if a.action == 'prepare':
            prepare(a.stock, a.candidate, a.out, a.run_id)
            print('Verified trial pair:', a.out.resolve())
            return 0
        if sys.platform != 'win32':
            raise ValueError('These trial packages require Windows x64')
        pair = a.pair.resolve(strict=True)
        verify_prepared(pair, a.run_id)
        command = duel_command(pair, a.pack.resolve(), a.slots, a.out.resolve())
        if a.sync:
            uv = shutil.which('uv')
            if not uv:
                raise ValueError('Install uv first, or prepare the two environments manually')
            for arm in REVISIONS:
                root = pair / arm
                if (root / '.venv').resolve() != root / '.venv':
                    raise ValueError('Trial environment redirected')
                subprocess.run([uv, 'sync', '--locked', '--project', str(root)], cwd=root,
                               env=isolated_uv_env(root), check=True, timeout=1800, shell=False)
            verify_prepared(pair, a.run_id)
        for arm in REVISIONS:
            root = pair / arm
            if (root / '.venv').resolve() != root / '.venv':
                raise ValueError('Trial environment redirected')
            if not (root / '.venv/Scripts/python.exe').is_file():
                raise ValueError('Missing trial Python environment; use --sync')
        return subprocess.run(command, shell=False, check=False).returncode
    except (OSError, ValueError, KeyError, TypeError, zipfile.BadZipFile, subprocess.SubprocessError) as e:
        print('Trial pair failed:', e, file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
