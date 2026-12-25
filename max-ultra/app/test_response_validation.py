"""Validate complete HTTP responses before exposing them through the gateway."""
import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from queue import Queue
import threading
import unittest

from qwenmax import State, dump, server


VALID = b'{"choices":[{"message":{"content":"ok"},"finish_reason":"stop"}]}'
TOOL = b'{"choices":[{"message":{"content":null,"tool_calls":[{"id":"call","type":"function","function":{"name":"calculate","arguments":"{}"}}]},"finish_reason":"tool_calls"}]}'


class ResponseValidationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.responses = Queue()

        class Backend(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                self.rfile.read(int(self.headers['Content-Length']))
                status, content_type, raw, length = cls.responses.get(timeout=5)
                self.send_response(status)
                if content_type is not None:
                    self.send_header('Content-Type', content_type)
                if length is not None:
                    self.send_header('Content-Length', str(length))
                self.end_headers()
                self.wfile.write(raw)

        cls.backend = ThreadingHTTPServer(('127.0.0.1', 0), Backend)
        cls.state = State(cls.backend.server_port)
        cls.gateway = server(cls.state, 0)
        for srv in (cls.backend, cls.gateway):
            threading.Thread(target=srv.serve_forever, kwargs={'poll_interval': .01}, daemon=True).start()
            cls.addClassCleanup(srv.server_close)
            cls.addClassCleanup(srv.shutdown)

    def request(self, raw, *, status=200, content_type='application/json', length=-1, stream=False,
                ultra=False, prompt='fixture', preceding=()):
        for frame in preceding:
            self.responses.put((200, 'application/json', frame, len(frame)))
        self.responses.put((status, content_type, raw, len(raw) if length == -1 else length))
        conn = http.client.HTTPConnection('127.0.0.1', self.gateway.server_port, timeout=5)
        try:
            conn.request('POST', '/v1/ultra/chat' if ultra else '/v1/chat/completions', dump({
                'model': 'qwen-max' if ultra else 'qwen-base', 'messages': [{'role': 'user', 'content': prompt}], 'stream': stream,
            }), {'Content-Type': 'application/json'})
            response = conn.getresponse()
            result = (response.status, response.read(), response.getheader('Content-Type'))
        finally:
            conn.close()
        self.assertTrue(self.state.gate.acquire(timeout=5), 'inference gate leaked')
        try:
            self.assertFalse(self.state.generating.is_set())
            metrics = self.state.history.summary()['last']
        finally:
            self.state.gate.release()
        return result, metrics

    def reject(self, raw, **kwargs):
        (status, data, content_type), metrics = self.request(raw, **kwargs)
        self.assertEqual(status, 502, data[:300])
        self.assertIn('error', json.loads(data))
        self.assertEqual(content_type, 'application/json; charset=utf-8')
        self.assertFalse(metrics['ok'])

    def test_valid_completion_is_byte_identical(self):
        for raw in (VALID, TOOL, VALID.replace(b'ok', 'Привет 🌍'.encode())):
            with self.subTest(raw=raw):
                (status, data, ct), metrics = self.request(raw)
                self.assertEqual((status, data), (200, raw))
                self.assertTrue(metrics['ok'])
                self.assertTrue(ct.startswith('application/json'))

    def test_missing_content_type_and_close_delimited_response(self):
        (status, data, _), metrics = self.request(VALID, content_type=None, length=None)
        self.assertEqual((status, data), (200, VALID))
        self.assertTrue(metrics['ok'])

    def test_invalid_json_never_receives_success(self):
        for raw in (b'{"choices":[],"choices":[]}', b'{"x":NaN}', b'{"x":1e999}',
                    b'{"x":"\xff"}', VALID.decode().encode('utf-16'), b'[]', b'null', b'{'):
            with self.subTest(raw=raw):
                self.reject(raw)

    def test_incomplete_completion_never_receives_success(self):
        for raw in (b'{}', b'{"choices":[]}', b'{"error":{"message":"failed"}}',
                    b'{"choices":[{"message":{"content":"partial"},"finish_reason":null}]}',
                    b'{"choices":[{"delta":{"content":"partial"},"finish_reason":"stop"}]}',
                    b'{"choices":[{"message":{},"finish_reason":"unknown"}]}'):
            with self.subTest(raw=raw):
                self.reject(raw)

    def test_truncated_content_length_rejected_even_for_valid_json(self):
        self.reject(VALID, length=len(VALID)+20)

    def test_invalid_content_type_never_reaches_client(self):
        for ct in ('text/html', 'text/html; x=text/event-stream', 'application/notjson'):
            with self.subTest(ct=ct):
                self.reject(b'<html>invalid</html>', content_type=ct, stream=True)

    def test_valid_upstream_error_preserves_status_and_bytes(self):
        raw = b'{"error":{"message":"engine busy"}}'
        (status, data, _), metrics = self.request(raw, status=429)
        self.assertEqual((status, data), (429, raw))
        self.assertFalse(metrics['ok'])

    def test_invalid_upstream_error_is_normalized(self):
        self.reject(b'<html>error</html>', status=500, content_type='text/html')
        self.reject(b'{"error":NaN}', status=500)

    def test_ultra_rejects_malformed_transport_or_json(self):
        for raw, kwargs in ((VALID, {'length': len(VALID)+20}),
                            (VALID, {'content_type': 'text/html'}),
                            (VALID.decode().encode('utf-16'), {}),
                            (b'{"choices":[],"choices":[]}', {})):
            with self.subTest(kwargs=kwargs):
                self.reject(raw, ultra=True, **kwargs)

    def test_ultra_rejects_invalid_final_encoding(self):
        self.reject(VALID.replace(b'ok', b'\\ud800'), ultra=True)

    def test_ultra_rejects_truncated_second_tool_round(self):
        call = dump({'choices': [{'message': {'role': 'assistant', 'content': None, 'tool_calls': [
            {'id': 'x', 'type': 'function', 'function': {'name': 'calculate', 'arguments': '{"expression":"6*7"}'}}
        ]}, 'finish_reason': 'tool_calls'}]})
        self.reject(VALID, ultra=True, prompt='calculate 6*7', preceding=(call,), length=len(VALID)+20)
        self.assertTrue(self.responses.empty())

    def test_ultra_valid_completion_and_recovery(self):
        self.reject(b'null', ultra=True)
        (status, data, _), metrics = self.request(VALID, ultra=True)
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(data)['choices'][0]['message']['content'], 'ok')
        self.assertEqual(json.loads(data)['qwenmax']['rounds'], 1)
        self.assertTrue(metrics['ok'])

    def test_successful_request_after_rejection(self):
        self.reject(b'{}')
        (status, data, _), metrics = self.request(VALID)
        self.assertEqual((status, data), (200, VALID))
        self.assertTrue(metrics['ok'])


if __name__ == '__main__':
    unittest.main()
