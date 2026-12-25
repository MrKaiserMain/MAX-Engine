"""CPU experiment tooling regression tests; never builds an engine or downloads files."""
import importlib.util
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

LAB=Path(__file__).resolve().parents[1]/'engine_lab'
def load(name):
    s=importlib.util.spec_from_file_location('engine_lab_'+name,LAB/(name+'.py'));m=importlib.util.module_from_spec(s);s.loader.exec_module(m);return m
n=load('native_lab');p=load('make_patch')

def fixture(compiler='gcc'):
    return (json.loads((LAB/'evidence'/f'q15_{compiler}.json').read_text()),json.loads((LAB/'evidence'/f'fwht_{compiler}.json').read_text()))

class NativeTests(unittest.TestCase):
    def test_patch_exact_anchors(self):
        a=(LAB/'upstream_q15_excerpt.txt').read_text();b=p.transform(a)
        self.assertIn('_mm256_permute4x64_epi64(q15, 0x88)',b);self.assertNotIn('_mm256_shufflelo_epi16',b)
        self.assertEqual(b.count('const __m256i even ='),1)
    def test_patch_reject_duplicate_and_missing(self):
        a=(LAB/'upstream_q15_excerpt.txt').read_text()
        for s in ('',a+a,a.replace('0xA0','0xA1')):
            with self.assertRaises(ValueError):p.transform(s)
    def test_source_hash_guard(self):
        with tempfile.TemporaryDirectory() as d:
            f=Path(d)/p.SOURCE;f.parent.mkdir(parents=True);f.write_bytes((LAB/'upstream_q15_excerpt.txt').read_bytes())
            with self.assertRaisesRegex(ValueError,'Wrong source blob'):p.generate(d)
            before=f.read_bytes()
            with patch.object(p,'BLOB',p.blob_sha(before)):
                diff=p.generate(d);self.assertIn('--- a/'+p.SOURCE,diff);self.assertIn('+++ b/'+p.SOURCE,diff)
            self.assertEqual(f.read_bytes(),before)
    @unittest.skipUnless(shutil.which('git'),'git is optional')
    def test_git_apply_fixture(self):
        # The exact fetched upstream function, padded to its actual source line.
        with tempfile.TemporaryDirectory() as d:
            f=Path(d)/p.SOURCE;f.parent.mkdir(parents=True);orig='// fixture\n'*383+(LAB/'upstream_q15_excerpt.txt').read_text();f.write_text(orig,encoding='utf-8',newline='\n')
            subprocess.run(['git','apply','--check',str(LAB/'stq_q15_split.patch')],cwd=d,check=True,capture_output=True)
            subprocess.run(['git','apply',str(LAB/'stq_q15_split.patch')],cwd=d,check=True,capture_output=True)
            self.assertEqual(f.read_text(),p.transform(orig))
    def test_gates_measured_reports(self):
        for c in ('gcc','clang'):
            q,f=fixture(c);r=n.assess(q,f);self.assertTrue(r['q15_eligible_for_engine_ab']);self.assertTrue(r['fwht_experimental_only'])
    def test_reject_incomplete(self):
        q,f=fixture();q['benchmarks'].pop()
        with self.assertRaises(ValueError):n.assess(q,f)
    def test_reject_oracle_mismatch(self):
        q,f=fixture();q['benchmarks'][0]['oracle_mismatches']=1
        with self.assertRaises(ValueError):n.assess(q,f)
    def test_reject_bad_numeric(self):
        for x in (0,-1,float('nan'),float('inf'),True,'1'):
            with self.assertRaises(ValueError):n.reduction(10,x)
    def test_candidate_regression_is_not_accepted(self):
        q,f=fixture();r=next(r for r in q['benchmarks'] if r['nt']==1 and r['split']);r['candidate_ns']=r['baseline_ns']*1.1
        self.assertFalse(n.assess(q,f)['q15_eligible_for_engine_ab'])
    def test_bad_fwht_parity(self):
        q,f=fixture();f['stq_prep_mismatches']=1
        with self.assertRaises(ValueError):n.assess(q,f)
    def test_compiler_flags(self):
        a=n.compile_cmd('g++',Path('a.cpp'),Path('a'),Path('.'));self.assertIn('-mavx2',a);self.assertIn('-mno-avx512f',a);self.assertIn('-fno-fast-math',a)
        b=n.compile_cmd('cl.exe',Path('a.cpp'),Path('a.exe'),Path('.'));self.assertIn('/arch:AVX2',b);self.assertIn('/fp:precise',b)
