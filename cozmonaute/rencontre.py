"""Exploratory, opt-in I5 protocol; no robot commands or memory/network access in core.

All core transitions return new states. Supply wall time (UTC seconds) for wire
freshness, monotonic time for budgets/deadlines, and fresh secrets.token_bytes(64)
to start_pairing. Keep returned receive states EVEN on rejection: they contain
the consumed ingress budget. Never reset counters with the same keys; after off,
restart or lost state, perform a fresh pairing. UDPTransport is the only I/O.

Pairing: exchange commitments, then reveals, compare the code on BOTH screens,
explicitly confirm on each, exchange confirmations, then open a channel. It is
not a password protocol: the short code authenticates an ephemeral DH transcript.
This experimental protocol requires security review before a public release.
"""

from cozmonaute.i18n import N_
from cozmonaute import i18n
from dataclasses import dataclass, field, replace
import hashlib
import hmac
import ipaddress
import json
import math
import re
import socket
import time
from types import MappingProxyType
from typing import Mapping


VERSION = 1
MAX_MESSAGE_BYTES = 1024
MAX_COUNTER = (1 << 63) - 1
RATE_WINDOW_S = 1.0
MESSAGES_PER_WINDOW = 10
PAIRING_TTL_S = 120.0
MAX_CLOCK_SKEW_S = 30.0
PEER_TIMEOUT_S = 15.0
# Provisional: validate sighting/greeting timing and cooldown on real robots.
SIGHTING_WINDOW_S = 5.0
MAX_SIGHTING_REFERENCES = 64
GREETING_WINDOW_S = 5.0
MEETING_COOLDOWN_S = 60.0
FAMILIAR_MEETINGS = 3

ERRORS = {
    'off': N_('Network meetings are disabled.'),
    'not_paired': N_('The two instances are not paired. Compare the codes and confirm on both sides.'),
    'unreachable': N_('The other instance is not responding; its presence and view of the robot are unconfirmed.'),
    'clock_skew': N_('Message too old or clocks out of sync: check the time on both computers.'),
    'bad_signature': N_("Incorrect signature: message ignored, the other instance's identity is unconfirmed."),
    'replay': N_('Message already received or out of order: ignored.'),
    'size': N_('Network message too large: ignored.'),
    'rate': N_('Too many network messages: wait before trying again.'),
    'invalid': N_('Invalid meeting message: ignored.'),
    'pairing_expired': N_('Pairing expired. Start again and compare the new codes.'),
    'code_mismatch': N_('Codes do not match: cancel this pairing.'),
    'interface': N_('Choose a specific local IPv4 address and local peer; listening on all interfaces is not allowed.'),
}


class ProtocolError(ValueError):
    def __init__(self, code: str):
        self.code = code
        super().__init__(i18n._(ERRORS[code]))


def _require(condition: bool, code: str = 'invalid') -> None:
    if not condition:
        raise ProtocolError(code)


def _number(value: float) -> None:
    _require(type(value) in (int, float) and 0 <= value <= MAX_COUNTER and math.isfinite(value))


def _integer(value: object, minimum: int = 0) -> bool:
    return type(value) is int and minimum <= value <= MAX_COUNTER


def _hex(value: object, length: int) -> bool:
    return isinstance(value, str) and re.fullmatch('[0-9a-f]{%d}' % length, value) is not None


def _json(value: object) -> bytes:
    raw = json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(',', ':'), allow_nan=False).encode('ascii')
    _require(len(raw) <= MAX_MESSAGE_BYTES, 'size')
    return raw


def _unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        _require(key not in result)
        result[key] = value
    return result


def decode(raw: bytes) -> dict:
    """Strict bounded JSON decode; this does NOT authenticate a packet."""
    _require(isinstance(raw, bytes))
    _require(len(raw) <= MAX_MESSAGE_BYTES, 'size')
    try:
        value = json.loads(raw.decode('ascii'), object_pairs_hook=_unique_pairs,
                           parse_constant=lambda _: (_ for _ in ()).throw(ProtocolError('invalid')))
    except (UnicodeError, ValueError, RecursionError) as exc:
        if isinstance(exc, ProtocolError):
            raise
        raise ProtocolError('invalid') from None
    _require(type(value) is dict and type(value.get('v')) is int and value['v'] == VERSION)
    return value


