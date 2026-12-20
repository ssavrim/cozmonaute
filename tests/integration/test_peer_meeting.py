from cozmonaute import i18n
import errno
import select
import socket
import unittest
from unittest.mock import patch

from cozmonaute import peer_meeting as r
from support.peer_meeting import PRESENCE, WALL


class UDPTests(unittest.TestCase):
    def tearDown(self):
        i18n.set_language('en')

    def endpoints(self):
        # Only ports allocated to this worktree are used, including raw senders.
        for port in range(41020, 41038, 2):
            a = r.UDPTransport('127.0.0.1', port, ('127.0.0.1', port + 1))
            b = r.UDPTransport('127.0.0.1', port + 1, ('127.0.0.1', port))
            try:
                a.start()
                b.start()
            except r.ProtocolError as failure:
                a.stop()
                b.stop()
                exc = failure.__cause__
                if not isinstance(exc, OSError):
                    raise
                if exc.errno in (errno.EPERM, errno.EACCES, errno.EAFNOSUPPORT, errno.EPROTONOSUPPORT):
                    self.skipTest('UDP loopback forbidden in this environment: ' + str(exc))
                if exc.errno == errno.EADDRINUSE:
                    continue
                raise
            self.addCleanup(a.stop)
            self.addCleanup(b.stop)
            return a, b
        self.fail('No free port pair in range 41020–41039')

    def wait_poll(self, transport):
        select.select([transport._socket], [], [], .5)
        return transport.poll()

    def test_invalid_interfaces_and_no_socket_until_explicit_start(self):
        for address in ('0.0.0.0', '255.255.255.255', '224.0.0.1', '8.8.8.8', 'localhost', '::',
                        '192.0.2.255', '172.31.1.1', '172.31.1.42', '172.31.1.254'):
            for bind, peer in ((address, '127.0.0.1'), ('127.0.0.1', address)):
                with self.subTest(bind=bind, peer=peer), self.assertRaises(r.ProtocolError) as caught:
                    r.UDPTransport(bind, 41020, (peer, 41021))
                self.assertEqual(caught.exception.code, 'interface')
        with self.assertRaises(r.ProtocolError):
            r.UDPTransport('127.0.0.1', 41020, ('0.0.0.0', 41021))
        with patch.object(socket, 'socket') as create_socket:
            transport = r.UDPTransport('127.0.0.1', 41020, ('127.0.0.1', 41021))
            create_socket.assert_not_called()
        self.assertFalse(transport.enabled)
        self.assertIsNone(transport.address)
        for method, args in ((transport.send, (b'hi',)), (transport.poll, ())):
            with self.assertRaises(r.ProtocolError) as caught:
                method(*args)
            self.assertEqual(caught.exception.code, 'off')
        transport.stop()

    def test_specific_loopback_binding_signed_roundtrip_and_off_switch(self):
        a, b = self.endpoints()
        pa = r.start_pairing(enabled=True, entropy=b'a' * 64, now=0)
        pb = r.start_pairing(enabled=True, entropy=b'b' * 64, now=0)
        # Exercise the entire untrusted-to-paired transition on the transport.
        for kind in ('commit', 'reveal', 'confirm'):
            if kind == 'confirm':
                self.assertEqual(pa.code, pb.code)
                pa = r.confirm_pairing(pa, pb.code, now=0)
                pb = r.confirm_pairing(pb, pa.code, now=0)
            a.send(r.pairing_packet(pa, kind, now=0))
            b.send(r.pairing_packet(pb, kind, now=0))
            ar = r.receive_pairing(pa, self.wait_poll(a), now=0)
            br = r.receive_pairing(pb, self.wait_poll(b), now=0)
            self.assertIsNone(ar.error)
            self.assertIsNone(br.error)
            pa, pb = ar.state, br.state
        pa, ca = r.open_channel(pa, now=0)
        pb, cb = r.open_channel(pb, now=0)
        self.assertEqual(a.address[0], '127.0.0.1')
        self.assertIsNone(a.poll())
        ca, raw = r.encode(ca, 'presence', PRESENCE, wall_time=WALL, now=0)
        a.send(raw)
        received = self.wait_poll(b)
        self.assertEqual(received, raw)
        self.assertIsNone(r.receive(cb, received, wall_time=WALL, now=0).error)
        a.stop()
        a.stop()
        self.assertFalse(a.enabled)
        with self.assertRaises(r.ProtocolError):
            a.send(raw)

    def test_transport_localizes_send_failure_without_enabling_a_socket(self):
        transport = r.UDPTransport('127.0.0.1', 41020, ('127.0.0.1', 41021))
        with patch.object(socket, 'socket') as create_socket:
            create_socket.return_value.send.side_effect = OSError(errno.ENETUNREACH, 'unreachable')
            transport.start()
            create_socket.assert_called_once_with(socket.AF_INET, socket.SOCK_DGRAM)
            create_socket.return_value.bind.assert_called_once_with(('127.0.0.1', 41020))
            create_socket.return_value.connect.assert_called_once_with(transport.peer)
            create_socket.return_value.setblocking.assert_called_once_with(False)
            self.addCleanup(transport.stop)
            with self.assertRaises(r.ProtocolError) as caught:
                transport.send(b'hi')
            self.assertEqual(caught.exception.code, 'unreachable')

    def test_bind_failure_is_french_protocol_error_with_original_cause(self):
        i18n.set_language('fr')
        transport = r.UDPTransport('127.0.0.1', 41020, ('127.0.0.1', 41021))
        for error in (errno.EADDRINUSE, errno.EADDRNOTAVAIL, errno.EPERM):
            with self.subTest(error=error), patch.object(socket, 'socket') as create_socket:
                cause = OSError(error, 'system bind failure')
                create_socket.return_value.bind.side_effect = cause
                with self.assertRaises(r.ProtocolError) as caught:
                    transport.start()
                self.assertEqual(caught.exception.code, 'interface')
                self.assertIn('Choisissez une adresse IPv4 locale', str(caught.exception))
                self.assertIs(caught.exception.__cause__, cause)
                create_socket.return_value.close.assert_called_once_with()
                self.assertFalse(transport.enabled)

    def test_transport_size_and_ingress_egress_limits(self):
        a, b = self.endpoints()
        with self.assertRaises(r.ProtocolError) as caught:
            a.send(b'x' * (r.MAX_MESSAGE_BYTES + 1))
        self.assertEqual(caught.exception.code, 'size')
        a._socket.sendto(b'x' * (r.MAX_MESSAGE_BYTES + 100), b.address)
        with self.assertRaises(r.ProtocolError) as caught:
            self.wait_poll(b)
        self.assertEqual(caught.exception.code, 'size')
        with patch.object(r.time, 'monotonic', return_value=100_000_000):
            # Start after any preceding real monotonic timestamps.
            a._egress = r.Budget()
            b._ingress = r.Budget()
            for _ in range(r.MESSAGES_PER_WINDOW):
                a.send(b'ok')
                self.assertEqual(self.wait_poll(b), b'ok')
            with self.assertRaises(r.ProtocolError) as caught:
                a.send(b'ok')
            self.assertEqual(caught.exception.code, 'rate')
            a._socket.sendto(b'ok', b.address)
            with self.assertRaises(r.ProtocolError) as caught:
                self.wait_poll(b)
            self.assertEqual(caught.exception.code, 'rate')

    def test_connected_socket_filters_foreign_flood_before_peer_queue(self):
        a, b = self.endpoints()
        self.assertEqual(b._socket.getpeername(), a.address)
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as foreign:
            foreign.bind(('127.0.0.1', 41019))
            try:
                foreign.sendto(b'foreign', b.address)
            except PermissionError as exc:  # Sandboxes that forbid sending even on loopback.
                self.skipTest('UDP loopback forbidden in this environment: ' + str(exc))
            for _ in range(r.MESSAGES_PER_WINDOW + 4):
                foreign.sendto(b'foreign', b.address)
            a.send(b'peer')
            self.assertEqual(self.wait_poll(b), b'peer')
        self.assertEqual(len(b._ingress.arrivals), 1)
        self.assertIsNone(b.poll())

    def test_poll_localizes_socket_errors_and_preserves_cause(self):
        transport = r.UDPTransport('127.0.0.1', 41020, ('127.0.0.1', 41021))
        with patch.object(socket, 'socket') as create_socket:
            transport.start()
            self.addCleanup(transport.stop)
            for error in (errno.ENETUNREACH, errno.ECONNRESET, errno.EMSGSIZE):
                with self.subTest(error=error):
                    cause = OSError(error, 'system receive failure')
                    create_socket.return_value.recvfrom.side_effect = cause
                    with self.assertRaises(r.ProtocolError) as caught:
                        transport.poll()
                    self.assertEqual(caught.exception.code, 'unreachable')
                    self.assertIs(caught.exception.__cause__, cause)
            self.assertEqual(transport._ingress.arrivals, ())
            create_socket.return_value.recvfrom.side_effect = BlockingIOError()
            self.assertIsNone(transport.poll())


if __name__ == '__main__':
    unittest.main()
