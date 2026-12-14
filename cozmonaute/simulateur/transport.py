"""Robot side of the PyCozmo UDP transport.

PyCozmo's client opens a session with a RESET frame and expects the robot to
answer with a Connect packet. After that, both sides exchange frames that
carry packets:

- reliable packets (commands, Connect, Disconnect) are numbered, kept until
  the peer acknowledges them and resent otherwise;
- out-of-band packets (events such as RobotState or ImageChunk, pings) carry
  no sequence number and are delivered at once.

Each frame acknowledges the last reliable packet received in order. The frame
layout and the packet classes are PyCozmo's own (pycozmo.frame,
pycozmo.protocol_encoder), so the bytes are exactly what the client decodes.
"""
import select
import socket
import threading
import time
from collections import deque

from pycozmo import protocol_encoder
from pycozmo.frame import Frame
from pycozmo.protocol_ast import FrameType, PacketType
from pycozmo.protocol_declaration import MAX_FRAME_PAYLOAD_SIZE, MAX_SEQ, OOB_SEQ
from pycozmo.window import ReceiveWindow, SendWindow
from ..cube_slots import SetPropSlot

ROBOT_PORT = 5551
WINDOW_SIZE = 62            # PyCozmo's window on both sides
RESEND_AFTER = 0.1          # seconds without acknowledgement before a resend
PEER_TIMEOUT = 5.0          # the client pings every 0.5 s: silence this long ends the session


class SlotFrame(Frame):
    """Decode 0x05 locally without changing PyCozmo's global packet registry."""

    @classmethod
    def _decode_packet(cls, pkt_type, pkt_len, reader):
        if (pkt_type == PacketType.COMMAND and pkt_len == 6
                and reader.buffer[reader.tell()] == 0x05):
            reader.read('B')
            return SetPropSlot.from_reader(reader)
        return super()._decode_packet(pkt_type, pkt_len, reader)


def _packet_size(pkt):
    """Bytes the packet takes in a frame (see Frame._encode_packet)."""
    return len(pkt) + (4 if pkt.id is not None else 3)


