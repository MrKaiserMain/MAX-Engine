import json
import os
from pathlib import Path
import stat
import tempfile
import unittest
from unittest.mock import patch, Mock
import zipfile

import trial_pair as p
from trial_manifest import EXECUTABLES, REVISIONS, file_digest


class PairTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        self.out = self.root / 'trial pair'
        self.folders = {arm: self.root / arm for arm in REVISIONS}
        for folder in self.folders.values():
            folder.mkdir()
        for arm in REVISIONS:
            self.build(arm)

    def build(self, arm, extra=None, skip=None, toolkit='CUDA 13.0.2', same=False):
        folder = self.folders[arm]
        top = p.top_name(arm)
        archive = folder / (top + '.zip')
        content = {'bin/' + name: (('stock' if same else arm) + name).encode() for name in EXECUTABLES}
        content.update({'pyproject.toml': b'[project]', 'uv.lock': b'lock', 'serve/server.py': b'code',
                        'serve/__init__.py': b''})
        with zipfile.ZipFile(archive, 'w') as z:
            for rel, data in content.items():
                if rel != skip:
                    z.writestr(top + '/' + rel, data)
            if extra is not None:
                name, mode = extra
                info = zipfile.ZipInfo('placeholder')
                info.filename = top + '/' + name
                info.external_attr = mode << 16
                z.writestr(info, b'extra')
        m = dict(schema=1, repository=p.REPOSITORY, arm=arm, revision=REVISIONS[arm],
                 platform='windows-x64', cuda_arch='120', models='qwen4exp', workflow_run_id='123',
                 archive=archive.name, archive_bytes=archive.stat().st_size, archive_sha256=file_digest(archive),
                 cuda_toolkit=toolkit, executables_sha256={name: p.hashlib.sha256(content['bin/' + name]).hexdigest()
                                                          for name in EXECUTABLES})
        (folder / (top + '.manifest.json')).write_text(json.dumps(m), encoding='utf-8')
        return archive

    def prepare(self):
        return p.prepare(self.folders['stock'], self.folders['candidate'], self.out, '123')

    def rejected(self):
        with self.assertRaises((ValueError, KeyError, OSError)):
            self.prepare()
        self.assertFalse(self.out.exists())

    def test_prepare_and_verify(self):
        r = self.prepare()
        self.assertEqual(p.verify_prepared(self.out, '123'), r)
        self.assertEqual((self.out / 'candidate/serve/server.py').read_bytes(), b'code')
        self.assertNotEqual(r['stock']['files']['bin/basalt.exe'], r['candidate']['files']['bin/basalt.exe'])

    def test_never_overwrite_existing(self):
        self.out.mkdir()
        sentinel = self.out / 'keep'
        sentinel.write_bytes(b'keep')
        with self.assertRaises(FileExistsError):
            self.prepare()
        self.assertEqual(sentinel.read_bytes(), b'keep')

    def test_changed_archive(self):
        archive = self.build('candidate')
        with archive.open('r+b') as f:
            f.seek(10)
            b = f.read(1)
            f.seek(10)
            f.write(bytes([b[0] ^ 1]))
        self.rejected()

    def test_wrong_run(self):
        with self.assertRaises(ValueError):
            p.prepare(self.folders['stock'], self.folders['candidate'], self.out, '999')
        self.assertFalse(self.out.exists())

    def test_different_toolkit(self):
        self.build('candidate', toolkit='different')
        self.rejected()

    def test_identical_engine(self):
        self.build('candidate', same=True)
        self.rejected()

    def test_missing_runtime(self):
        for name in ('uv.lock', 'serve/server.py', 'bin/basalt.exe'):
            with self.subTest(name=name):
                self.build('candidate', skip=name)
                self.rejected()

    def test_unsafe_windows_paths(self):
        for name in ('../outside', 'docs/CON.txt', 'docs/COM¹.txt', 'docs/name.',
                     'docs/name ', 'docs/name:stream', 'docs/a\\b', 'docs//bad',
                     'docs/a\0b', 'docs/../bad', 'docs/./bad'):
            with self.subTest(name=name):
                self.build('candidate', extra=(name, stat.S_IFREG))
                self.rejected()

    def test_nonregular_and_layout(self):
        for name, mode in (('docs/link', stat.S_IFLNK), ('bin/extra.dll', stat.S_IFREG),
                           ('.venv/evil.py', stat.S_IFREG), ('Serve/extra.py', stat.S_IFREG),
                           ('serve/server.py/child', stat.S_IFREG), ('serve/Server.py', stat.S_IFREG)):
            with self.subTest(name=name):
                self.build('candidate', extra=(name, mode))
                self.rejected()

    def test_modified_after_extract(self):
        self.prepare()
        (self.out / 'stock/serve/server.py').write_bytes(b'changed')
        with self.assertRaises(ValueError):
            p.verify_prepared(self.out, '123')

    def test_extra_file_after_extract(self):
        self.prepare()
        (self.out / 'stock/bin/extra.dll').write_bytes(b'changed')
        with self.assertRaises(ValueError):
            p.verify_prepared(self.out, '123')

    def test_uv_env_isolated(self):
        with patch.dict(os.environ, {'UV_PROJECT_ENVIRONMENT': 'wrong', 'UV_PROJECT': 'other',
                                     'VIRTUAL_ENV': 'active', 'PYTHONPATH': 'elsewhere', 'KEEP': '1'}, clear=True):
            env = p.isolated_uv_env(self.out)
        self.assertEqual(env, {'UV_PROJECT_ENVIRONMENT': str(self.out / '.venv'), 'KEEP': '1'})

    def test_run_sync_and_duel_arguments(self):
        self.prepare()
        repo = self.root / 'repo'
        runner = repo / 'max-ultra/engine_lab/native_duel.py'
        runner.parent.mkdir(parents=True)
        runner.touch()
        pack = self.root / 'model.basalt'
        pack.touch()
        report = self.root / 'report'
        def execute(cmd, **kwargs):
            if cmd[0] == 'uv.exe':
                env_path = Path(kwargs['env']['UV_PROJECT_ENVIRONMENT'])
                exe = env_path / 'Scripts/python.exe'
                exe.parent.mkdir(parents=True)
                exe.touch()
            return Mock(returncode=0)
        with patch.object(p, '__file__', str(repo / 'max-native/trial_pair.py')), \
                patch.object(p.sys, 'platform', 'win32'), \
                patch.object(p.shutil, 'which', return_value='uv.exe'), \
                patch.object(p.subprocess, 'run', side_effect=execute) as run:
            rc = p.main(['run', '--pair', str(self.out), '--run-id', '123',
                         '--pack', str(pack), '--slots', '100', '--out', str(report), '--sync'])
        self.assertEqual(rc, 0)
        self.assertEqual(run.call_count, 3)
        for call, arm in zip(run.call_args_list[:2], ('stock', 'candidate')):
            self.assertEqual(call.kwargs['cwd'], self.out / arm)
            self.assertEqual(call.kwargs['env']['UV_PROJECT_ENVIRONMENT'], str(self.out / arm / '.venv'))
            self.assertFalse(call.kwargs['shell'])
        self.assertEqual(run.call_args.args[0][1], str(runner))
        self.assertEqual(run.call_args.args[0][-1], '--text-parity')
        self.assertFalse(run.call_args.kwargs['shell'])

    def test_prepare_cli_never_runs_processes(self):
        with patch.object(p.subprocess, 'run') as run:
            rc = p.main(['prepare', '--stock', str(self.folders['stock']), '--candidate',
                         str(self.folders['candidate']), '--out', str(self.out), '--run-id', '123'])
        self.assertEqual(rc, 0)
        run.assert_not_called()

    def test_bounded_extraction(self):
        with patch.object(p, 'LIMIT', 1):
            self.rejected()

    def test_symlink_redirect(self):
        self.prepare()
        path = self.out / 'stock/serve/server.py'
        path.unlink()
        target = self.root / 'target'
        target.write_bytes(b'code')
        try:
            path.symlink_to(target)
        except OSError:
            self.skipTest('symlinks unavailable')
        with self.assertRaises(ValueError):
            p.verify_prepared(self.out, '123')


if __name__ == '__main__':
    unittest.main()
