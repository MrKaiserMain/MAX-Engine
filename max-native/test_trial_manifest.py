import tempfile
import unittest
from pathlib import Path
import zipfile

from trial_manifest import EXECUTABLES, REVISIONS, file_digest, manifest


class TrialManifestTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.bin = self.root / 'bin'
        self.bin.mkdir()
        self.revision = REVISIONS['candidate']
        self.top = f'basalt-v0.11.0-candidate.{self.revision[:12]}-windows-x64'
        self.archive = self.root / (self.top + '.zip')
        for name in EXECUTABLES:
            (self.bin / name).write_bytes(name.encode())

    def pack(self, extra=None, skip=None):
        with zipfile.ZipFile(self.archive, 'w') as z:
            for name in EXECUTABLES:
                if name != skip:
                    z.write(self.bin / name, f'{self.top}/bin/{name}')
            if extra:
                # Bypass the platform-dependent normalization on construction.
                info = zipfile.ZipInfo('placeholder')
                info.filename = extra
                z.writestr(info, b'extra')

    def get(self, arm='candidate', revision=None, run_id='123'):
        return manifest(self.archive, self.bin, arm, revision or self.revision, '13.0.2', run_id)

    def test_valid(self):
        self.pack()
        r = self.get()
        self.assertEqual(r['archive_sha256'], file_digest(self.archive))
        self.assertEqual(r['executables_sha256']['basalt.exe'], file_digest(self.bin / 'basalt.exe'))

    def test_wrong_identity(self):
        self.pack()
        with self.assertRaises(ValueError):
            self.get(arm='stock')
        with self.assertRaises(ValueError):
            self.get(run_id='x')

    def test_wrong_name(self):
        self.pack()
        dest = self.archive.with_name('wrong.zip')
        self.archive.rename(dest)
        self.archive = dest
        with self.assertRaises(ValueError):
            self.get()

    def test_missing_executable(self):
        self.pack(skip='basalt.exe')
        with self.assertRaises(KeyError):
            self.get()

    def test_changed_executable(self):
        self.pack()
        (self.bin / 'basalt.exe').write_bytes(b'changed')
        with self.assertRaises(ValueError):
            self.get()

    def test_empty_executable(self):
        (self.bin / 'basalt.exe').write_bytes(b'')
        self.pack()
        with self.assertRaises(ValueError):
            self.get()

    def test_unsafe_members(self):
        for name in ('../escape', f'{self.top}/../escape', f'{self.top}/C:bad',
                     f'{self.top}/bin\\evil', f'{self.top}//bad', f'{self.top}/bad\0name'):
            with self.subTest(name=name):
                self.pack(extra=name)
                with zipfile.ZipFile(self.archive) as z:
                    self.assertEqual(z.infolist()[-1].orig_filename, name)
                with self.assertRaises(ValueError):
                    self.get()

    def test_case_collision(self):
        self.pack(extra=f'{self.top}/BIN/BASALT.EXE')
        with self.assertRaises(ValueError):
            self.get()


if __name__ == '__main__':
    unittest.main()