@dataclass(frozen=True)
class Budget:
    arrivals: tuple[float, ...] = ()
    last: float = 0.0

    def consume(self, now: float) -> 'Budget':
        _number(now)
        _require(now >= self.last, 'clock_skew')
        recent = tuple(t for t in self.arrivals if now - t < RATE_WINDOW_S)
        _require(len(recent) < MESSAGES_PER_WINDOW, 'rate')
        return Budget(recent + (now,), now)


# RFC 3526 group 14, fixed safe prime and generator; validate subgroup membership.
_P = int('''FFFFFFFFFFFFFFFFC90FDAA22168C234C4C6628B80DC1CD1
29024E088A67CC74020BBEA63B139B22514A08798E3404DD
EF9519B3CD3A431B302B0A6DF25F14374FE1356D6D51C245
E485B576625E7EC6F44C42E9A637ED6B0BFF5CB6F406B7ED
EE386BFB5A899FA5AE9F24117C4B1FE649286651ECE45B3D
C2007CB8A163BF0598DA48361C55D39A69163FA8FD24CF5F
83655D23DCA3AD961C62F356208552BB9ED529077096966D
670C354E4ABC9804F1746C08CA18217C32905E462E36CE3B
E39E772C180E86039B2783A2EC07A28FB5C55DF06F4C52C9
DE2BCBF6955817183995497CEA956AE515D2261898FA0510
15728E5A8AACAA68FFFFFFFFFFFFFFFF'''.replace('\n', ''), 16)
_Q = (_P - 1) // 2
_DOMAIN = b'cozmonaute-rencontre-v1/'


def _mac(key: bytes, data: bytes) -> bytes:
    return hmac.digest(key, data, 'sha256')


def _expand(prk: bytes, label: bytes) -> bytes:
    # One SHA-256 block of RFC 5869 HKDF-Expand.
    return _mac(prk, _DOMAIN + label + b'\x01')


@dataclass(frozen=True)
class Pairing:
    started: float
    private: int = field(repr=False)
    public: str
    nonce: str
    commitment: str
    peer_commitment: str | None = None
    peer_public: str | None = None
    peer_nonce: str | None = None
    master: bytes = field(default=b'', repr=False)
    code: str | None = None
    local_confirmed: bool = False
    peer_confirmed: bool = False
    enabled: bool = True
    ingress: Budget = field(default_factory=Budget)

    @property
    def paired(self) -> bool:
        return self.enabled and self.local_confirmed and self.peer_confirmed


def _reveal(public: str, nonce: str) -> dict:
    return {'v': VERSION, 'type': 'reveal', 'public': public, 'nonce': nonce}


def start_pairing(*, enabled: bool, entropy: bytes, now: float) -> Pairing:
    """Explicit opt-in. Caller supplies 64 NEW cryptographically random bytes."""
    _require(enabled is True, 'off')
    _number(now)
    _require(isinstance(entropy, bytes) and len(entropy) == 64)
    private = int.from_bytes(entropy[:32], 'big') | (1 << 255)
    public = format(pow(2, private, _P), '0512x')
    nonce = entropy[32:].hex()
    commitment = hashlib.sha256(_DOMAIN + _json(_reveal(public, nonce))).hexdigest()
    return Pairing(now, private, public, nonce, commitment)


def _pairing_live(pairing: Pairing, now: float) -> None:
    _require(pairing.enabled, 'off')
    _number(now)
    _require(0 <= now - pairing.started <= PAIRING_TTL_S, 'pairing_expired')


def pairing_packet(pairing: Pairing, kind: str, *, now: float) -> bytes:
    """Packets can be retransmitted; no reveal before locking a peer commitment."""
    _pairing_live(pairing, now)
    if kind == 'commit':
        return _json({'v': VERSION, 'type': kind, 'commitment': pairing.commitment})
    if kind == 'reveal':
        _require(pairing.peer_commitment is not None, 'not_paired')
        return _json(_reveal(pairing.public, pairing.nonce))
    _require(kind == 'confirm' and pairing.local_confirmed, 'not_paired')
    proof = _mac(pairing.master, _DOMAIN + b'confirm/' + pairing.commitment.encode()).hex()
    return _json({'v': VERSION, 'type': kind, 'proof': proof})


