"""Offline tests for package integrity and manifest coverage."""
import hashlib
import json
import stat
from types import SimpleNamespace
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import verify_package as vp


class PackageVerifyTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.file = self.root / 'file.txt'
        self.file.write_bytes(b'package bytes\r\n')
        self.digest = hashlib.sha256(self.file.read_bytes()).hexdigest()
        self.manifest = self.root / 'PACKAGE_MANIFEST.json'
        self.write({'file.txt': self.digest})

    def write(self, files):
        self.manifest.write_text(json.dumps({'algorithm': 'SHA256', 'files': files}), encoding='utf-8')

    def test_exact_bytes(self):
        self.assertEqual(vp.verify(self.root), 1)
        self.file.write_bytes(b'package bytes\n')
        with self.assertRaisesRegex(ValueError, 'verification failed'):
            vp.verify(self.root)

    def test_path_escape_and_local_dirs(self):
        for name in ('../escape', '/absolute', 'C:escape', 'a\\b', 'models/weights', 'data/private', 'a//b'):
            with self.subTest(name=name):
                self.write({name: self.digest})
                with self.assertRaisesRegex(ValueError, 'Invalid package entry'):
                    vp.verify(self.root)

    def test_case_collision(self):
        self.write({'file.txt': self.digest, 'FILE.txt': self.digest})
        with self.assertRaisesRegex(ValueError, 'collision'):
            vp.verify(self.root)

    def test_duplicate_key(self):
        self.manifest.write_text('{"algorithm":"SHA256","files":{"file.txt":"x","file.txt":"y"}}', encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'Duplicate'):
            vp.verify(self.root)

    def test_coverage_excludes_only_integration_files(self):
        with patch.object(vp, 'tracked_paths', return_value=vp.GIT_ONLY | {'file.txt'}):
            self.assertEqual(vp.verify(self.root, tracked=True), 1)
        with patch.object(vp, 'tracked_paths', return_value=vp.GIT_ONLY | {'file.txt', 'new.py'}):
            with self.assertRaisesRegex(ValueError, 'coverage mismatch'):
                vp.verify(self.root, tracked=True)

    def test_windows_path_aliases_and_devices(self):
        names = ('models./weights', 'data /private', 'file.txt.', 'file.txt ',
                 'CON', 'nul.txt', 'aux /file', 'COM1.log', 'LPT².txt',
                 'CONIN$', 'CONOUT$.txt', 'NUL .txt', 'a?b', 'a*b', 'a|b',
                 'a<b', 'a>b', 'a"b', 'a\x1fb')
        for name in names:
            with self.subTest(name=name):
                self.write({name: self.digest})
                with self.assertRaisesRegex(ValueError, 'Invalid package entry'):
                    vp.verify(self.root)

    def test_directory_case_collision(self):
        self.write({'Docs/a.txt': self.digest, 'docs/b.txt': self.digest})
        with self.assertRaisesRegex(ValueError, 'collision'):
            vp.verify(self.root)

    def test_file_directory_collision(self):
        for names in (('a', 'a/b'), ('a/b', 'a')):
            with self.subTest(names=names):
                self.write(dict.fromkeys(names, self.digest))
                with self.assertRaisesRegex(ValueError, 'collision'):
                    vp.verify(self.root)

    def make_symlink(self, link, target, directory=False):
        try:
            link.symlink_to(target, target_is_directory=directory)
        except (OSError, NotImplementedError):
            self.skipTest('symlinks unavailable')

    def test_symlink_to_local_data(self):
        local = self.root / 'data'
        local.mkdir()
        target = local / 'private.txt'
        target.write_bytes(self.file.read_bytes())
        self.file.unlink()
        self.make_symlink(self.file, target)
        with self.assertRaisesRegex(ValueError, 'verification failed'):
            vp.verify(self.root)

    def test_directory_symlink_to_local_data(self):
        local = self.root / 'data'
        local.mkdir()
        (local / 'private.txt').write_bytes(self.file.read_bytes())
        self.make_symlink(self.root / 'docs', local, directory=True)
        self.write({'docs/private.txt': self.digest})
        with self.assertRaisesRegex(ValueError, 'verification failed'):
            vp.verify(self.root)

    def test_manifest_symlink(self):
        real = self.root / 'other.json'
        self.manifest.rename(real)
        self.make_symlink(self.manifest, real)
        with self.assertRaisesRegex(ValueError, 'regular package file'):
            vp.verify(self.root)

    def test_symlink_loop(self):
        self.file.unlink()
        self.make_symlink(self.file, self.file)
        with self.assertRaisesRegex(ValueError, 'verification failed'):
            vp.verify(self.root)

    def test_reparse_point_rejected_before_hashing(self):
        reparse_stat = SimpleNamespace(st_mode=stat.S_IFREG,
                                       st_file_attributes=stat.FILE_ATTRIBUTE_REPARSE_POINT)
        original = Path.lstat
        target = self.file.resolve()

        def lstat(path, *args, **kwargs):
            if path == target:
                return reparse_stat
            return original(path, *args, **kwargs)

        with patch.object(Path, 'lstat', lstat), patch.object(vp, 'sha256') as hash_file:
            with self.assertRaisesRegex(ValueError, 'verification failed'):
                vp.verify(self.root)
            hash_file.assert_not_called()

    def test_regular_nested_file(self):
        nested = self.root / 'docs' / 'manual.txt'
        nested.parent.mkdir()
        nested.write_bytes(self.file.read_bytes())
        self.write({'docs/manual.txt': self.digest, 'file.txt': self.digest})
        self.assertEqual(vp.verify(self.root), 2)

    def test_missing_file(self):
        self.file.unlink()
        with self.assertRaisesRegex(ValueError, 'verification failed'):
            vp.verify(self.root)

    def test_symlink_escape(self):
        with tempfile.TemporaryDirectory() as external:
            target = Path(external) / 'target'
            target.write_bytes(self.file.read_bytes())
            self.file.unlink()
            try:
                self.file.symlink_to(target)
            except OSError:
                self.skipTest('symlinks unavailable')
            with self.assertRaisesRegex(ValueError, 'verification failed'):
                vp.verify(self.root)


if __name__ == '__main__':
    unittest.main()
