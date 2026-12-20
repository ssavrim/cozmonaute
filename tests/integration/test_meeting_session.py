"""Two opt-in sessions on address-specific loopback UDP endpoints."""
from collections import deque
from dataclasses import replace
import errno
import hashlib
import os
from pathlib import Path
import tempfile
import time
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from cozmonaute import peer_meeting
from cozmonaute.robot import RobotSession
from cozmonaute.memory import Memoire
from support.robot import FakeRobot, place


# Separate concurrent test processes while retaining the assigned port range.
LOOPBACK = '127.{}.{}.{}'.format(64 + (os.getpid() >> 16) % 64,
                                (os.getpid() >> 8) % 256, os.getpid() % 256)


class InMemoryTransport(peer_meeting.UDPTransport):
    endpoints = {}

    def start(self):
        self.incoming = deque()
        self.endpoints[(self.bind_address, self.port)] = self
        self.active = True

    @property
    def enabled(self):
        return getattr(self, 'active', False)

    @property
    def address(self):
        return (self.bind_address, self.port) if self.enabled else None

    def stop(self):
        self.endpoints.pop((self.bind_address, self.port), None)
        self.active = False

    def send(self, raw):
        peer = self.endpoints.get(self.peer)
        if peer:
            peer.incoming.append(raw)

    def poll(self):
        return self.incoming.popleft() if self.incoming else None


