"""Exercise bounded gateway admission without a model or external network."""
import http.client
import socket
import threading
import time
import unittest
from contextlib import ExitStack
from unittest.mock import patch

import qwenmax as q


class AdmissionTests(unittest.TestCase):
    def setUp(self):
        self.state = q.State(local_only=True)
        self.gateway = q.server(self.state, 0)
        self.addCleanup(self.gateway.server_close)
        self.started = threading.Semaphore(0)
        self.finish = self.gateway.finish_request
        original = self.finish

        def finish(request, address):
            self.started.release()
            return original(request, address)

        self.gateway.finish_request = finish
        self.errors = []
        self.gateway.handle_error = lambda *args: self.errors.append('worker error')
        self.worker = threading.Thread(target=self.gateway.serve_forever,
                                       kwargs={'poll_interval': .01}, daemon=True)
        self.worker.start()
        self.addCleanup(self.gateway.shutdown)

    def connect(self):
        return socket.create_connection(('127.0.0.1', self.gateway.server_port), timeout=2)

    def health(self, sock):
        host = f'127.0.0.1:{self.gateway.server_port}'
        sock.sendall(f'GET /health HTTP/1.1\r\nHost: {host}\r\nConnection: close\r\n\r\n'.encode())
        response = http.client.HTTPResponse(sock)
        response.begin()
        response.read()
        return response.status

    def fill(self, stack):
        sockets = []
        for _ in range(16):
            sockets.append(stack.enter_context(self.connect()))
            self.assertTrue(self.started.acquire(timeout=2))
        return sockets

    def test_saturated_server_refuses_without_starting_worker(self):
        with ExitStack() as stack:
            sockets = self.fill(stack)
            for _ in range(5):
                with self.connect() as excess:
                    response = http.client.HTTPResponse(excess)
                    response.begin()
                    self.assertEqual(response.status, 503)
                    self.assertEqual(response.getheader('Connection'), 'close')
                    self.assertEqual(response.getheader('Retry-After'), '1')
                    response.read()
                self.assertFalse(self.started.acquire(blocking=False))
            self.assertEqual(self.health(sockets[0]), 200)
        self.assertEqual(self.errors, [])

    def test_capacity_recovers_after_disconnect(self):
        with ExitStack() as stack:
            self.fill(stack)
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline:
            with self.connect() as sock:
                try:
                    status = self.health(sock)
                except (OSError, http.client.HTTPException):
                    status = 503  # Best-effort rejection may race an unread request.
                if status == 200:
                    break
            time.sleep(.01)
        else:
            self.fail('worker capacity did not recover')
        self.assertEqual(self.errors, [])

    def test_worker_failure_returns_all_slots(self):
        with patch.object(self.gateway, 'finish_request', side_effect=RuntimeError('fixture')):
            with self.connect() as sock:
                self.assertEqual(sock.recv(1), b'')
        self.assertEqual(self.errors, ['worker error'])
        with ExitStack() as stack:
            for _ in range(16):
                self.assertTrue(self.gateway.worker_slots.acquire(timeout=2))
                stack.callback(self.gateway.worker_slots.release)
            self.assertFalse(self.gateway.worker_slots.acquire(blocking=False))
        with self.connect() as sock:
            self.assertEqual(self.health(sock), 200)

    def test_thread_start_failure_returns_slot(self):
        client, accepted = socket.socketpair()
        with client, accepted:
            with patch('threading.Thread.start', side_effect=RuntimeError('fixture')):
                with self.assertRaisesRegex(RuntimeError, 'fixture'):
                    self.gateway.process_request(accepted, ('127.0.0.1', 0))
        with ExitStack() as stack:
            self.fill(stack)


if __name__ == '__main__':
    unittest.main()