def confirm_pairing(pairing: Pairing, displayed_peer_code: str, *, now: float) -> Pairing:
    """Call ONLY after a person compares both screens; never auto-confirm."""
    _pairing_live(pairing, now)
    _require(pairing.code is not None, 'not_paired')
    _require(isinstance(displayed_peer_code, str) and
             hmac.compare_digest(displayed_peer_code.encode(), pairing.code.encode()), 'code_mismatch')
    return replace(pairing, local_confirmed=True)


@dataclass(frozen=True)
class PairingReception:
    state: Pairing
    error: str | None = None


def receive_pairing(pairing: Pairing, raw: bytes, *, now: float) -> PairingReception:
    """Return updated ingress budget also on malformed/signature failures."""
    updated = pairing
    try:
        _pairing_live(pairing, now)
        updated = replace(pairing, ingress=pairing.ingress.consume(now))
        value = decode(raw)
        kind = value.get('type')
        if kind == 'commit':
            _require(set(value) == {'v', 'type', 'commitment'} and _hex(value['commitment'], 64))
            commitment = value['commitment']
            _require(commitment != pairing.commitment)
            _require(pairing.peer_commitment in (None, commitment))
            updated = replace(updated, peer_commitment=commitment)
        elif kind == 'reveal':
            _require(set(value) == {'v', 'type', 'public', 'nonce'})
            _require(pairing.peer_commitment is not None, 'not_paired')
            public, nonce = value['public'], value['nonce']
            _require(_hex(public, 512) and _hex(nonce, 64))
            commitment = hashlib.sha256(_DOMAIN + _json(value)).hexdigest()
            _require(hmac.compare_digest(commitment, pairing.peer_commitment), 'bad_signature')
            if pairing.master:
                _require((public, nonce) == (pairing.peer_public, pairing.peer_nonce))
            else:
                peer = int(public, 16)
                _require(2 <= peer <= _P - 2 and pow(peer, _Q, _P) == 1)
                _require(public != pairing.public)
                shared = pow(peer, pairing.private, _P).to_bytes(256, 'big')
                transcript = ''.join(sorted((pairing.commitment, commitment))).encode('ascii')
                salt = hashlib.sha256(_DOMAIN + transcript).digest()
                master = _mac(salt, shared)  # HKDF-Extract
                digits = '%08d' % (int.from_bytes(_expand(master, b'code'), 'big') % 100_000_000)
                updated = replace(updated, peer_public=public, peer_nonce=nonce, master=master,
                                  code=digits[:4] + '-' + digits[4:])
        elif kind == 'confirm':
            _require(set(value) == {'v', 'type', 'proof'} and _hex(value['proof'], 64))
            _require(bool(pairing.master), 'not_paired')
            expected = _mac(pairing.master, _DOMAIN + b'confirm/' + pairing.peer_commitment.encode()).hex()
            _require(hmac.compare_digest(expected, value['proof']), 'bad_signature')
            updated = replace(updated, peer_confirmed=True)
        else:
            raise ProtocolError('invalid')
        return PairingReception(updated)
    except ProtocolError as exc:
        return PairingReception(updated, exc.code)


def cancel_pairing(pairing: Pairing) -> Pairing:
    return replace(pairing, enabled=False, private=0, master=b'', code=None,
                   local_confirmed=False, peer_confirmed=False)


@dataclass(frozen=True)
class Channel:
    session: str
    outgoing_key: bytes = field(repr=False)
    incoming_key: bytes = field(repr=False)
    started: float
    enabled: bool = True
    sent: int = 0
    received: int = 0
    last_received: float | None = None
    ingress: Budget = field(default_factory=Budget)
    egress: Budget = field(default_factory=Budget)


def open_channel(pairing: Pairing, *, now: float) -> tuple[Pairing, Channel]:
    """Consume pairing: save the wiped replacement and discard the old state."""
    _pairing_live(pairing, now)
    _require(pairing.paired, 'not_paired')
    outgoing = _expand(pairing.master, b'messages/' + pairing.commitment.encode())
    incoming = _expand(pairing.master, b'messages/' + pairing.peer_commitment.encode())
    session = _expand(pairing.master, b'session').hex()[:32]
    return cancel_pairing(pairing), Channel(session, outgoing, incoming, now)


