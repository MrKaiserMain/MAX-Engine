"""Verify tracked package bytes without downloading a model."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import stat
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


WINDOWS_FORBIDDEN = re.compile(r'[<>:"\\|?*\x00-\x1f]')
WINDOWS_DEVICE = re.compile(r'(?:CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|COM[1-9¹²³]|LPT[1-9¹²³])', re.IGNORECASE)


def check_path(name):
    if (not isinstance(name, str) or not name
            or any(not part or part.endswith((' ', '.')) or WINDOWS_FORBIDDEN.search(part)
                   or WINDOWS_DEVICE.fullmatch(part.split('.')[0].rstrip(' ')) for part in name.split('/'))
            or name.split('/')[0].casefold() in LOCAL_DIRS or name.casefold() in {p.casefold() for p in GIT_ONLY}):
        raise ValueError(f'Invalid package entry: {name!r}')
    return name


def package_file(root, name):
    """Require ordinary files and directories, without following reparse points."""
    path = root
    parts = name.split('/')
    for i, part in enumerate(parts):
        path = path / part
        info = path.lstat()
        reparse = getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
        expected = stat.S_ISREG if i == len(parts) - 1 else stat.S_ISDIR
        if reparse or not expected(info.st_mode):
            raise ValueError(f'Expected regular package file: {name}')
    return path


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
    manifest_path = package_file(root, 'PACKAGE_MANIFEST.json')
    manifest = json.loads(manifest_path.read_text(encoding='utf-8'), object_pairs_hook=unique_pairs)
    if not isinstance(manifest, dict) or manifest.get('algorithm') != 'SHA256':
        raise ValueError('Expected SHA256 package manifest')
    entries = manifest.get('files')
    if not isinstance(entries, dict) or not entries:
        raise ValueError('Empty or invalid package file list')
    folded = {}
    for name, digest in entries.items():
        check_path(name)
        parts = name.split('/')
        for i in range(1, len(parts) + 1):
            prefix = '/'.join(parts[:i])
            key = prefix.casefold()
            entry = (prefix, i == len(parts))
            if key in folded and folded[key] != entry:
                raise ValueError(f'Package path collision: {prefix}')
            folded[key] = entry
        if not isinstance(digest, str) or re.fullmatch(r'[0-9a-f]{64}', digest) is None:
            raise ValueError(f'Invalid SHA256 for: {name}')
    if tracked:
        actual = tracked_paths(root) - GIT_ONLY
        if actual != set(entries):
            raise ValueError(f'Git/manifest coverage mismatch: missing={sorted(actual-set(entries))}, untracked={sorted(set(entries)-actual)}')
    errors = []
    for name, digest in entries.items():
        try:
            if sha256(package_file(root, name)) != digest:
                errors.append(name)
        except (OSError, ValueError):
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
