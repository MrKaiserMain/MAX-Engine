"""Exercise strict SSE JSON validation through the real loopback gateway."""
import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from queue import Queue
import threading
import unittest

from performance import RequestMetrics
from qwenmax import State, dump, server


PREFIX = b'data: {"choices":[{"delta":{"content":"hello"},"finish_reason":null}]}\n\n'
FINISH = b'data: {"choices":[{"delta":{},"finish_reason":"stop"}]}\n\n'
DONE = b'data: [DONE]\n\n'
INVALID = (
    b'{"choices":[],"choices":[]}',
    b'{"usage":{"prompt_tokens":1,"prompt_tokens":2}}',
    b'{"timings":{"prompt_ms":NaN}}',
    b'{"timings":{"prompt_ms":Infinity}}',
    b'{"timings":{"prompt_ms":-Infinity}}',
    b'{"timings":{"prompt_ms":1e999}}',
    b'{"bad":}',
    b'{"bad":"\xff"}',
    '{}'.encode('utf-16'),
    b'[]',
    b'null',
)


class MetricsValidationTests(unittest.TestCase):
    def test_invalid_payloads_do_not_change_metrics(self):
        for raw in INVALID:
            with self.subTest(raw=raw):
                metrics = RequestMetrics()
                self.assertFalse(metrics.observe_payload(raw))
                self.assertTrue(metrics.stream_error)
                self.assertEqual(metrics.usage, {})
                self.assertEqual(metrics.native, {})
                self.assertIsNone(metrics.finish)

    def test_valid_payload_updates_metrics(self):
        metrics = RequestMetrics()
        self.assertTrue(metrics.observe_payload(b'{"usage":{"prompt_tokens":10},"timings":{"prompt_ms":1.25}}'))
        self.assertEqual(metrics.usage, {'prompt_tokens': 10})
        self.assertEqual(metrics.native, {'prompt_ms': 1.25})
        self.assertFalse(metrics.stream_error)

    def test_structured_error_is_valid_json_but_failed_stream(self):
        metrics = RequestMetrics()
        self.assertTrue(metrics.observe_payload(b'{"error":{"message":"backend error"}}'))
        self.assertTrue(metrics.stream_error)


class GatewayValidationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.responses = Queue()

        class Backend(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                self.rfile.read(int(self.headers['Content-Length']))
                raw = cls.responses.get(timeout=5)
                self.send_response(200)
                self.send_header('Content-Type', 'text/event-stream')
                self.send_header('Content-Length', str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

        cls.backend = ThreadingHTTPServer(('127.0.0.1', 0), Backend)
        cls.gateway = server(State(cls.backend.server_port), 0)
        for srv in (cls.backend, cls.gateway):
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            cls.addClassCleanup(srv.server_close)
            cls.addClassCleanup(srv.shutdown)

    def request(self, upstream, expected, ok):
        self.responses.put(upstream)
        conn = http.client.HTTPConnection('127.0.0.1', self.gateway.server_port, timeout=5)
        try:
            conn.request('POST', '/v1/chat/completions', dump({
                'model': 'qwen-base', 'messages': [{'role': 'user', 'content': 'fixture'}],
                'stream': True,
            }), {'Content-Type': 'application/json'})
            response = conn.getresponse()
            self.assertEqual(response.status, 200)
            raw = response.read()
        finally:
            conn.close()
        state = self.gateway.state
        self.assertTrue(state.gate.acquire(timeout=5), 'gateway failed to release inference gate')
        try:
            self.assertFalse(state.generating.is_set())
            self.assertEqual(state.history.summary()['last']['ok'], ok)
            self.assertEqual(raw, expected)
        finally:
            state.gate.release()

    def test_valid_stream_is_byte_identical(self):
        raw = b'\xef\xbb\xbf: ready\r\n\r\n' + PREFIX + FINISH + DONE
        self.request(raw, raw, True)

    def test_invalid_json_never_reaches_client(self):
        for raw in INVALID:
            with self.subTest(raw=raw):
                self.request(PREFIX + b'data: ' + raw + b'\n\n' + FINISH + DONE, PREFIX, False)

    def test_invalid_json_after_finish_never_gets_done(self):
        self.request(PREFIX + FINISH + b'data: {"x":NaN}\n\n' + DONE, PREFIX + FINISH, False)

    def test_structured_upstream_error_still_forwarded(self):
        error = b'data: {"error":{"message":"backend error"}}\n\n'
        self.request(PREFIX + error + DONE, PREFIX + error, False)

    def test_missing_finish_never_gets_done(self):
        self.request(PREFIX + DONE, PREFIX, False)

    def test_successful_request_after_failed_stream(self):
        self.request(PREFIX + b'data: bad json\n\n', PREFIX, False)
        raw = PREFIX + FINISH + DONE
        self.request(raw, raw, True)


if __name__ == '__main__':
    unittest.main()