def disable(channel: Channel) -> Channel:
    """Discard current channel. Resuming requires fresh entropy and pairing."""
    return replace(channel, enabled=False, outgoing_key=b'', incoming_key=b'')


def _payload(kind: str, data: object) -> None:
    _require(type(data) is dict)
    if kind == 'presence':
        _require(set(data) == {'nickname', 'stage', 'mood'})
        name = data['nickname']
        _require(isinstance(name, str) and 1 <= len(name) <= 24 and name == name.strip())
        _require(all(c.isalpha() or c.isdigit() or c in ' -_’' for c in name))
        _require(data['stage'] in ('bebe', 'enfant', 'adulte'))
        _require(data['mood'] in ('neutre', 'joyeux', 'calme', 'curieux', 'fatigue'))
    elif kind == 'seen':
        _require(not data)
    elif kind == 'greeting':
        _require(set(data) == {'local_seen', 'peer_seen'})
        _require(all(_integer(value, 1) for value in data.values()))
    else:
        raise ProtocolError('invalid')


@dataclass(frozen=True)
class Message:
    kind: str
    counter: int
    timestamp_ms: int
    data: Mapping


def encode(channel: Channel, kind: str, data: dict, *, wall_time: float,
           now: float) -> tuple[Channel, bytes]:
    """Sign only whitelisted robot data. Save returned state BEFORE sending."""
    _require(channel.enabled, 'off')
    _number(wall_time)
    _payload(kind, data)
    _require(channel.sent < MAX_COUNTER)
    budget = channel.egress.consume(now)
    body = {'v': VERSION, 'session': channel.session, 'counter': channel.sent + 1,
            'timestamp_ms': int(wall_time * 1000), 'type': kind, 'data': data}
    _require(_integer(body['timestamp_ms']))
    signature = _mac(channel.outgoing_key, _json(body)).hex()
    raw = _json({**body, 'signature': signature})
    return replace(channel, sent=channel.sent + 1, egress=budget), raw


@dataclass(frozen=True)
class Reception:
    state: Channel
    message: Message | None = None
    error: str | None = None


def receive(channel: Channel, raw: bytes, *, wall_time: float, now: float) -> Reception:
    """Verify schema, HMAC, freshness and strictly increasing per-direction counter.

    Invalid traffic consumes ingress budget but NEVER updates replay or liveness
    state. UDP reordering is deliberately dropped; losses never imply a greeting.
    """
    updated = channel
    try:
        _require(channel.enabled, 'off')
        _number(wall_time)
        updated = replace(channel, ingress=channel.ingress.consume(now))
        value = decode(raw)
        _require(set(value) == {'v', 'session', 'counter', 'timestamp_ms', 'type', 'data', 'signature'})
        _require(_hex(value['session'], 32) and _hex(value['signature'], 64))
        _require(_integer(value['counter'], 1) and _integer(value['timestamp_ms']))
        _payload(value['type'], value['data'])
        signature = value.pop('signature')
        expected = _mac(channel.incoming_key, _json(value)).hex()
        _require(hmac.compare_digest(expected, signature) and value['session'] == channel.session,
                 'bad_signature')
        _require(abs(wall_time - value['timestamp_ms'] / 1000) <= MAX_CLOCK_SKEW_S, 'clock_skew')
        _require(value['counter'] > channel.received, 'replay')
        updated = replace(updated, received=value['counter'], last_received=now)
        message = Message(value['type'], value['counter'], value['timestamp_ms'],
                          MappingProxyType(value['data']))
        return Reception(updated, message)
    except ProtocolError as exc:
        return Reception(updated, error=exc.code)


def channel_status(channel: Channel | None, *, now: float) -> str | None:
    _number(now)
    if channel is None:
        return 'not_paired'
    if not channel.enabled:
        return 'off'
    last = channel.started if channel.last_received is None else channel.last_received
    if now < last:
        return 'clock_skew'
    return 'unreachable' if now - last >= PEER_TIMEOUT_S else None


