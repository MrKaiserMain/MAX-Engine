"""CPU-only checks for the explicit local source-build adapter."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import subprocess
import sys
import native_runtime as nr
import service_manager as sm
import deep_benchmark as db


class NativeRuntimeTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve() / 'MAX Engine path with spaces'
        self.home = self.root / 'max-ultra'
        self.config = self.home / 'config'
        self.models = self.home / 'models' / 'Basalt'
        self.app = self.home / 'app'
        for p in (self.config, self.models, self.app, self.root/'serve', self.root/'bin', self.root/'.venv'/'Scripts'):
            p.mkdir(parents=True, exist_ok=True)
        (self.home/'MAX_LAYOUT.json').write_text('{}')
        (self.root/'CMakeLists.txt').write_text('project(basalt VERSION 0.11.0 LANGUAGES C CXX CUDA)\n')
        (self.root/'uv.lock').write_text('fixture')
        self.exe = self.root/'bin'/'basalt.exe'
        self.exe.write_bytes(b'fake engine')
        self.py = self.root/'.venv'/'Scripts'/'python.exe'
        self.py.write_bytes(b'fake python')
        (self.app/'qwenmax.py').write_text('fixture')
        self.pack = self.models/nr.PACKS['2.00'][0]
        self.pack.write_bytes(b'fake pack')
        self.selection = self.config/'basalt-selected.json'
        self.selection.write_bytes(b'{"quant":"2.00","profile":"balanced","lab":"winner"}')
        self.marker = self.config/'engine-selected.txt'
        self.marker.write_bytes(b'polystrata')
        self.calls = []

    def run_stub(self,args,cwd):
        self.assertEqual(cwd,self.root)
        self.calls.append([str(x) for x in args])
        return 'Basalt v0.11.0' if args[1]=='--version' else ''

    def prepare(self,run=None,quant='2.00'):
        return nr.prepare(quant,home=self.home,config=self.config,models=self.models,app=self.app,run=run or self.run_stub)

    def test_safe_profile_and_no_selection_write(self):
        before=self.selection.read_bytes(),self.marker.read_bytes(),self.exe.read_bytes()
        spec=self.prepare()
        self.assertEqual([x[1] for x in self.calls],['--version','-c','doctor','config'])
        cfg=Path(spec['engine_command'][3]); payload=json.loads(cfg.read_text())
        self.assertEqual(payload['models'][0]['max-context'],8192)
        self.assertEqual(payload['models'][0]['kv'],'int8')
        self.assertEqual(payload['models'][0]['spec'],4)
        self.assertEqual(payload['server']['host'],'127.0.0.1')
        self.assertEqual(payload['models'][0]['model'],str(self.pack))
        self.assertEqual(before,(self.selection.read_bytes(),self.marker.read_bytes(),self.exe.read_bytes()))
        self.assertEqual(spec['runtime_identity']['engine_sha256'],nr.hash_file(self.exe))
        self.assertEqual(spec['runtime_identity']['config_sha256'],nr.hash_file(cfg))
        self.assertEqual(spec['runtime_identity']['model_stamp'],nr.model_stamp(self.pack))
        self.assertEqual(spec['gateway_command'][0],str(self.py))

    def test_version_mismatch_no_config(self):
        with self.assertRaises(ValueError): self.prepare(lambda *a:'0.11.01')
        self.assertFalse(list(self.config.glob('native-*.json')))

    def test_source_mismatch(self):
        (self.root/'CMakeLists.txt').write_text('project(basalt VERSION 0.12.0 LANGUAGES CXX)')
        with self.assertRaises(ValueError):self.prepare()
        self.assertFalse(self.calls)

    def test_missing_model_fails_before_exec(self):
        self.pack.unlink()
        with self.assertRaises(OSError):self.prepare()
        self.assertFalse(self.calls)

    def test_doctor_error(self):
        def fail(args,cwd):
            if args[1]=='doctor':raise RuntimeError('driver unavailable')
            return self.run_stub(args,cwd)
        with self.assertRaises(RuntimeError):self.prepare(fail)
        self.assertFalse(list(self.config.glob('native-*.json')))

    def test_changed_binary_during_preflight(self):
        def mutate(args,cwd):
            if args[1]=='config': self.exe.write_bytes(b'changed')
            return self.run_stub(args,cwd)
        with self.assertRaisesRegex(RuntimeError,'changed'):self.prepare(mutate)
        self.assertFalse(list(self.config.glob('native-*.json')))

    def test_config_modified_during_check(self):
        def mutate(args,cwd):
            if args[1]=='config':Path(args[3]).write_text('{}')
            return self.run_stub(args,cwd)
        with self.assertRaisesRegex(RuntimeError,'changed'):self.prepare(mutate)
        self.assertFalse(list(self.config.glob('native-*.json')))

    def test_model_modified_during_preflight(self):
        def mutate(args,cwd):
            if args[1]=='config': self.pack.write_bytes(b'changed pack')
            return self.run_stub(args,cwd)
        with self.assertRaisesRegex(RuntimeError,'Model pack changed'):self.prepare(mutate)
        self.assertFalse(list(self.config.glob('native-*.json')))

    def test_empty_model_fails_before_exec(self):
        self.pack.write_bytes(b'')
        with self.assertRaisesRegex(ValueError,'nonempty'):self.prepare()
        self.assertFalse(self.calls)

    def test_supervisor_model_modified_or_deleted(self):
        spec=self.prepare();spec.update(engine='basalt')
        self.pack.write_bytes(b'changed pack')
        with self.assertRaisesRegex(ValueError,'model pack changed'):sm.runtime_identity(spec,verify=True)
        self.pack.unlink()
        with self.assertRaisesRegex(ValueError,'unavailable'):sm.runtime_identity(spec,verify=True)

    def test_model_stamp_does_not_read_weights(self):
        with patch.object(Path,'open',side_effect=AssertionError('unexpected model read')):
            first=nr.model_stamp(self.pack)
            self.assertEqual(first,nr.model_stamp(self.pack))
        self.pack.write_bytes(b'different size')
        self.assertNotEqual(first,nr.model_stamp(self.pack))

    def test_supervisor_verification(self):
        spec=self.prepare();spec.update(engine='basalt')
        self.assertEqual(sm.runtime_identity(spec,verify=True),spec['runtime_identity'])
        Path(spec['engine_command'][3]).write_bytes(b'changed config')
        with self.assertRaisesRegex(ValueError,'changed'):sm.runtime_identity(spec,verify=True)

    def test_supervisor_rejects_bad_identity(self):
        spec=self.prepare();spec.update(engine='polystrata')
        with self.assertRaises(ValueError):sm.runtime_identity(spec)
        self.assertEqual(sm.runtime_identity({}),{'kind':'standard'})

    def test_run_rejects_changed_binary_before_launch(self):
        spec=self.prepare();spec.update(id='b'*32,engine='basalt',gateway_cwd=str(self.app),backend_port=18080,gateway_port=18090)
        self.exe.write_bytes(b'changed')
        with patch.object(sm,'port_open',return_value=False),patch.object(sm,'launch') as launch:
            self.assertEqual(sm.run(spec,self.config,self.home/'logs',poll=.01),1)
            launch.assert_not_called()
        status=sm.active_status(self.config,self.home/'logs')
        self.assertEqual(status['state'],'failed')
        self.assertIn('changed after preflight',status['error'])

    def test_running_model_change_stops_owned_processes(self):
        spec=self.prepare();spec.update(id='c'*32,engine='basalt',gateway_cwd=str(self.app),backend_port=18080,gateway_port=18090)
        from unittest.mock import Mock
        engine, gateway = Mock(pid=1), Mock(pid=2)
        engine.poll.return_value=None;gateway.poll.return_value=None
        def changed_health(*args):
            self.pack.write_bytes(b'changed while running')
            return True
        with patch.object(sm,'port_open',return_value=False),patch.object(sm,'WindowsJob'),patch.object(sm,'launch',side_effect=[engine,gateway]),patch.object(sm,'kill_owned') as stop,patch.object(sm,'health',side_effect=changed_health),patch.object(sm.time,'sleep'),patch.object(sm.time,'monotonic',side_effect=[0,3,12]):
            self.assertEqual(sm.run(spec,self.config,self.home/'logs',poll=.01),1)
            self.assertEqual([x.args[0] for x in stop.call_args_list],[gateway,engine])
        self.assertIn('Model pack changed'.lower(),sm.active_status(self.config,self.home/'logs')['error'].lower())

    def test_symlink_escape(self):
        other=self.root.parent/'outside.exe';other.write_bytes(b'outside')
        self.exe.unlink()
        try:self.exe.symlink_to(other)
        except OSError:self.skipTest('symlinks unavailable')
        with self.assertRaises(ValueError):self.prepare()

    def test_benchmark_identity_distinguishes_candidate(self):
        a={'engine':'basalt','instance_id':'a','runtime_kind':'standard'}
        b={**a,'runtime_kind':'local-max-engine','engine_sha256':'a'*64}
        self.assertNotEqual(db.runtime_identity(a),db.runtime_identity(b))
        self.assertNotEqual(db.runtime_identity(b),db.runtime_identity({**b,'config_sha256':'b'*64}))
        self.assertNotEqual(db.runtime_identity(b),db.runtime_identity({**b,'model_stamp':'c'*64}))

    def test_subprocess_failure(self):
        with self.assertRaisesRegex(RuntimeError,'failed'):
            nr.checked_run([sys.executable,'-c','raise SystemExit(7)'],self.root)

    def test_selftest_and_routes(self):
        app=nr.APP
        self.assertIn('-m unittest discover -v',(app/'Launch.ps1').read_text(encoding='utf-8-sig'))
        self.assertIn("'StartNative' {Run-Script 'NativeEngine.ps1'}",(app/'InstallTask.ps1').read_text(encoding='utf-8-sig'))
        self.assertIn('StartNative.Enabled',(app/'SetupWizard.ps1').read_text(encoding='utf-8-sig'))

if __name__=='__main__':unittest.main()
