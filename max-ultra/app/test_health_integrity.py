"""Readiness and telemetry regression tests using a real loopback backend."""
import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import threading
import time
import unittest
from unittest.mock import Mock, patch

from performance import RequestMetrics
from qwenmax import MAX_HEALTH_BYTES, State, dump, prepare, server


READY = b'{"loaded":true,"status":"ok","max_context":8192}'
COMPLETE = b'{"choices":[{"message":{"content":"answer"},"finish_reason":"stop"}]}'


class Backend(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, raw, status, content_type, length):
        self.send_response(status)
        if content_type is not None:
            self.send_header('Content-Type', content_type)
        if length is not None:
            self.send_header('Content-Length', str(length))
        self.end_headers()
        try:
            self.wfile.write(raw)
        except (ConnectionResetError, BrokenPipeError):
            # Oversized/invalid responses may be rejected before the full write.
            pass

    def do_GET(self):
        self.server.probes += 1
        self.reply(*self.server.health_response)

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        self.server.efforts.append(body.get('reasoning_effort'))
        self.reply(COMPLETE, 200, 'application/json', len(COMPLETE))


class HealthAndPrivacyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.backend = ThreadingHTTPServer(('127.0.0.1', 0), Backend)
        cls.state = State(cls.backend.server_port, token='secret', engine='basalt')
        cls.gateway = server(cls.state, 0)
        for srv in (cls.backend, cls.gateway):
            threading.Thread(target=srv.serve_forever, kwargs={'poll_interval': .01}, daemon=True).start()
            cls.addClassCleanup(srv.server_close)
            cls.addClassCleanup(srv.shutdown)

    def setUp(self):
        self.backend.probes = 0
        self.backend.efforts = []
        self.state.engine = 'basalt'
        self.state.local_only = False
        self.set_response(READY)

    def set_response(self, raw, status=200, content_type='application/json', length=-1):
        self.backend.health_response = (raw, status, content_type, len(raw) if length == -1 else length)
        with self.state.health_lock:
            self.state.health_cache = None

    def request(self, path, body=None, auth=False):
        headers = {'Content-Type': 'application/json'}
        if auth:
            headers['Authorization'] = 'Bearer secret'
        conn = http.client.HTTPConnection('127.0.0.1', self.gateway.server_port, timeout=5)
        try:
            conn.request('GET' if body is None else 'POST', path,
                         None if body is None else dump(body), headers)
            response = conn.getresponse()
            return response.status, json.loads(response.read())
        finally:
            conn.close()

    def health(self, expected):
        status, data = self.request('/health')
        self.assertEqual(status, 200)
        self.assertEqual(data['status'], expected)
        return data

    def test_valid_health_for_both_engines(self):
        for engine in ('basalt', 'polystrata'):
            with self.subTest(engine=engine):
                self.state.engine = engine
                self.set_response(READY)
                self.assertEqual(self.health('ok')['context'], 8192)

    def test_invalid_health_json_never_reports_ready(self):
        fixtures = (b'{"loaded":false,"loaded":true}', b'{"loaded":true,"x":NaN}',
                    b'{"loaded":true,"x":1e999}', b'{"loaded":true,"x":"\xff"}',
                    READY.decode().encode('utf-16'), b'[]', b'null',
                    b'{"loaded":true,"x":' + b'['*2000 + b'0' + b']'*1999 + b'}')
        for raw in fixtures:
            with self.subTest(raw=raw[:80]):
                self.set_response(raw)
                self.health('backend_offline')

    def test_health_parser_recursion_failure(self):
        # Python versions differ in the nesting depth accepted by the C JSON decoder.
        # Test the failure path explicitly rather than assuming a fixed decoder limit.
        with patch('qwenmax.strict_json', side_effect=RecursionError('fixture')):
            self.health('backend_offline')
        self.set_response(READY)
        self.health('ok')

    def test_truncated_and_oversized_health_never_reports_ready(self):
        self.set_response(READY, length=len(READY)+50)
        self.health('backend_offline')
        exact = READY.ljust(MAX_HEALTH_BYTES, b' ')
        self.set_response(exact)
        self.health('ok')
        self.set_response(exact+b' ')
        self.health('backend_offline')

    def test_health_media_and_status(self):
        self.set_response(READY, content_type='text/html')
        self.health('backend_offline')
        self.set_response(READY, status=503)
        self.health('backend_offline')
        self.set_response(READY, content_type=None, length=None)
        self.health('ok')

    def test_invalid_context_falls_back_to_configured_context(self):
        for invalid in (True, False, 0, -1, '8192', 3.5, None):
            with self.subTest(invalid=invalid):
                self.set_response(dump({'loaded': True, 'max_context': invalid}))
                self.assertEqual(self.health('ok')['context'], self.state.context)

    def test_ready_cache_and_expiration(self):
        self.health('ok')
        self.health('ok')
        self.assertEqual(self.backend.probes, 1)
        self.backend.health_response = (b'{}', 200, 'application/json', 2)
        with self.state.health_lock:
            _, ready, ctx = self.state.health_cache
            self.state.health_cache = (time.monotonic()-3, ready, ctx)
        self.health('backend_offline')
        self.health('backend_offline')
        self.assertEqual(self.backend.probes, 2)

    def test_local_only_never_probes_model(self):
        self.state.local_only = True
        self.health('local_only')
        self.assertEqual(self.backend.probes, 0)

    def test_connection_creation_and_cleanup_failures(self):
        with patch.object(self.state, 'connect', side_effect=OSError('fixture')):
            self.health('backend_offline')
        self.set_response(READY)
        response = Mock(status=200, length=0)
        response.getheader.return_value = 'application/json'
        response.read.return_value = READY
        conn = Mock()
        conn.getresponse.return_value = response
        conn.close.side_effect = OSError('fixture cleanup')
        with patch.object(self.state, 'connect', return_value=conn):
            self.assertEqual(self.state._probe_health(), (True, 8192))
        conn.close.assert_called_once()
        self.set_response(READY)
        self.health('ok')

    def test_private_effort_is_forwarded_but_not_exposed_in_telemetry(self):
        for value in ('private-fixture-marker', {'private-fixture-marker': 'secret'},
                      ['private-fixture-marker'], None, 42):
            with self.subTest(value=value):
                status, _ = self.request('/v1/chat/completions', {
                    'model': 'qwen-max', 'messages': [{'role': 'user', 'content': 'fixture'}],
                    'reasoning_effort': value,
                }, auth=True)
                self.assertEqual(status, 200)
                self.assertTrue(self.state.gate.acquire(timeout=5))
                self.state.gate.release()
                self.assertEqual(self.backend.efforts[-1], value)
                health = self.health('ok')
                status, perf = self.request('/ultra/performance', auth=True)
                self.assertEqual(status, 200)
                self.assertEqual(health['last']['effort'], 'other')
                self.assertEqual(perf['last']['effort'], 'other')
                self.assertNotIn('private-fixture-marker', json.dumps([health, perf]))

    def test_known_labels_and_direct_recording(self):
        for label in ('base', 'off', 'low', 'medium', 'high', 'xhigh', 'none'):
            self.assertEqual(RequestMetrics().result(label, True)['effort'], label)
        req, label = prepare({'model': 'qwen-max', 'messages': [{'role': 'user', 'content': 'fixture'}],
                              'reasoning_effort': 'high'}, 'strata')
        self.assertEqual((req['reasoning_effort'], label), ('high', 'high'))
        state = State()
        state.record({'private-fixture-marker': 'secret'}, 1, True, RequestMetrics())
        self.assertEqual(state.last['effort'], 'other')
        self.assertEqual(state.history.summary()['last']['effort'], 'other')


if __name__ == '__main__':
    unittest.main()
