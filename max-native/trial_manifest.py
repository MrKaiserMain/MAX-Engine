"""Verify a Windows trial ZIP against the build output; record content identity."""
import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import zipfile

EXECUTABLES = ('basalt.exe', 'basalt-bench.exe', 'basalt-device.exe', 'basalt-vision.exe')
REPOSITORY = 'MrKaiserMain/MAX-Engine'
REVISIONS = {
    'stock': 'bd92f13d7d58a0decad2239be552ac69d7df56bd',
    'candidate': '3f658eb7b8bb12d6435152b9a24cc363a18d24b4',
}


def digest(stream):
    h = hashlib.sha256()
    for block in iter(lambda: stream.read(1024 * 1024), b''):
        h.update(block)
    return h.hexdigest()


def file_digest(path):
    with path.open('rb') as stream:
        return digest(stream)


def manifest(archive, bin_dir, arm, revision, toolkit, run_id):
    if REVISIONS.get(arm) != revision or not re.fullmatch(r'[0-9]+', run_id):
        raise ValueError('unexpected trial identity')
    if not toolkit.strip():
        raise ValueError('missing toolkit version')
    expected_top = f'basalt-v0.11.0-{arm}.{revision[:12]}-windows-x64'
    if archive.name != expected_top + '.zip':
        raise ValueError('unexpected archive name')
    with zipfile.ZipFile(archive) as z:
        keys = set()
        for info in z.infolist():
            # zipfile can normalize backslashes on Windows and truncate NULs.
            name = info.orig_filename
            path = PurePosixPath(name)
            if (name != info.filename or not path.parts or path.parts[0] != expected_top or path.is_absolute()
                    or '..' in path.parts or '\\' in name or ':' in name
                    or name.rstrip('/') != path.as_posix()):
                raise ValueError('unsafe archive member')
            key = path.as_posix().casefold()
            if key in keys:
                raise ValueError('duplicate archive member')
            keys.add(key)
        if z.testzip() is not None:
            raise ValueError('archive CRC failure')
        files = {}
        for name in EXECUTABLES:
            source = bin_dir / name
            with z.open(f'{expected_top}/bin/{name}') as stream:
                packed = digest(stream)
            if source.stat().st_size == 0 or packed != file_digest(source):
                raise ValueError(f'archive executable mismatch: {name}')
            files[name] = packed
    return {'schema': 1, 'repository': REPOSITORY, 'arm': arm, 'revision': revision,
            'platform': 'windows-x64', 'cuda_arch': '120', 'models': 'qwen4exp',
            'cuda_toolkit': toolkit, 'workflow_run_id': run_id,
            'archive': archive.name, 'archive_bytes': archive.stat().st_size,
            'archive_sha256': file_digest(archive), 'executables_sha256': files,
            'validation': 'archive integrity only; no GPU or model execution'}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--archive', type=Path, required=True)
    p.add_argument('--bin', type=Path, required=True)
    p.add_argument('--arm', choices=tuple(REVISIONS), required=True)
    p.add_argument('--revision', required=True)
    p.add_argument('--toolkit', required=True)
    p.add_argument('--run-id', required=True)
    a = p.parse_args()
    result = manifest(a.archive, a.bin, a.arm, a.revision, a.toolkit, a.run_id)
    out = a.archive.with_suffix('.manifest.json')
    with out.open('x', encoding='utf-8', newline='\n') as f:
        json.dump(result, f, indent=2, sort_keys=True)
        f.write('\n')
    print(out)


if __name__ == '__main__':
    main()
