from cozmonaute import i18n
import errno
import hashlib
import hmac
import json
import select
import socket
import unittest
from dataclasses import replace
from unittest.mock import patch

from cozmonaute import peer_meeting as r


WALL = 1_800_000_000.0
PRESENCE = {'nickname': 'Petit robot', 'stage': 'enfant', 'mood': 'curieux'}


def wire(value):
    return json.dumps(value, separators=(',', ':')).encode('ascii')


def pending_pair():
    # Deterministic entropy is for tests only.
    a = r.start_pairing(enabled=True, entropy=hashlib.sha512(b'robot A').digest(), now=0)
    b = r.start_pairing(enabled=True, entropy=hashlib.sha512(b'robot B').digest(), now=0)
    a_commit = r.pairing_packet(a, 'commit', now=0)
    b_commit = r.pairing_packet(b, 'commit', now=0)
    a = r.receive_pairing(a, b_commit, now=0).state
    b = r.receive_pairing(b, a_commit, now=0).state
    a_reveal = r.pairing_packet(a, 'reveal', now=0)
    b_reveal = r.pairing_packet(b, 'reveal', now=0)
    ar = r.receive_pairing(a, b_reveal, now=0)
    br = r.receive_pairing(b, a_reveal, now=0)
    assert ar.error is None and br.error is None, (ar.error, br.error)
    return ar.state, br.state


def confirmed_pair():
    a, b = pending_pair()
    a = r.confirm_pairing(a, b.code, now=0)
    b = r.confirm_pairing(b, a.code, now=0)
    a_confirm = r.pairing_packet(a, 'confirm', now=0)
    b_confirm = r.pairing_packet(b, 'confirm', now=0)
    a = r.receive_pairing(a, b_confirm, now=0).state
    b = r.receive_pairing(b, a_confirm, now=0).state
    assert a.paired and b.paired
    return a, b


