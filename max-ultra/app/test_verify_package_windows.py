"""Exercise the pre-install verifier with Windows PowerShell 5.1 in CI."""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


@unittest.skipUnless(sys.platform == 'win32', 'requires Windows PowerShell')
class WindowsPackageTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.app = self.root / 'app'
        self.app.mkdir()
        self.script = self.app / 'VerifyPackage.ps1'
        shutil.copyfile(Path(__file__).with_name(self.script.name), self.script)
        (self.root / 'MAX_LAYOUT.json').write_text('{}', encoding='utf-8')
        self.file = self.root / 'file.txt'
        self.file.write_bytes(b'package\r\n')
        self.digest = hashlib.sha256(self.file.read_bytes()).hexdigest()
        self.manifest = self.root / 'PACKAGE_MANIFEST.json'
        self.write({'file.txt': self.digest})

    def write(self, files, algorithm='SHA256'):
        self.manifest.write_text(json.dumps({'version': '6.3.0', 'algorithm': algorithm, 'files': files}), encoding='utf-8')

    def verify(self, expected, message=None):
        result = subprocess.run(['powershell.exe', '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass', '-File', str(self.script)],
                                capture_output=True, timeout=30)
        output = result.stdout.decode('utf-8', errors='replace') + result.stderr.decode('utf-8', errors='replace')
        self.assertEqual(result.returncode, expected, output)
        if message:
            self.assertIn(message, output)

    def test_exact_bytes_and_corruption(self):
        self.verify(0, 'PASS: 1 package files')
        self.file.write_bytes(b'package\n')
        self.verify(1, 'Package verification failed')

    def test_invalid_algorithm(self):
        self.write({'file.txt': self.digest}, 'MD5')
        self.verify(1, 'Expected SHA256')

    def test_duplicate_keys(self):
        self.manifest.write_text('{"algorithm":"SHA256","files":{"file.txt":"' + self.digest + '","file.txt":"' + self.digest + '"}}', encoding='utf-8')
        self.verify(1)

    def test_case_collision(self):
        self.write({'file.txt': self.digest, 'FILE.txt': self.digest})
        self.verify(1, 'collision')

    def test_directory_collision(self):
        self.write({'Docs/a.txt': self.digest, 'docs/b.txt': self.digest})
        self.verify(1, 'collision')

    def test_file_directory_collision(self):
        self.write({'a': self.digest, 'a/b': self.digest})
        self.verify(1, 'collision')

    def test_unsafe_paths(self):
        for path in ('../outside', '/absolute', 'data/file', 'models./weights', 'NUL.txt', 'file.txt.', 'a//b'):
            with self.subTest(path=path):
                self.write({path: self.digest})
                self.verify(1, 'Invalid package entry')

    def test_junction_to_local_data(self):
        data = self.root / 'data'
        data.mkdir()
        (data / 'private.txt').write_bytes(self.file.read_bytes())
        junction = self.root / 'docs'
        result = subprocess.run(['cmd.exe', '/d', '/c', 'mklink', '/J', str(junction), str(data)], capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.addCleanup(junction.rmdir)
        self.write({'docs/private.txt': self.digest})
        self.verify(1, 'Package verification failed')

    def test_missing_file(self):
        self.file.unlink()
        self.verify(1, 'Package verification failed')

    def test_invalid_digest(self):
        self.write({'file.txt': 'x'})
        self.verify(1, 'Invalid package manifest schema')


if __name__ == '__main__':
    unittest.main()
