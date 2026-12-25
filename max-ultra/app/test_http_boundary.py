"""Local HTTP boundary and inference lifecycle regression tests."""
import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import socket
import threading
import unittest
from unittest.mock import patch

from qwenmax import State, dump, server


BODY = b'{"model":"qwen-base","messages":[{"role":"user","content":"hello"}]}'
COMPLETION = b'{"choices":[{"message":{"content":"ok"},"finish_reason":"stop"}]}'


class Backend(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        self.server.requests.append(self.rfile.read(int(self.headers['Content-Length'])))
        self.server.sessions.append(self.headers.get('x-session-id'))
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(COMPLETION)))
        self.end_headers()
        self.wfile.write(COMPLETION)


class HTTPBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.backend = ThreadingHTTPServer(('127.0.0.1', 0), Backend)
        self.backend.requests = []
        self.backend.sessions = []
        self.state = State(self.backend.server_port, token='secret')
        self.gateway = server(self.state, 0)
        self.errors = []
        self.gateway.handle_error = lambda *args: self.errors.append('handler error')
        for srv in (self.backend, self.gateway):
            threading.Thread(target=srv.serve_forever, kwargs={'poll_interval': .01}, daemon=True).start()
            self.addCleanup(srv.server_close)
            self.addCleanup(srv.shutdown)
        self.host = f'127.0.0.1:{self.gateway.server_port}'.encode()

    def request(self, method=b'POST', path=b'/v1/chat/completions', body=BODY,
                extra=(), host=None, auth=None, lengths=None, types=None):
        headers = [(b'Host', self.host)] if host is None else [(b'Host', h) for h in host]
        headers += [(b'Authorization', b'Bearer secret')] if auth is None else [(b'Authorization', h) for h in auth]
        if method == b'POST':
            headers += [(b'Content-Type', h) for h in (types if types is not None else [b'application/json'])]
            headers += [(b'Content-Length', h) for h in (lengths if lengths is not None else [str(len(body)).encode()])]
        headers += list(extra)
        request = method + b' ' + path + b' HTTP/1.1\r\n'
        request += b''.join(k + b': ' + v + b'\r\n' for k, v in headers) + b'\r\n'
        with socket.create_connection(('127.0.0.1', self.gateway.server_port), timeout=3) as sock:
            sock.sendall(request + (body if method == b'POST' else b''))
            sock.shutdown(socket.SHUT_WR)
            response = http.client.HTTPResponse(sock)
            response.begin()
            return response.status, response.read()

    def rejected(self, status, **kwargs):
        before = len(self.backend.requests)
        code, raw = self.request(**kwargs)
        self.assertEqual(code, status, raw)
        self.assertIn('error', json.loads(raw))
        self.assertEqual(len(self.backend.requests), before)
        self.assertEqual(self.errors, [])

    def available(self):
        self.assertTrue(self.state.gate.acquire(timeout=1), 'inference gate leaked')
        try:
            self.assertFalse(self.state.generating.is_set())
        finally:
            self.state.gate.release()

    def test_non_ascii_authorization(self):
        self.rejected(401, auth=[b'Bearer \xff'])
        self.rejected(401, method=b'GET', path=b'/v1/models', auth=[b'Bearer \xff'])

    def test_duplicate_authorization(self):
        self.rejected(401, auth=[b'Bearer secret', b'Bearer wrong'])
        self.rejected(401, auth=[b'Bearer secret', b'Bearer secret'])

    def test_duplicate_host(self):
        self.rejected(403, host=[self.host, b'foreign.example'])
        self.rejected(403, host=[self.host, self.host])

    def test_duplicate_origin(self):
        self.rejected(403, extra=[(b'Origin', b'http://' + self.host), (b'Origin', b'https://foreign.example')])
        self.rejected(403, extra=[(b'Origin', b'http://' + self.host)] * 2)

    def test_ambiguous_request_framing(self):
        length = str(len(BODY)).encode()
        for kwargs in ({'lengths': [length, length]}, {'lengths': []},
                       {'extra': [(b'Transfer-Encoding', b'')]},
                       {'extra': [(b'Transfer-Encoding', b'chunked')]},
                       {'types': [b'application/json', b'text/plain']}):
            with self.subTest(kwargs=kwargs):
                self.rejected(400, **kwargs)

    def test_non_decimal_content_length(self):
        n = str(len(BODY)).encode()
        for value in (b'+' + n, n[:1] + b'_' + n[1:], b'-1', b'1, 1', b'1\t1'):
            with self.subTest(value=value):
                self.rejected(400, lengths=[value])

    def test_valid_length_and_origin(self):
        status, raw = self.request(lengths=[b'00' + str(len(BODY)).encode()],
                                   extra=[(b'Origin', b'http://' + self.host)])
        self.assertEqual((status, raw), (200, COMPLETION))
        self.available()

    def test_content_length_whitespace_and_large_decimal(self):
        n = str(len(BODY)).encode()
        for value in (b'\t' + n + b' \t', b'0' * 5000 + n):
            with self.subTest(length=len(value)):
                self.assertEqual(self.request(lengths=[value]), (200, COMPLETION))
        self.rejected(413, lengths=[b'9' * 5000])

    def test_busy_request_not_serialized(self):
        self.assertTrue(self.state.gate.acquire(timeout=1))
        try:
            with patch('qwenmax.dump', wraps=dump) as encode:
                self.assertEqual(self.request()[0], 429)
                self.assertEqual(encode.call_count, 1)  # Only the error response is encoded.
        finally:
            self.state.gate.release()

    def test_required_headers_and_limits(self):
        self.rejected(403, host=[])
        self.rejected(401, auth=[])
        self.rejected(415, types=[])
        self.rejected(415, types=[b'text/plain'])
        self.rejected(413, body=b'')
        self.rejected(413, lengths=[b'8388609'])

    def test_valid_utf8_and_query_string(self):
        body = BODY.replace(b'hello', 'Привет 🌍'.encode())
        status, raw = self.request(body=body, path=b'/v1/chat/completions?fixture=1',
                                   types=[b'application/json; charset=utf-8'])
        self.assertEqual((status, raw), (200, COMPLETION))
        self.assertEqual(json.loads(self.backend.requests[-1])['messages'][0]['content'], 'Привет 🌍')
        self.available()

    def test_session_affinity_is_unambiguous(self):
        self.assertEqual(self.request(extra=[(b'x-session-id', b'session:abc')])[0], 200)
        self.assertEqual(self.request(extra=[(b'x-session-id', b'a'), (b'x-session-id', b'b')])[0], 200)
        self.assertEqual(self.request(extra=[(b'x-session-id', b'bad value')])[0], 200)
        self.assertEqual(self.backend.sessions, ['session:abc', None, None])

    def test_no_token_mode(self):
        self.state.token = ''
        self.assertEqual(self.request(auth=[])[0], 200)
        self.available()

    def test_utf8_request_only(self):
        self.rejected(400, body=BODY.decode().encode('utf-16'))
        self.rejected(400, body=BODY.decode().encode('utf-32'))
        self.rejected(400, body=BODY.replace(b'hello', b'\\ud800'))
        self.rejected(400, body=BODY.replace(b'hello', b'\xff'))
        self.available()
        self.assertEqual(self.request()[0], 200)

    def test_origin_form_target(self):
        for method in (b'GET', b'POST'):
            for path in (b'http://[bad', b'http://' + self.host + b'/health'):
                with self.subTest(method=method, path=path):
                    self.rejected(400, method=method, path=path)

    def test_connection_creation_failure_recovers(self):
        with patch.object(self.state, 'connect', side_effect=OSError('fixture')):
            self.assertEqual(self.request()[0], 502)
            self.available()
        self.assertEqual(self.request()[0], 200)
        self.available()
        self.assertEqual(self.errors, [])

    def test_record_failure_cannot_leak_gate(self):
        with patch.object(self.state, 'record', side_effect=RuntimeError('fixture')):
            self.assertEqual(self.request()[0], 200)
            self.available()
        self.assertEqual(self.request()[0], 200)
        self.available()

    def test_close_failure_cannot_leak_gate(self):
        class FailedConnection:
            def request(self, *args, **kwargs):
                raise OSError('fixture request failure')

            def close(self):
                raise OSError('fixture close failure')

        with patch.object(self.state, 'connect', return_value=FailedConnection()):
            self.assertEqual(self.request()[0], 502)
            self.available()
        self.assertEqual(self.request()[0], 200)
        self.available()


if __name__ == '__main__':
    unittest.main()
