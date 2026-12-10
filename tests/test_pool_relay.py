import socket
import unittest

from pool_relay import cancel_on_disconnect


class PoolRelayTest(unittest.TestCase):
    def test_disconnect_reaches_worker_while_waiting_for_headers(self):
        client, downstream = socket.socketpair()
        upstream, worker = socket.socketpair()
        with client, downstream, upstream, worker:
            worker.settimeout(1)
            with cancel_on_disconnect(downstream, upstream) as closed:
                client.close()
                self.assertEqual(worker.recv(1), b"")
                self.assertTrue(closed.is_set())

    def test_success_can_reuse_connected_worker(self):
        client, downstream = socket.socketpair()
        upstream, worker = socket.socketpair()
        with client, downstream, upstream, worker:
            with cancel_on_disconnect(downstream, upstream) as closed:
                upstream.sendall(b"A")
                self.assertEqual(worker.recv(1), b"A")
            upstream.sendall(b"B")
            self.assertEqual(worker.recv(1), b"B")
            self.assertFalse(closed.is_set())