class RobotTransport:
    """Reliable UDP endpoint bound to (host, port), serving one client at a time.

    ``on_connect()``, ``on_packet(pkt)`` and ``on_disconnect(reason)`` are called
    from the thread that calls ``poll()``.
    """

    def __init__(self, host='127.0.0.1', port=ROBOT_PORT, on_connect=None, on_packet=None, on_disconnect=None):
        self.address = (host, port)
        self.on_connect = on_connect or (lambda: None)
        self.on_packet = on_packet or (lambda pkt: None)
        self.on_disconnect = on_disconnect or (lambda reason: None)
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            self.sock.bind(self.address)
        except OSError:
            self.sock.close()
            raise
        self.sock.setblocking(False)
        self.lock = threading.Lock()
        self.peer = None
        self.last_heard = 0.0
        self.frames_in = self.frames_out = self.resends = self.discarded = 0
        self._reset_windows()

    def _reset_windows(self):
        self.recv_window = ReceiveWindow(16, size=WINDOW_SIZE, max_seq=MAX_SEQ)
        self.received_any = False
        self.send_window = SendWindow(16, size=WINDOW_SIZE, max_seq=MAX_SEQ)
        self.sent_at = {}
        self.pending = deque()        # reliable packets waiting for room in the send window
        self.events = []              # out-of-band packets for the next flush
        self.need_ack = False

    @property
    def connected(self):
        return self.peer is not None

    def close(self):
        try:
            self.sock.close()
        except OSError:
            pass

    # --- Sending ------------------------------------------------------------

    def send(self, pkt):
        """Queue a packet for the next flush; dropped when no client is connected."""
        with self.lock:
            if self.peer is None:
                return False
            if pkt.is_oob():
                self.events.append(pkt)
            else:
                self.pending.append(pkt)
            return True

    def _ack_value(self):
        if not self.received_any:
            return OOB_SEQ
        return (self.recv_window.expected_seq - 1) % MAX_SEQ

    def _last_sent_seq(self):
        return (self.send_window.next_seq - 1) % MAX_SEQ if self.send_window.next_seq else OOB_SEQ

    def flush(self, now=None):
        """Send what is queued: due resends, new reliable packets, events, or a bare acknowledgement."""
        now = time.monotonic() if now is None else now
        with self.lock:
            if self.peer is None:
                return
            peer = self.peer
            fresh = []
            while self.pending and not self.send_window.is_full():
                pkt = self.pending.popleft()
                seq = self.send_window.put(pkt)
                self.sent_at[seq] = now
                fresh.append((seq, pkt))
            unacked = self.send_window.get()
            oldest = self.sent_at.get(unacked[0][0]) if unacked else None
            if unacked and oldest is not None and now - oldest >= RESEND_AFTER and len(unacked) > len(fresh):
                reliable = unacked
                self.resends += len(unacked) - len(fresh)
                for seq, _ in unacked:
                    self.sent_at[seq] = now
            else:
                reliable = fresh
            events, self.events = self.events, []
            if not reliable and not events and not self.need_ack:
                return
            self.need_ack = False
            ack = self._ack_value()
            next_seq = self.send_window.next_seq
        for frame in self._frames(reliable, events, ack, next_seq):
            self._send_raw(frame.to_bytes(), peer)

    @staticmethod
    def _frames(reliable, events, ack, next_seq):
        """Frames of at most MAX_FRAME_PAYLOAD_SIZE: the reliable packets in order, then the events."""
        frames = []
        current, size, first, last = [], 0, None, None

        def close():
            if first is None:
                start = next_seq
                seq = (start - 1) if start else OOB_SEQ
            else:
                start, seq = first, last
            frames.append(Frame(FrameType.ROBOT, start, seq, ack, current))

        for seq, pkt in reliable:
            pkt_size = _packet_size(pkt)
            if current and size + pkt_size >= MAX_FRAME_PAYLOAD_SIZE:
                close()
                current, size, first = [], 0, None
            if first is None:
                first = seq
            last = seq
            current.append(pkt)
            size += pkt_size
        for pkt in events:
            pkt_size = _packet_size(pkt)
            if current and size + pkt_size >= MAX_FRAME_PAYLOAD_SIZE:
                close()
                # Events only from here on: the frame starts after the last reliable packet.
                current, size, first = [], 0, None
            current.append(pkt)
            size += pkt_size
        close()
        return frames

    def _send_raw(self, raw, peer):
        try:
            self.sock.sendto(raw, peer)
            self.frames_out += 1
        except OSError:
            # Port unreachable after the client went away, or a full buffer: the
            # reliable packets are resent, the events are simply lost.
            self.discarded += 1

    # --- Receiving ----------------------------------------------------------

    def poll(self, timeout):
        """Wait up to ``timeout`` seconds for datagrams and handle all that arrived."""
        try:
            ready, _, _ = select.select((self.sock,), (), (), max(0.0, timeout))
        except (OSError, ValueError):
            return
        if not ready:
            self._check_timeout()
            return
        for _ in range(256):
            try:
                raw, address = self.sock.recvfrom(4096)
            except BlockingIOError:
                break
            except OSError:
                # ICMP errors of earlier sends surface here on Linux.
                continue
            self._handle_datagram(raw, address)
        self._check_timeout()

    def _check_timeout(self):
        if self.peer is not None and time.monotonic() - self.last_heard > PEER_TIMEOUT:
            self._disconnect('timeout')

    def _handle_datagram(self, raw, address):
        try:
            frame = SlotFrame.from_bytes(raw)
        except Exception:
            self.discarded += 1
            return
        self.frames_in += 1
        if frame.type == FrameType.RESET:
            self._handle_reset(address)
            return
        if self.peer is None or address != self.peer:
            self.discarded += 1
            return
        self.last_heard = time.monotonic()
        if frame.type == FrameType.FIN:
            self._disconnect('fin')
            return
        with self.lock:
            self.send_window.acknowledge(frame.ack)
            for seq in [s for s in self.sent_at if not self._unacked(s)]:
                del self.sent_at[seq]
        if frame.type == FrameType.PING:
            for pkt in frame.pkts:
                if isinstance(pkt, protocol_encoder.Ping):
                    self._answer_ping(pkt)
            return
        deliver = []
        with self.lock:
            for pkt in frame.pkts:
                if isinstance(pkt, protocol_encoder.Disconnect):
                    deliver.append(pkt)
                    break
                if pkt.is_oob():
                    deliver.append(pkt)
                else:
                    self.recv_window.put(pkt.seq, pkt)
                    self.need_ack = True
            while True:
                pkt = self.recv_window.get()
                if pkt is None:
                    break
                self.received_any = True
                deliver.append(pkt)
        for pkt in deliver:
            if isinstance(pkt, protocol_encoder.Disconnect):
                self._disconnect('disconnect')
                return
            if isinstance(pkt, protocol_encoder.Ping):
                self._answer_ping(pkt)
                continue
            self.on_packet(pkt)

    def _unacked(self, seq):
        window = self.send_window
        return not window.is_out_of_order(seq) and seq != window.next_seq

    def _answer_ping(self, pkt):
        with self.lock:
            peer, ack, seq = self.peer, self._ack_value(), self._last_sent_seq()
        if peer is None:
            return
        reply = protocol_encoder.Ping(time_sent_ms=pkt.time_sent_ms, counter=pkt.counter, last=pkt.last,
                                      unknown=pkt.unknown)
        self._send_raw(Frame(FrameType.PING, seq, seq, ack, [reply]).to_bytes(), peer)

    def _handle_reset(self, address):
        previous = self.peer
        with self.lock:
            self._reset_windows()
            self.peer = address
            self.last_heard = time.monotonic()
            self.pending.append(protocol_encoder.Connect())
        if previous is not None:
            self.on_disconnect('replaced')
        self.flush()
        self.on_connect()

    def _disconnect(self, reason):
        with self.lock:
            if self.peer is None:
                return
            self.peer = None
            self._reset_windows()
        self.on_disconnect(reason)
