"""Verify tracked package bytes without downloading a model."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parent.parent
GIT_ONLY = {'.gitattributes', '.gitignore', 'README.md', 'PACKAGE_MANIFEST.json'}
LOCAL_DIRS = {'runtime', 'models', 'config', 'data', 'logs', 'reports', 'profiles', 'downloads'}


def unique_pairs(pairs):
    out = {}
    for key, value in pairs:
        if key in out:
            raise ValueError(f'Duplicate manifest key: {key}')
        out[key] = value
    return out


def check_path(name):
    if (not isinstance(name, str) or not name or '\\' in name or ':' in name or '\x00' in name
            or any(part in ('', '.', '..') for part in name.split('/'))
            or name.split('/')[0].casefold() in LOCAL_DIRS or name.casefold() in {p.casefold() for p in GIT_ONLY}):
        raise ValueError(f'Invalid package entry: {name!r}')
    return name


def sha256(path):
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def tracked_paths(root):
    result = subprocess.run(['git', 'ls-files', '-z', '--', '.'], cwd=root,
                            stdin=subprocess.DEVNULL, capture_output=True, check=True, timeout=30)
    return {name for name in result.stdout.decode('utf-8').split('\x00') if name}


def verify(root=ROOT, tracked=False):
    root = Path(root).resolve(strict=True)
    manifest_path = root / 'PACKAGE_MANIFEST.json'
    manifest = json.loads(manifest_path.read_text(encoding='utf-8'), object_pairs_hook=unique_pairs)
    if not isinstance(manifest, dict) or manifest.get('algorithm') != 'SHA256':
        raise ValueError('Expected SHA256 package manifest')
    entries = manifest.get('files')
    if not isinstance(entries, dict) or not entries:
        raise ValueError('Empty or invalid package file list')
    folded = set()
    for name, digest in entries.items():
        check_path(name)
        if name.casefold() in folded:
            raise ValueError(f'Case-insensitive path collision: {name}')
        folded.add(name.casefold())
        if not isinstance(digest, str) or re.fullmatch(r'[0-9a-f]{64}', digest) is None:
            raise ValueError(f'Invalid SHA256 for: {name}')
    if tracked:
        actual = tracked_paths(root) - GIT_ONLY
        if actual != set(entries):
            raise ValueError(f'Git/manifest coverage mismatch: missing={sorted(actual-set(entries))}, untracked={sorted(set(entries)-actual)}')
    errors = []
    for name, digest in entries.items():
        try:
            resolved = (root / name).resolve(strict=True)
            if not resolved.is_relative_to(root) or not resolved.is_file() or sha256(resolved) != digest:
                errors.append(name)
        except OSError:
            errors.append(name)
    if errors:
        raise ValueError(f'Package verification failed: {", ".join(errors)}')
    return len(entries)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--tracked', action='store_true', help='also require full Git-tracked package coverage')
    args = parser.parse_args()
    try:
        print(f'PASS: {verify(tracked=args.tracked)} package files match SHA256.')
        return 0
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        print(f'FAIL: {exc}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