@dataclass(frozen=True)
class Meeting:
    """Caller persists meetings under its own local peer record, never on wire."""
    meetings: int = 0
    phase: str = 'waiting'
    local_seen: int | None = None
    peer_seen: int | None = None
    local_at: float | None = None
    peer_at: float | None = None
    local_sightings: tuple[tuple[int, float], ...] = ()
    peer_sightings: tuple[tuple[int, float], ...] = ()
    local_greeted: bool = False
    peer_greeted: bool = False
    cooldown_until: float = 0.0
    last: float = 0.0

    @property
    def familiar(self) -> bool:
        return self.meetings >= FAMILIAR_MEETINGS


def _clear_meeting(state: Meeting, **changes) -> Meeting:
    return replace(state, local_seen=None, peer_seen=None, local_at=None, peer_at=None,
                   local_sightings=(), peer_sightings=(),
                   local_greeted=False, peer_greeted=False, **changes)


def _sightings(references: tuple[tuple[int, float], ...], now: float,
               counter: int | None = None) -> tuple[tuple[int, float], ...]:
    recent = tuple((c, t) for c, t in references if now - t <= SIGHTING_WINDOW_S)
    if counter is not None and all(c != counter for c, _ in recent):
        recent += ((counter, now),)
    return recent[-MAX_SIGHTING_REFERENCES:]


def greeting_request(state: Meeting) -> dict | None:
    """Intent only. Call tick first, then encode/send and record local_greeting."""
    if state.phase == 'greeting' and not state.local_greeted:
        return {'local_seen': state.local_seen, 'peer_seen': state.peer_seen}
    return None


def meeting_step(state: Meeting, event: str, *, now: float, counter: int | None = None,
                 data: Mapping | None = None) -> Meeting:
    """Pure meeting FSM; peer events MUST come from a successful receive().

    local_seen follows a successfully encoded seen packet; local_greeting follows
    its encoded greeting (not merely an intent). Increment meetings exactly once
    after both greetings. No observation of a person or physical motion is made.
    Stop always clears pending work; only explicit resume leaves stopped state.
    """
    if event == 'stop':
        try:
            _number(now)
        except ProtocolError:
            now = state.last
        return _clear_meeting(state, phase='stopped', last=max(now, state.last))
    _number(now)
    _require(_integer(state.meetings))
    _require(event in ('tick', 'resume', 'local_seen', 'peer_seen',
                       'local_greeting', 'peer_greeting'))
    _require(now >= state.last, 'clock_skew')
    state = replace(state, last=now)
    if state.phase == 'stopped':
        return _clear_meeting(state, phase='waiting') if event == 'resume' else state
    if now < state.cooldown_until:
        return state
    if state.phase == 'cooldown':
        state = _clear_meeting(state, phase='waiting')
    state = replace(state, local_sightings=_sightings(state.local_sightings, now),
                    peer_sightings=_sightings(state.peer_sightings, now))
    if state.phase == 'greeting':
        expired = now - max(state.local_at, state.peer_at) > GREETING_WINDOW_S
    else:
        expired = any(t is not None and now - t > SIGHTING_WINDOW_S for t in (state.local_at, state.peer_at))
    if expired:
        state = replace(_clear_meeting(state, phase='waiting'),
                        local_sightings=state.local_sightings, peer_sightings=state.peer_sightings)
    if event in ('local_seen', 'peer_seen'):
        _require(_integer(counter, 1))
        field_name = 'local_sightings' if event == 'local_seen' else 'peer_sightings'
        state = replace(state, **{field_name: _sightings(getattr(state, field_name), now, counter)})
    if state.phase == 'waiting':
        if state.local_sightings:
            counter, at = state.local_sightings[0]
            state = replace(state, local_seen=counter, local_at=at)
        if state.peer_sightings:
            counter, at = state.peer_sightings[0]
            state = replace(state, peer_seen=counter, peer_at=at)
        if state.local_at is not None and state.peer_at is not None:
            state = replace(state, phase='greeting')
    if event in ('local_greeting', 'peer_greeting') and state.phase == 'greeting':
        expected = {'local_seen': state.local_seen, 'peer_seen': state.peer_seen}
        if event == 'peer_greeting':
            expected = {'local_seen': state.peer_seen, 'peer_seen': state.local_seen}
        if data == expected:
            state = replace(state, **{'local_greeted' if event == 'local_greeting' else 'peer_greeted': True})
        elif event == 'peer_greeting' and not state.peer_greeted and data is not None:
            local = dict(state.local_sightings)
            peer = dict(state.peer_sightings)
            if (set(data) == {'local_seen', 'peer_seen'} and
                    _integer(data['peer_seen'], 1) and _integer(data['local_seen'], 1) and
                    data['peer_seen'] in local and data['local_seen'] in peer):
                # Adopt the peer's valid references and send a matching reply.
                # Lock this choice until replied to, even for crossed greetings.
                state = replace(state, local_seen=data['peer_seen'], peer_seen=data['local_seen'],
                                local_at=local[data['peer_seen']], peer_at=peer[data['local_seen']],
                                local_greeted=False, peer_greeted=True)
    if state.local_greeted and state.peer_greeted:
        state = _clear_meeting(state, phase='cooldown', meetings=min(MAX_COUNTER, state.meetings + 1),
                               cooldown_until=now + MEETING_COOLDOWN_S)
    return state