class PairingTests(unittest.TestCase):
    def assertError(self, code, function, *args, **kwargs):
        with self.assertRaises(r.ProtocolError) as caught:
            function(*args, **kwargs)
        self.assertEqual(caught.exception.code, code)

    def test_explicit_opt_in_and_entropy_required(self):
        self.assertError('off', r.start_pairing, enabled=False, entropy=b'x' * 64, now=0)
        self.assertError('invalid', r.start_pairing, enabled=True, entropy=b'x' * 8, now=0)
        self.assertEqual(r._P.bit_length(), 2048)

    def test_matching_short_code_does_not_create_automatic_trust(self):
        a, b = pending_pair()
        self.assertRegex(a.code, r'^\d{4}-\d{4}$')
        self.assertEqual(a.code, b.code)
        self.assertEqual(a.master, b.master)
        self.assertFalse(a.paired)
        self.assertError('not_paired', r.open_channel, a, now=0)
        self.assertError('not_paired', r.pairing_packet, a, 'confirm', now=0)
        self.assertError('code_mismatch', r.confirm_pairing, a, '0000-0000', now=0)
        a = r.confirm_pairing(a, b.code, now=0)
        b = r.receive_pairing(b, r.pairing_packet(a, 'confirm', now=0), now=0).state
        self.assertTrue(b.peer_confirmed)
        self.assertFalse(a.paired)
        self.assertFalse(b.paired)
        self.assertError('not_paired', r.open_channel, b, now=0)
        b = r.confirm_pairing(b, a.code, now=0)
        a = r.receive_pairing(a, r.pairing_packet(b, 'confirm', now=0), now=0).state
        self.assertTrue(a.paired)
        self.assertTrue(b.paired)

    def test_commitments_lock_peer_before_reveal_and_cannot_be_replaced(self):
        a = r.start_pairing(enabled=True, entropy=b'a' * 64, now=0)
        b = r.start_pairing(enabled=True, entropy=b'b' * 64, now=0)
        self.assertError('not_paired', r.pairing_packet, a, 'reveal', now=0)
        result = r.receive_pairing(a, wire(r._reveal(b.public, b.nonce)), now=0)
        self.assertEqual(result.error, 'not_paired')
        result = r.receive_pairing(a, r.pairing_packet(b, 'commit', now=0), now=0)
        a = result.state
        self.assertIsNone(result.error)
        result = r.receive_pairing(a, wire({'v': 1, 'type': 'commit', 'commitment': '0' * 64}), now=0)
        self.assertEqual(result.error, 'invalid')
        self.assertEqual(result.state.peer_commitment, b.commitment)
        # Retransmission is idempotent and consumes a budget entry.
        result = r.receive_pairing(a, r.pairing_packet(b, 'commit', now=0), now=0)
        self.assertIsNone(result.error)

    def test_reflection_and_modified_reveal_are_rejected(self):
        a, b = pending_pair()
        own = r.receive_pairing(a, r.pairing_packet(a, 'commit', now=0), now=0)
        self.assertEqual(own.error, 'invalid')
        raw = json.loads(r.pairing_packet(b, 'reveal', now=0))
        raw['nonce'] = '0' * 64
        result = r.receive_pairing(a, wire(raw), now=0)
        self.assertEqual(result.error, 'bad_signature')
        self.assertEqual(result.state.master, a.master)

    def test_degenerate_or_non_subgroup_dh_value_rejected(self):
        a = r.start_pairing(enabled=True, entropy=b'a' * 64, now=0)
        for public in (0, 1, r._P - 1, r._P, r._P - 2):
            reveal = {'v': 1, 'type': 'reveal', 'public': format(public, '0512x'), 'nonce': '0' * 64}
            commitment = hashlib.sha256(r._DOMAIN + r._json(reveal)).hexdigest()
            candidate = replace(a, peer_commitment=commitment)
            result = r.receive_pairing(candidate, wire(reveal), now=0)
            self.assertEqual(result.error, 'invalid')
            self.assertEqual(result.state.master, b'')

    def test_confirmation_is_direction_bound(self):
        a, b = pending_pair()
        a = r.confirm_pairing(a, a.code, now=0)
        reflected = r.receive_pairing(a, r.pairing_packet(a, 'confirm', now=0), now=0)
        self.assertEqual(reflected.error, 'bad_signature')
        self.assertFalse(reflected.state.peer_confirmed)
        damaged = {'v': 1, 'type': 'confirm', 'proof': '0' * 64}
        self.assertEqual(r.receive_pairing(b, wire(damaged), now=0).error, 'bad_signature')

    def test_distinct_pairing_transcripts_produce_distinct_codes_and_keys(self):
        a, _ = pending_pair()
        c = r.start_pairing(enabled=True, entropy=b'c' * 64, now=0)
        # An intermediary must establish its own transcript with A.
        fresh_a = r.start_pairing(enabled=True, entropy=hashlib.sha512(b'robot A').digest(), now=0)
        c = r.receive_pairing(c, r.pairing_packet(fresh_a, 'commit', now=0), now=0).state
        fresh_a = r.receive_pairing(fresh_a, r.pairing_packet(c, 'commit', now=0), now=0).state
        fresh_a = r.receive_pairing(fresh_a, r.pairing_packet(c, 'reveal', now=0), now=0).state
        self.assertNotEqual(a.master, fresh_a.master)
        self.assertNotEqual(a.code, fresh_a.code)

    def test_pairing_deadline_cancel_size_and_invalid_ingress_budget(self):
        a, b = pending_pair()
        raw = r.pairing_packet(b, 'reveal', now=0)
        self.assertEqual(r.receive_pairing(a, raw, now=r.PAIRING_TTL_S + .01).error, 'pairing_expired')
        self.assertError('pairing_expired', r.confirm_pairing, a, a.code, now=r.PAIRING_TTL_S + 1)
        cancelled = r.cancel_pairing(a)
        self.assertEqual(cancelled.master, b'')
        self.assertEqual(cancelled.private, 0)
        self.assertFalse(cancelled.paired)
        self.assertEqual(r.receive_pairing(cancelled, raw, now=0).error, 'off')
        a = replace(a, ingress=r.Budget())
        self.assertEqual(r.receive_pairing(a, b'x' * (r.MAX_MESSAGE_BYTES + 1), now=0).error, 'size')
        for _ in range(r.MESSAGES_PER_WINDOW):
            result = r.receive_pairing(a, b'bad', now=0)
            self.assertEqual(result.error, 'invalid')
            a = result.state
        self.assertEqual(r.receive_pairing(a, raw, now=0).error, 'rate')
        self.assertIsNone(r.receive_pairing(a, raw, now=r.RATE_WINDOW_S).error)

    def test_open_consumes_pairing_and_cannot_reset_channel_counters(self):
        a, b = confirmed_pair()
        a, outgoing = r.open_channel(a, now=0)
        b, incoming = r.open_channel(b, now=0)
        self.assertFalse(a.paired)
        self.assertEqual((a.private, a.master, a.code), (0, b'', None))
        outgoing, raw = r.encode(outgoing, 'seen', {}, wall_time=WALL, now=0)
        received = r.receive(incoming, raw, wall_time=WALL, now=0)
        self.assertIsNone(received.error)
        self.assertEqual(r.receive(received.state, raw, wall_time=WALL, now=0).error, 'replay')
        self.assertError('off', r.open_channel, a, now=1)
        incoming = r.disable(received.state)
        self.assertError('off', r.open_channel, b, now=1)
        self.assertEqual(r.receive(incoming, raw, wall_time=WALL, now=1).error, 'off')


class ChannelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        a, b = confirmed_pair()
        a, cls.a = r.open_channel(a, now=0)
        b, cls.b = r.open_channel(b, now=0)

    def signed(self, body, channel=None):
        body = dict(body)
        body.pop('signature', None)
        key = self.a.outgoing_key if channel is None else channel.outgoing_key
        body['signature'] = hmac.digest(key, r._json(body), 'sha256').hex()
        return wire(body)

    def test_signed_round_trip_and_direction_keys(self):
        a, raw = r.encode(self.a, 'presence', PRESENCE, wall_time=WALL, now=0)
        result = r.receive(self.b, raw, wall_time=WALL, now=.1)
        self.assertIsNone(result.error)
        self.assertEqual(result.message.kind, 'presence')
        self.assertEqual(dict(result.message.data), PRESENCE)
        self.assertEqual(result.message.counter, 1)
        self.assertEqual(result.state.received, 1)
        self.assertEqual(result.state.last_received, .1)
        self.assertEqual(self.b.received, 0)
        self.assertEqual(a.sent, 1)
        self.assertEqual(a.outgoing_key, self.b.incoming_key)
        self.assertNotEqual(a.outgoing_key, a.incoming_key)
        self.assertEqual(r.receive(a, raw, wall_time=WALL, now=0).error, 'bad_signature')
        b, response = r.encode(result.state, 'seen', {}, wall_time=WALL, now=.1)
        self.assertIsNone(r.receive(a, response, wall_time=WALL, now=.2).error)
        with self.assertRaises(TypeError):
            result.message.data['nickname'] = 'other'

    def test_tampering_every_authenticated_field_and_wrong_key(self):
        _, raw = r.encode(self.a, 'presence', PRESENCE, wall_time=WALL, now=0)
        original = json.loads(raw)
        for field, value in (('session', '0' * 32), ('counter', 42), ('timestamp_ms', int(WALL * 1000) + 1),
                             ('data', {**PRESENCE, 'mood': 'calme'}), ('signature', '0' * 64)):
            with self.subTest(field=field):
                result = r.receive(self.b, wire({**original, field: value}), wall_time=WALL, now=0)
                self.assertEqual(result.error, 'bad_signature')
                self.assertEqual(result.state.received, 0)
                self.assertIsNone(result.state.last_received)
        result = r.receive(replace(self.b, incoming_key=b'wrong'), raw, wall_time=WALL, now=0)
        self.assertEqual(result.error, 'bad_signature')

    def test_replay_reordering_and_counter_gaps(self):
        a, one = r.encode(self.a, 'seen', {}, wall_time=WALL, now=0)
        a, two = r.encode(a, 'seen', {}, wall_time=WALL, now=0)
        a, three = r.encode(a, 'seen', {}, wall_time=WALL, now=0)
        b = r.receive(self.b, two, wall_time=WALL, now=0).state
        for raw in (one, two):
            result = r.receive(b, raw, wall_time=WALL, now=0)
            self.assertEqual(result.error, 'replay')
            self.assertEqual(result.state.received, 2)
        self.assertIsNone(r.receive(b, three, wall_time=WALL, now=0).error)
        # An unauthenticated high counter cannot poison replay state.
        forged = json.loads(three)
        forged['counter'] = r.MAX_COUNTER
        bad = r.receive(self.b, wire(forged), wall_time=WALL, now=0)
        self.assertEqual(bad.state.received, 0)
        self.assertIsNone(r.receive(bad.state, one, wall_time=WALL, now=0).error)

    def test_clock_skew_expiry_and_stale_packet_cannot_refresh_liveness(self):
        _, raw = r.encode(self.a, 'seen', {}, wall_time=WALL, now=0)
        for shift in (-r.MAX_CLOCK_SKEW_S - .1, r.MAX_CLOCK_SKEW_S + .1):
            result = r.receive(self.b, raw, wall_time=WALL + shift, now=20)
            self.assertEqual(result.error, 'clock_skew')
            self.assertIsNone(result.state.last_received)
            self.assertEqual(r.channel_status(result.state, now=20), 'unreachable')
        self.assertIsNone(r.receive(self.b, raw, wall_time=WALL + r.MAX_CLOCK_SKEW_S, now=1).error)
        b = r.receive(self.b, raw, wall_time=WALL, now=5).state
        self.assertEqual(r.receive(b, raw, wall_time=WALL, now=4).error, 'clock_skew')

    def test_strict_schema_and_no_personal_data_fields(self):
        for payload in ({**PRESENCE, 'person': 'Alice'}, {**PRESENCE, 'nickname': 'x' * 25},
                        {**PRESENCE, 'nickname': 'x\ny'}, {**PRESENCE, 'nickname': 'nom@example.org'},
                        {**PRESENCE, 'stage': 'personne'}, {**PRESENCE, 'mood': 'secret history'}):
            with self.subTest(payload=payload), self.assertRaises(r.ProtocolError):
                r.encode(self.a, 'presence', payload, wall_time=WALL, now=0)
        for kind, data in (('seen', {'photo': 'data'}), ('memory', {}), ('greeting', {'local_seen': True, 'peer_seen': 1})):
            with self.subTest(kind=kind), self.assertRaises(r.ProtocolError):
                r.encode(self.a, kind, data, wall_time=WALL, now=0)
        _, raw = r.encode(self.a, 'seen', {}, wall_time=WALL, now=0)
        original = json.loads(raw)
        for field, value in (('counter', True), ('counter', -1), ('counter', r.MAX_COUNTER + 1),
                             ('timestamp_ms', True), ('timestamp_ms', float('nan')), ('v', True),
                             ('v', 2), ('data', []), ('data', {'person': 'Alice'}), ('type', 'move')):
            with self.subTest(field=field, value=value):
                result = r.receive(self.b, wire({**original, field: value}), wall_time=WALL, now=0)
                self.assertEqual(result.error, 'invalid')
        injected = self.signed({**original, 'person': 'Alice'})
        self.assertEqual(r.receive(self.b, injected, wall_time=WALL, now=0).error, 'invalid')

    def test_size_ascii_duplicate_keys_nested_json_and_exact_size(self):
        for raw, error in ((b'x' * 1025, 'size'), (b'{"v":1,"v":1}', 'invalid'),
                           (b'{"v":1,"x":NaN}', 'invalid'), (b'\xff', 'invalid'),
                           (b'[]', 'invalid'), (b'{' + b'[' * 500, 'invalid')):
            with self.subTest(error=error):
                self.assertEqual(r.receive(self.b, raw, wall_time=WALL, now=0).error, error)
        _, raw = r.encode(self.a, 'seen', {}, wall_time=WALL, now=0)
        exact = raw + b' ' * (r.MAX_MESSAGE_BYTES - len(raw))
        self.assertIsNone(r.receive(self.b, exact, wall_time=WALL, now=0).error)
        self.assertEqual(r.receive(self.b, exact + b' ', wall_time=WALL, now=0).error, 'size')

    def test_ingress_rate_limits_include_all_invalid_messages(self):
        b = self.b
        for _ in range(r.MESSAGES_PER_WINDOW):
            result = r.receive(b, b'bad', wall_time=WALL, now=0)
            self.assertEqual(result.error, 'invalid')
            b = result.state
        _, raw = r.encode(self.a, 'seen', {}, wall_time=WALL, now=0)
        self.assertEqual(r.receive(b, raw, wall_time=WALL, now=.999).error, 'rate')
        self.assertIsNone(r.receive(b, raw, wall_time=WALL, now=1).error)
        self.assertLessEqual(len(b.ingress.arrivals), r.MESSAGES_PER_WINDOW)

    def test_egress_rate_counter_exhaustion_and_no_restart_with_old_key(self):
        a = self.a
        for _ in range(r.MESSAGES_PER_WINDOW):
            a, _ = r.encode(a, 'seen', {}, wall_time=WALL, now=0)
        with self.assertRaises(r.ProtocolError) as caught:
            r.encode(a, 'seen', {}, wall_time=WALL, now=0)
        self.assertEqual(caught.exception.code, 'rate')
        a, _ = r.encode(a, 'seen', {}, wall_time=WALL, now=1)
        self.assertEqual(a.sent, r.MESSAGES_PER_WINDOW + 1)
        with self.assertRaises(r.ProtocolError):
            r.encode(replace(a, sent=r.MAX_COUNTER), 'seen', {}, wall_time=WALL, now=2)
        old_a, raw = r.encode(self.a, 'seen', {}, wall_time=WALL, now=0)
        # A fresh pairing MUST use fresh entropy; an old packet fails the new session.
        new_b = replace(self.b, incoming_key=b'new-key', session='f' * 32)
        self.assertEqual(r.receive(new_b, raw, wall_time=WALL, now=0).error, 'bad_signature')
        off = r.disable(old_a)
        self.assertEqual(off.outgoing_key, b'')
        self.assertEqual(off.incoming_key, b'')
        with self.assertRaises(r.ProtocolError) as caught:
            r.encode(off, 'seen', {}, wall_time=WALL, now=0)
        self.assertEqual(caught.exception.code, 'off')
        self.assertEqual(r.receive(off, raw, wall_time=WALL, now=0).error, 'off')

    def test_honest_localized_failures_and_unreachable(self):
        self.assertEqual(r.channel_status(None, now=0), 'not_paired')
        self.assertIsNone(r.channel_status(self.a, now=0))
        self.assertEqual(r.channel_status(self.a, now=r.PEER_TIMEOUT_S), 'unreachable')
        self.assertEqual(r.channel_status(r.disable(self.a), now=0), 'off')
        for error in ('not_paired', 'unreachable', 'clock_skew', 'bad_signature'):
            self.assertEqual(str(r.ProtocolError(error)), r.ERRORS[error])
            self.assertGreater(len(r.ERRORS[error]), 20)

    def test_invalid_caller_clocks_fail_closed(self):
        for value in (float('nan'), float('inf'), -1, True, 10 ** 400):
            with self.subTest(value=value):
                result = r.receive(self.b, b'bad', wall_time=value, now=0)
                self.assertEqual(result.error, 'invalid')
                result = r.receive(self.b, b'bad', wall_time=WALL, now=value)
                self.assertEqual(result.error, 'invalid')
                with self.assertRaises(r.ProtocolError):
                    r.encode(self.a, 'seen', {}, wall_time=value, now=0)