class MeetingSessionTests(unittest.TestCase):
    def session(self, serial):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        s = RobotSession(memoire=Memoire(Path(tmp.name)))
        s.closed.set()
        s.watchdog.join(timeout=1)
        s.memory_worker.join(timeout=1)
        self.addCleanup(s.close)
        s.memoire.open(serial)
        s.client, s.phase = FakeRobot(), 'connected'
        s.state_at = time.monotonic()
        place(s.client)
        s.client.head_angle = SimpleNamespace(radians=0.)
        s.client.lift_position = SimpleNamespace(height=SimpleNamespace(mm=32.))
        s._companion_react = Mock()
        return s

    def pump(self, sessions, until, timeout=7):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            for session in sessions:
                with session.lock:
                    session._meeting_tick(time.monotonic())
            if until():
                return
            time.sleep(.11)
        self.fail('Meeting did not converge: ' + repr([s._meeting_status() for s in sessions]))

    def enable(self, s, port, peer):
        try:
            return s.command('rencontre_settings', {'enabled': True, 'interface': LOOPBACK,
                                                    'port': port, 'peer_address': LOOPBACK, 'peer_port': peer})
        except peer_meeting.ProtocolError as exc:
            cause = exc.__cause__
            if isinstance(cause, OSError) and cause.errno in (errno.EPERM, errno.EACCES, errno.EAFNOSUPPORT, errno.ENOSYS):
                self.skipTest('Sandbox forbids loopback UDP: ' + str(cause))
            raise

    def test_disabled_default_interface_validation_and_network_commands_preserve_stop(self):
        s = self.session(1)
        self.assertEqual(s.status()['rencontre']['state'], 'off')
        self.assertIsNone(s.meeting_transport)
        s.command('stop', {})
        selected = s.command('rencontre_interface', {'interface': '127.0.0.1'})
        self.assertEqual(selected['interface'], '127.0.0.1')
        self.assertIsNone(selected['peer'])
        self.assertFalse(selected['enabled'])
        for interface in ('0.0.0.0', '172.31.1.1', '8.8.8.8'):
            with self.assertRaises(peer_meeting.ProtocolError):
                s.command('rencontre_settings', {'enabled': True, 'interface': interface,
                                                'peer_address': '127.0.0.1', 'peer_port': 41069})
        s.command('rencontre_code', {})
        s.command('rencontre_settings', {'enabled': False})
        self.assertTrue(s.motion.stop_latched)

    def test_paired_greeting_reuses_motion_gate_even_with_companion_off_and_stop_cancels_worker(self):
        from pycozmo.anim import PreprocessedClip
        s = self.session(1)
        s.lifecycle = 'awake'
        s.vocalizations_enabled = False
        s.meeting_transport = InMemoryTransport('127.0.0.1', 41068, ('127.0.0.1', 41069))
        s.meeting_transport.start()
        s.meeting_channel = peer_meeting.Channel('0' * 32, b'a' * 32, b'b' * 32, time.monotonic())
        s.meeting = replace(s.meeting, phase='cooldown', meetings=1)
        played = []
        s.client.enable_animations = lambda enabled: None
        s.client.play_anim_ppclip = played.append
        with patch.object(s, '_build_expression_clip', return_value=PreprocessedClip({0: [], 100: []})), \
                patch.object(s.motion, 'play_clip', wraps=s.motion.play_clip) as gate:
            self.assertFalse(s.brain.enabled)
            result = s._try_play_companion_clip('rea:bonjour', None, s.brain_generation,
                                                s.client, False, 'robot_greeting', still=True)
            self.assertTrue(result)
            self.assertEqual(len(played), 1)
            self.assertEqual(gate.call_args.args[0], 'compagnon')
            generation = s.brain_generation
            s.command('stop', {})
            s._try_play_companion_clip('rea:bonjour', None, generation,
                                       s.client, False, 'robot_greeting', still=True)
            self.assertEqual(len(played), 1)

    def test_pairing_and_meetings_with_in_memory_datagrams(self):
        with patch.object(peer_meeting, 'UDPTransport', InMemoryTransport):
            self.exercise_two_sessions()

    def test_robot_greeting_refuses_every_busy_activity_before_and_after_preparation(self):
        from pycozmo.anim import PreprocessedClip
        s = self.session(1)
        s.lifecycle = 'awake'
        s.vocalizations_enabled = False
        s.meeting_transport = InMemoryTransport(LOOPBACK, 41068, (LOOPBACK, 41069))
        s.meeting_transport.start()
        s.meeting_channel = peer_meeting.Channel('0' * 32, b'a' * 32, b'b' * 32, time.monotonic())
        s.meeting = replace(s.meeting, phase='cooldown', meetings=1)
        activities = [(s, name, {}) for name in (
            'charger_exit', 'docking', 'charger_search', 'pending_home', 'fw_dock',
            'cube_play', 'cube_search', 'put_down_run', 'learning_trial', 'explore', 'cliff_retreat')]
        activities += [(s, 'drive_deadline', time.monotonic() + 10), (s, 'enrolling', True),
                       (s, 'learning_mode', 'body'), (s, 'searching', True),
                       (s, 'companion_busy_until', time.monotonic() + 10),
                       (s.motion, 'active', SimpleNamespace(active=True))]
        for owner, name, busy in activities:
            with self.subTest(activity=name), patch.object(owner, name, busy), \
                    patch('cozmonaute.robot.threading.Thread') as worker:
                RobotSession._companion_react(s, 'robot_greeting', s.client, time.monotonic())
                worker.assert_not_called()
            # A controller can start while the clip/audio is prepared off-lock.
            def prepare(*args, **kwargs):
                setattr(owner, name, busy)
                return PreprocessedClip({0: [], 100: []})

            with self.subTest(activity=name, phase='after preparation'), \
                    patch.object(owner, name, getattr(owner, name)), \
                    patch.object(s, '_build_expression_clip', side_effect=prepare), \
                    patch.object(s.motion, 'play_clip') as gate:
                self.assertFalse(s._try_play_companion_clip('rea:bonjour', None, s.brain_generation,
                                                           s.client, False, 'robot_greeting'))
                gate.assert_not_called()

    def test_familiarity_enabled_disconnected_merges_persisted_count_before_write(self):
        with patch.object(peer_meeting, 'UDPTransport', InMemoryTransport):
            self.exercise_two_sessions(reopen_after_enable=True)

    def test_explicit_resume_required_before_seen_after_stop(self):
        with patch.object(peer_meeting, 'UDPTransport', InMemoryTransport):
            self.exercise_two_sessions(resume_after_stop=True)

    def test_two_sessions_pair_compare_codes_declare_visibility_greet_and_forget(self):
        self.exercise_two_sessions()

    def exercise_two_sessions(self, *, reopen_after_enable=False, resume_after_stop=False):
        a, b = self.session(1), self.session(2)
        stored = peer_meeting.FAMILIAR_MEETINGS if reopen_after_enable else 0
        if reopen_after_enable:
            subject = 'robot_pair:' + hashlib.sha256((LOOPBACK + ':41067').encode()).hexdigest()[:24]
            a.memoire.set_fact(subject, 'rencontres', stored, 'observation', 'cozmonaute', 1.)
            a.memoire.close()
        if resume_after_stop:
            a.command('stop', {})
        self.enable(a, 41066, 41067)
        self.enable(b, 41067, 41066)
        if reopen_after_enable:
            self.assertEqual(a.meeting.meetings, 0)
            a.memoire.open(1)
        self.assertEqual(a.meeting_transport.address, (LOOPBACK, 41066))
        self.pump((a, b), lambda: bool(a._meeting_status()['code'] and b._meeting_status()['code']))
        code = a.command('rencontre_code', {})['code']
        self.assertEqual(code, b.command('rencontre_code', {})['code'])
        with self.assertRaises(peer_meeting.ProtocolError):
            a.command('rencontre_pair', {'code': '0000-0000' if code != '0000-0000' else '1111-1111'})
        a.command('rencontre_pair', {'code': code})
        self.assertIsNone(a.meeting_channel, 'one confirmation cannot pair both sessions')
        b.command('rencontre_pair', {'code': code})
        self.pump((a, b), lambda: bool(a.meeting_channel and b.meeting_channel))
        self.assertFalse(a._companion_react.called)
        if resume_after_stop:
            self.assertTrue(a.motion.stop_latched)
            with self.assertRaisesRegex(Exception, 'Stop is on'):
                a.command('rencontre_seen', {}, _user=False)
            self.assertTrue(a.motion.stop_latched)
            with self.assertRaisesRegex(Exception, 'Stop is on'):
                a.command('rencontre_seen', {})
            a.command('resume', {})
        a.brain.state, a.brain.reason = 'resting', 'Repos'
        b.brain.state, b.brain.reason = 'off', 'Compagnon désactivé'
        a.command('rencontre_seen', {})
        self.assertFalse(a.motion.stop_latched)
        self.pump((a, b), lambda: b.meeting.peer_seen is not None)
        self.assertEqual(a.meeting.meetings + b.meeting.meetings, 0)
        b.command('rencontre_seen', {})
        self.pump((a, b), lambda: a.meeting.meetings == stored + 1 and b.meeting.meetings == 1)
        for s in (a, b):
            self.assertEqual(s._companion_react.call_count, 1)
            self.assertEqual(s._companion_react.call_args.args[0], 'robot_greeting')
            self.assertEqual((s.brain.state, s.brain.reason),
                             ('resting', 'Repos') if s is a else ('off', 'Compagnon désactivé'))
            s.memoire.flush()
            fact, = s.memoire.facts(s.meeting_peer_subject)
            self.assertEqual((fact['valeur'], fact['nature']),
                             (stored + 1 if s is a else 1, 'observation'))
            self.assertNotIn('private', repr(s.status()['rencontre']))
        # Retransmissions cannot double-count a completed mutual greeting.
        for _ in range(3):
            time.sleep(.12)
            a._meeting_tick(time.monotonic())
            b._meeting_tick(time.monotonic())
        self.assertEqual((a.meeting.meetings, b.meeting.meetings), (stored + 1, 1))
        # Familiarity belongs to a local endpoint record, used only after fresh pairing.
        a.memoire.set_fact(a.meeting_peer_subject, 'rencontres', peer_meeting.FAMILIAR_MEETINGS,
                          'observation', 'cozmonaute', 1.)
        a.memoire.flush()
        a.command('rencontre_settings', {'enabled': False})
        self.enable(a, 41066, 41067)
        self.assertTrue(a.meeting.familiar)
        self.assertIsNone(a.meeting_channel)
        a.command('stop', {})
        self.assertIsNone(a.meeting_transport)
        self.assertIsNone(a.meeting_pairing)
        self.assertIsNone(a.meeting_channel)
        self.assertEqual(a.status()['rencontre']['state'], 'off')
        self.assertTrue(a.motion.stop_latched)
        a.memory_erase({'portee': 'tout'})
        self.enable(a, 41066, 41067)
        self.assertEqual(a.meeting.meetings, 0)
        a.close()
        self.assertIsNone(a.meeting_transport)


if __name__ == '__main__':
    unittest.main()