def _local_address(value: str) -> str:
    try:
        address = ipaddress.IPv4Address(value)
    except (ipaddress.AddressValueError, TypeError):
        raise ProtocolError('interface') from None
    # RFC 1918/loopback only: no wildcard, multicast, broadcast or DNS resolution.
    networks = ('10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16', '127.0.0.0/8')
    _require(any(address in ipaddress.IPv4Network(n) for n in networks), 'interface')
    _require(address not in ipaddress.IPv4Network('172.31.1.0/24'), 'interface')
    _require(int(address) & 255 not in (0, 255), 'interface')
    return str(address)


class UDPTransport:
    """Explicit unicast endpoint, initially off; no threads, discovery or parsing.

    Caller selects the LAN address AND peer endpoint. Binding is address-specific;
    connect() filters other sources in the kernel; it does not authenticate peers.
    no socket exists until start(). Poll at most once per loop iteration. Always
    feed bytes to receive_pairing/receive; the source address is NOT identity.
    stop() closes the socket; caller must also cancel_pairing/disable and Stop FSM.
    """

    def __init__(self, bind_address: str, port: int, peer: tuple[str, int]):
        self.bind_address = _local_address(bind_address)
        _require(type(port) is int and 0 <= port <= 65535, 'interface')
        _require(isinstance(peer, tuple) and len(peer) == 2, 'interface')
        self.peer = (_local_address(peer[0]), peer[1])
        _require(type(peer[1]) is int and 1 <= peer[1] <= 65535, 'interface')
        self.port = port
        self._socket: socket.socket | None = None
        self._ingress = Budget()
        self._egress = Budget()

    @property
    def enabled(self) -> bool:
        return self._socket is not None

    @property
    def address(self) -> tuple[str, int] | None:
        return self._socket.getsockname() if self._socket else None

    def start(self) -> None:
        if self._socket is not None:
            return
        sock = None
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock.bind((self.bind_address, self.port))
            sock.connect(self.peer)
            sock.setblocking(False)
        except OSError as exc:
            if sock is not None:
                sock.close()
            raise ProtocolError('interface') from exc
        except BaseException:
            if sock is not None:
                sock.close()
            raise
        self._socket = sock

    def stop(self) -> None:
        if self._socket is not None:
            self._socket.close()
            self._socket = None

    def send(self, raw: bytes) -> None:
        _require(self.enabled, 'off')
        self._egress = self._egress.consume(time.monotonic())
        _require(isinstance(raw, bytes))
        _require(len(raw) <= MAX_MESSAGE_BYTES, 'size')
        try:
            self._socket.send(raw)
        except OSError:
            raise ProtocolError('unreachable') from None

    def poll(self) -> bytes | None:
        _require(self.enabled, 'off')
        try:
            raw, address = self._socket.recvfrom(MAX_MESSAGE_BYTES + 1)
        except BlockingIOError:
            return None
        except OSError as exc:
            raise ProtocolError('unreachable') from exc
        if address != self.peer:
            return None
        self._ingress = self._ingress.consume(time.monotonic())
        _require(len(raw) <= MAX_MESSAGE_BYTES, 'size')
        return raw