class MeetingTests(unittest.TestCase):
    def both_seen(self, state=None, now=0):
        state = r.Meeting() if state is None else state
        state = r.meeting_step(state, 'local_seen', now=now, counter=1)
        return r.meeting_step(state, 'peer_seen', now=now + 1, counter=7)

    def complete(self, state, now):
        state = r.meeting_step(state, 'local_greeting', now=now,
                               data={'local_seen': 1, 'peer_seen': 7})
        return r.meeting_step(state, 'peer_greeting', now=now,
                              data={'local_seen': 7, 'peer_seen': 1})

    def test_both_sightings_and_both_greetings_required(self):
        state = r.meeting_step(r.Meeting(), 'peer_seen', now=0, counter=7)
        self.assertIsNone(r.greeting_request(state))
        state = r.meeting_step(state, 'local_seen', now=1, counter=1)
        self.assertEqual(state.phase, 'greeting')
        self.assertEqual(r.greeting_request(state), {'local_seen': 1, 'peer_seen': 7})
        self.assertEqual(state.meetings, 0)
        state = r.meeting_step(state, 'peer_greeting', now=2, data={'local_seen': 7, 'peer_seen': 1})
        self.assertEqual(state.meetings, 0)
        state = r.meeting_step(state, 'local_greeting', now=2, data=r.greeting_request(state))
        self.assertEqual(state.phase, 'cooldown')
        self.assertEqual(state.meetings, 1)
        self.assertIsNone(r.greeting_request(state))
        self.assertIsNone(state.peer_seen)

    def test_stale_sighting_one_sided_greeting_and_wrong_references(self):
        state = r.meeting_step(r.Meeting(), 'local_seen', now=0, counter=1)
        state = r.meeting_step(state, 'peer_seen', now=r.SIGHTING_WINDOW_S + .1, counter=7)
        self.assertEqual(state.phase, 'waiting')
        self.assertIsNone(state.local_seen)
        state = self.both_seen()
        state = r.meeting_step(state, 'peer_greeting', now=2, data={'local_seen': 8, 'peer_seen': 1})
        self.assertFalse(state.peer_greeted)
        state = r.meeting_step(state, 'local_greeting', now=2, data=r.greeting_request(state))
        self.assertTrue(state.local_greeted)
        state = r.meeting_step(state, 'tick', now=1 + r.GREETING_WINDOW_S + .1)
        self.assertEqual(state.phase, 'waiting')
        self.assertEqual(state.meetings, 0)
        state = r.meeting_step(state, 'peer_greeting', now=8, data={'local_seen': 7, 'peer_seen': 1})
        self.assertEqual(state.meetings, 0)

    def test_cooldown_deduplication_and_caller_restored_familiarity(self):
        state = self.complete(self.both_seen(r.Meeting(meetings=2)), now=2)
        self.assertTrue(state.familiar)
        self.assertEqual(state.meetings, 3)
        for event in ('local_seen', 'peer_seen', 'local_greeting', 'peer_greeting'):
            state = r.meeting_step(state, event, now=3, counter=1, data={'local_seen': 1, 'peer_seen': 7})
            self.assertEqual(state.meetings, 3)
            self.assertIsNone(r.greeting_request(state))
        expiry = state.cooldown_until
        state = r.meeting_step(state, 'tick', now=expiry)
        self.assertEqual(state.phase, 'waiting')
        self.assertIsNone(state.local_seen)
        state = self.complete(self.both_seen(state, now=expiry), now=expiry + 2)
        self.assertEqual(state.meetings, 4)

    def test_repeated_sightings_cannot_replace_handshake_references(self):
        state = self.both_seen()
        state = r.meeting_step(state, 'peer_seen', now=2, counter=9)
        self.assertEqual(state.peer_seen, 7)
        self.assertEqual(self.complete(state, now=3).meetings, 1)

    def test_stop_wins_and_needs_explicit_resume_with_new_sightings(self):
        state = self.both_seen(r.Meeting(meetings=2))
        state = r.meeting_step(state, 'stop', now=1)
        self.assertEqual(state.phase, 'stopped')
        self.assertIsNone(r.greeting_request(state))
        self.assertEqual(state.meetings, 2)
        state = self.complete(state, now=2)
        self.assertEqual(state.phase, 'stopped')
        self.assertEqual(state.meetings, 2)
        state = r.meeting_step(state, 'resume', now=3)
        self.assertEqual(state.phase, 'waiting')
        self.assertIsNone(state.local_seen)
        # A regressed clock must not prevent Stop from clearing work.
        self.assertEqual(r.meeting_step(state, 'stop', now=1).phase, 'stopped')
        with self.assertRaises(r.ProtocolError):
            r.meeting_step(state, 'tick', now=2)

    def test_stop_precedes_clock_and_restored_count_validation(self):
        state = replace(self.both_seen(), meetings=-1)
        for now in (float('nan'), float('inf'), -1, None, 'invalid', 2):
            with self.subTest(now=now):
                stopped = r.meeting_step(state, 'stop', now=now)
                self.assertEqual(stopped.phase, 'stopped')
                self.assertEqual(stopped.last, 2 if now == 2 else state.last)
                self.assertEqual(stopped.meetings, -1)
                self.assertIsNone(stopped.local_seen)
                self.assertIsNone(stopped.peer_seen)
                self.assertIsNone(r.greeting_request(stopped))

    def test_crossed_repeated_sightings_keep_first_unexpired_references(self):
        a = r.meeting_step(r.Meeting(), 'local_seen', now=0, counter=1)
        b = r.meeting_step(r.Meeting(), 'peer_seen', now=0, counter=1)
        a = r.meeting_step(a, 'local_seen', now=1, counter=2)
        b = r.meeting_step(b, 'peer_seen', now=1, counter=2)
        b = r.meeting_step(b, 'local_seen', now=2, counter=7)
        b = r.meeting_step(b, 'local_seen', now=3, counter=8)
        a = r.meeting_step(a, 'peer_seen', now=3, counter=7)
        a = r.meeting_step(a, 'peer_seen', now=4, counter=8)
        self.assertEqual((a.local_seen, a.peer_seen, a.local_at), (1, 7, 0))
        self.assertEqual((b.local_seen, b.peer_seen, b.peer_at), (7, 1, 0))
        adata, bdata = r.greeting_request(a), r.greeting_request(b)
        a = r.meeting_step(a, 'local_greeting', now=4, data=adata)
        b = r.meeting_step(b, 'local_greeting', now=4, data=bdata)
        a = r.meeting_step(a, 'peer_greeting', now=4, data=bdata)
        b = r.meeting_step(b, 'peer_greeting', now=4, data=adata)
        self.assertEqual((a.phase, b.phase), ('cooldown', 'cooldown'))
        self.assertEqual((a.meetings, b.meetings), (1, 1))

    def test_protocol_and_meeting_two_sided_exchange(self):
        paired_a, paired_b = confirmed_pair()
        paired_a, a = r.open_channel(paired_a, now=0)
        paired_b, b = r.open_channel(paired_b, now=0)
        ma, mb = r.Meeting(), r.Meeting()
        a, a_seen = r.encode(a, 'seen', {}, wall_time=WALL, now=0)
        b, b_seen = r.encode(b, 'seen', {}, wall_time=WALL, now=0)
        ma = r.meeting_step(ma, 'local_seen', now=0, counter=a.sent)
        mb = r.meeting_step(mb, 'local_seen', now=0, counter=b.sent)
        ar = r.receive(a, b_seen, wall_time=WALL, now=1)
        br = r.receive(b, a_seen, wall_time=WALL, now=1)
        ma = r.meeting_step(ma, 'peer_seen', now=1, counter=ar.message.counter)
        mb = r.meeting_step(mb, 'peer_seen', now=1, counter=br.message.counter)
        adata, bdata = r.greeting_request(ma), r.greeting_request(mb)
        a, ag = r.encode(ar.state, 'greeting', adata, wall_time=WALL, now=1)
        b, bg = r.encode(br.state, 'greeting', bdata, wall_time=WALL, now=1)
        ma = r.meeting_step(ma, 'local_greeting', now=1, data=adata)
        mb = r.meeting_step(mb, 'local_greeting', now=1, data=bdata)
        ar = r.receive(a, bg, wall_time=WALL, now=2)
        br = r.receive(b, ag, wall_time=WALL, now=2)
        ma = r.meeting_step(ma, 'peer_greeting', now=2, data=ar.message.data)
        mb = r.meeting_step(mb, 'peer_greeting', now=2, data=br.message.data)
        self.assertEqual((ma.meetings, mb.meetings), (1, 1))

    def test_lost_seen_with_offset_repetitions_converges_using_bounded_recent_references(self):
        states = [r.Meeting(), r.Meeting()]
        counters = [0, 0]
        for half_second in range(int(r.SIGHTING_WINDOW_S * 6)):
            side = half_second % 2
            peer = 1 - side
            now = half_second / 2
            counters[side] += 1
            states[side] = r.meeting_step(states[side], 'local_seen', now=now, counter=counters[side])
            # Lose A's first declaration; subsequent declarations arrive normally.
            if half_second != 0:
                states[peer] = r.meeting_step(states[peer], 'peer_seen', now=now, counter=counters[side])
            # Flush greeting intents, including a reply after reference adoption.
            for sender in (0, 1, 0, 1):
                data = r.greeting_request(states[sender])
                if data is not None:
                    states[sender] = r.meeting_step(states[sender], 'local_greeting', now=now, data=data)
                    states[1 - sender] = r.meeting_step(states[1 - sender], 'peer_greeting', now=now, data=data)
            if all(state.phase == 'cooldown' for state in states):
                break
        self.assertEqual([state.phase for state in states], ['cooldown', 'cooldown'])
        self.assertEqual([state.meetings for state in states], [1, 1])

        state = r.Meeting()
        for counter in range(1, r.MAX_SIGHTING_REFERENCES + 6):
            state = r.meeting_step(state, 'local_seen', now=counter / 100, counter=counter)
        self.assertEqual(len(state.local_sightings), r.MAX_SIGHTING_REFERENCES)
        state = r.meeting_step(state, 'peer_seen', now=1, counter=100)
        # A retained alternative can be adopted; an evicted one cannot.
        for counter in (1, 7):
            state = r.meeting_step(state, 'peer_greeting', now=1,
                                   data={'local_seen': 100, 'peer_seen': counter})
            self.assertEqual(state.peer_greeted, counter == 7)
        state = r.meeting_step(state, 'tick', now=1 + r.GREETING_WINDOW_S + .1)
        self.assertEqual((state.local_sightings, state.peer_sightings), ((), ()))
        self.assertEqual(state.phase, 'waiting')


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
