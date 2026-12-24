"""Offline tests for package integrity and manifest coverage."""
import hashlib
import json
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
