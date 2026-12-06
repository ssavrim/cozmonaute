"""Birth, reunions and the name of Cozmo (docs/use_cases/a-naissance-quotidien.md, A1 and A3; I3)."""
from datetime import datetime
from pathlib import Path
import random
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from cozmonaute.brain import CompanionBrain, Observation
from cozmonaute.memoire import Memoire, iso
from cozmonaute.robot import RobotError, RobotSession
from test_lifecycle import Robot

DAY = 86400.0


def obs(now, **kw):
    return Observation(now=now, link_ok=True, **kw)


class LifeBrainTests(unittest.TestCase):
    def setUp(self):
        self.brain = CompanionBrain(random.Random(1))
        self.brain.start(0)
        self.brain.next_idle_at = 1e9

    def test_the_first_face_of_its_life_startles_then_is_stared_at(self):
        self.assertEqual(self.brain.step(obs(1, face=True, first_face=True)),
                         [('react', 'first_face'), ('track_face', CompanionBrain.TRACK_MAX)])
        # Even close: the start is the reaction, not fear.
        self.brain.memory.last.clear()
        self.assertEqual(self.brain.step(obs(2, face=True, face_close=True, first_face=True))[0],
                         ('react', 'first_face'))

    def test_a_reunion_with_someone_remembered_is_strong_joy_then_an_invitation_to_play(self):
        self.assertEqual(self.brain.step(obs(1, face=True, reunion_days=4.2, reunion_known=True)),
                         [('turn_to_face',), ('react', 'reunion_known')])
        self.assertIn('4 jours', self.brain.reason)
        self.assertNotIn('?', self.brain.reason)
        # No other greeting right after; then the next meeting is an invitation to play.
        self.assertEqual(self.brain.step(obs(5, face=True)), [])
        later = 1 + CompanionBrain.REUNION_PLAY_AFTER
        self.assertEqual(self.brain.step(obs(later, face=True)), [('turn_to_face',), ('react', 'face_play')])

    def test_an_unknown_face_gets_a_moment_to_be_recognized_then_joy(self):
        self.assertEqual(self.brain.step(obs(1, face=True, reunion_days=3)), [])
        self.assertEqual(self.brain.step(obs(1.5, face=True, reunion_days=3)), [])
        self.assertEqual(self.brain.step(obs(2.6, face=True, reunion_days=3)), [('turn_to_face',), ('react', 'reunion')])

    def test_a_cube_in_view_after_a_reunion_is_played_with_at_once(self):
        self.brain.memory.last['cube_seen'] = 0
        self.brain.step(obs(1, face=True, reunion_days=3, reunion_known=True))
        self.assertIn(('play_cube',), self.brain.step(obs(5, cube_seen=True)))

    def test_without_birth_nor_absence_a_face_is_met_as_before(self):
        self.assertEqual(self.brain.step(obs(1, face=True))[-1][0], 'react')
        self.assertNotIn(self.brain.step(obs(1, face=True)), ([('react', 'first_face')],))


class LifeSessionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name) / 'memoire'
        self.clock = [1_800_000_000.0]
        self.session = self.new_session()
        self.addCleanup(self.close)

    def close(self):
        self.session._disconnect_now()      # no falling asleep first
        self.session.close()

    def new_session(self):
        session = RobotSession(memoire=Memoire(self.root, clock=lambda: self.clock[0]))
        robot = Robot()
        robot.serial_number = 0x2468
        robot.drive_wheels = lambda *args: robot.calls.append(('drive',) + args)
        session.client, session.phase, session.state_at = robot, 'connected', time.monotonic()
        session._companion_resume_tick = lambda now: None     # the tests turn companion mode on themselves
        session.LIFECYCLE_DEFAULT_MAX, session.LIFECYCLE_MAX = .05, {'birth': .05}     # quick transitions
        session.media.lifecycle_audio = lambda _kind: []
        session.clips = []
        session.birth_clips = []

        def clip(kind):
            session.clips.append('birth' if kind.startswith('birth:') else kind)
            if kind.startswith('birth:'):
                session.birth_clips.append(kind)
            return SimpleNamespace(keyframes={0: [], session.clip_ms: []})
        session.clip_ms = 0
        session.media.lifecycle_clip = clip
        self.robot = robot
        return session

    def connect(self, companion=True):
        """What a connection does with the memory: open and read it."""
        s = self.session
        s.companion_wanted = companion
        s.memory_opening = True
        s._open_memory(self.robot, s.connection_generation)
        self.assertFalse(s.memory_opening)

    def reconnect(self, after=0.0, companion=True):
        self.session.memoire.flush()
        self.close()
        self.clock[0] += after
        self.session = self.new_session()
        self.connect(companion)

    def wake(self):
        s = self.session
        with s.lock:
            s._start_lifecycle('wake', self.robot)
        s.lifecycle_worker.join(timeout=5)
        self.assertEqual(s.lifecycle, 'awake')
        s.memoire.flush()

    def born(self):
        self.connect()
        self.wake()

    def test_a_new_memory_is_born_once_in_companion_mode(self):
        self.connect()
        s = self.session
        self.assertTrue(s.newborn)
        self.wake()
        self.assertEqual(s.clips, ['birth'])
        self.assertFalse(s.newborn)
        self.assertTrue(s.first_face_pending)
        m = s.memoire
        self.assertFalse(m.is_newborn)
        self.assertEqual(m.life()['naissance_a'], iso(self.clock[0]))
        self.assertEqual([e['type'] for e in m.events()], ['naissance'])
        self.assertEqual([j['type'] for j in m.milestones()], ['naissance'])
        self.assertFalse(any(call[0] == 'drive' for call in self.robot.calls if isinstance(call, tuple)))
        self.wake()
        self.assertEqual(s.clips, ['birth', 'wake'])
        self.reconnect(after=60)
        self.wake()
        self.assertEqual(self.session.clips, ['wake'])
        self.assertTrue(self.session.first_face_pending, 'no face seen yet')

    def test_first_connection_starts_birth_and_camera_without_activation(self):
        self.connect()
        self.wake()
        self.assertEqual(self.session.clips, ['birth'])
        self.assertFalse(self.session.newborn)
        self.assertTrue(self.session.camera_enabled)


    def test_disconnecting_before_birth_is_quiet_and_does_not_consume_the_birth(self):
        self.connect(companion=False)
        self.wake()
        s = self.session
        s.disconnect()
        self.assertEqual(s.phase, 'disconnected')
        self.assertEqual(s.clips, [])
        self.assertNotIn('animation', self.robot.calls)
        self.assertIn('stop', self.robot.calls)
        self.assertIn('disconnect', self.robot.calls)
        self.reconnect(companion=False)
        self.assertTrue(self.session.newborn)
        self.assertEqual(self.session.memoire.milestones(), [])
        self.session.companion_wanted = True
        self.wake()
        self.assertEqual(self.session.clips, ['birth'])

    def test_disconnect_during_birth_does_not_add_a_sleep_or_record_a_birth(self):
        self.interrupted(self.session.disconnect)
        self.assertEqual(self.session.phase, 'disconnected')
        self.assertEqual(self.session.clips, ['birth'])
        self.reconnect(companion=False)
        self.assertTrue(self.session.newborn)
        self.assertEqual(self.session.memoire.milestones(), [])

    def test_charger_sleep_does_not_animate_before_birth(self):
        self.connect(companion=False)
        with self.session.lock:
            self.session._start_lifecycle('sleep', self.robot)
        self.session.lifecycle_worker.join(timeout=5)
        self.assertEqual(self.session.clips, [])
        self.assertTrue(self.session.newborn)

    def test_slow_memory_cannot_fall_back_to_an_ordinary_wake_before_birth(self):
        s = self.session
        s.TELEMETRY_TIMEOUT = 30
        s.memory_opening = True
        s.companion_wanted = False
        with s.lock:
            s._start_lifecycle('wake', self.robot)
        try:
            time.sleep(3.2)
            self.assertEqual(s.clips, [])
        finally:
            s._open_memory(self.robot, s.connection_generation)
            s.lifecycle_worker.join(timeout=5)
        self.assertEqual(s.lifecycle, 'awake')
        self.assertEqual(s.clips, [])
        self.assertTrue(s.newborn)

    def test_the_chosen_birth_story_is_played_and_remembered_once(self):
        with patch('cozmonaute.robot.secrets.choice', return_value='etincelle') as choice:
            self.born()
            s = self.session
            self.assertEqual(s.birth_clips, ['birth:etincelle'])
            self.assertEqual(s.memoire.events(kind='naissance')[0]['donnees'], {'sequence': 'etincelle'})
            self.wake()
            choice.assert_called_once()
            self.assertEqual(s.birth_clips, ['birth:etincelle'], 'an ordinary wake does not play another birth')

    def test_an_ordinary_wake_does_not_choose_a_birth_story(self):
        with patch('cozmonaute.robot.secrets.choice', side_effect=AssertionError('no birth draw')):
            self.connect(companion=False)
            self.wake()
        self.assertIsNone(self.session.birth_sequence)

    def test_stop_replays_the_same_birth_story(self):
        with patch('cozmonaute.robot.secrets.choice', side_effect=['voix', 'explorateur']) as choice:
            self.interrupted(lambda: self.session.command('stop', {}))
            self.session.command('resume', {})
            self.wake()
            self.assertEqual(self.session.birth_clips, ['birth:voix', 'birth:voix'])
            choice.assert_called_once()

    def test_reconnecting_the_same_session_keeps_its_pending_story(self):
        with patch('cozmonaute.robot.secrets.choice', side_effect=['yeux', 'voix']) as choice:
            self.interrupted(self.session._disconnect_now)
            s = self.session
            self.robot = Robot()
            self.robot.serial_number = 0x2468
            s.client, s.phase, s.state_at = self.robot, 'connected', time.monotonic()
            self.connect()
            self.wake()
            self.assertEqual(s.birth_clips, ['birth:yeux', 'birth:yeux'])
            choice.assert_called_once()

    def test_erasing_everything_draws_again_at_the_next_birth_only(self):
        with patch('cozmonaute.robot.secrets.choice', side_effect=['yeux', 'voix']) as choice:
            self.born()
            self.session.memory_erase({'portee': 'tout'})
            self.assertIsNone(self.session.birth_sequence)
            self.wake()
            self.assertEqual(choice.call_count, 1)
            self.reconnect()
            self.wake()
            self.assertEqual(self.session.birth_clips, ['birth:voix'])
            self.assertEqual(choice.call_count, 2)

    def test_another_robot_gets_its_own_story(self):
        with patch('cozmonaute.robot.secrets.choice', side_effect=['yeux', 'voix']) as choice:
            self.born()
            self.robot.serial_number = 0x2469
            self.connect()
            self.wake()
            self.assertEqual(self.session.birth_clips, ['birth:yeux', 'birth:voix'])
            self.assertEqual(choice.call_count, 2)

    def test_switching_robots_keeps_each_unfinished_birth_story(self):
        self.connect()
        s = self.session
        with patch('cozmonaute.robot.secrets.choice', side_effect=['yeux', 'voix']) as choice:
            self.assertEqual(s._wake_variant(), 'birth')
            self.assertEqual(s.birth_sequence, 'yeux')
            self.robot.serial_number = 0x2469
            self.connect()
            self.assertEqual(s._wake_variant(), 'birth')
            self.assertEqual(s.birth_sequence, 'voix')
            self.robot.serial_number = 0x2468
            self.connect()
            self.assertEqual(s._wake_variant(), 'birth')
            self.assertEqual(s.birth_sequence, 'yeux')
            self.assertEqual(choice.call_count, 2)

    def test_the_wake_waits_for_the_memory_to_decide(self):
        s = self.session
        s.companion_wanted, s.memory_opening = True, True
        with s.lock:
            s._start_lifecycle('wake', self.robot)
        time.sleep(.2)
        self.assertEqual(s.clips, [])
        s._open_memory(self.robot, s.connection_generation)
        s.lifecycle_worker.join(timeout=5)
        self.assertEqual(s.clips, ['birth'])

    def interrupted(self, interrupt):
        self.connect()
        s = self.session
        s.clip_ms, s.LIFECYCLE_MAX = 5000, {'birth': 20.0}
        with s.lock:
            s._start_lifecycle('wake', self.robot)
        deadline = time.monotonic() + 3
        while 'animation' not in self.robot.calls and time.monotonic() < deadline:
            time.sleep(.02)
        self.assertEqual(s.lifecycle_variant, 'birth')
        interrupt()
        s.lifecycle_worker.join(timeout=3)
        s.LIFECYCLE_MAX = {'birth': .05}
        self.assertFalse(s.lifecycle_worker.is_alive())
        if s.memoire.is_open:
            s.memoire.flush()
            self.assertTrue(s.memoire.is_newborn, 'an interrupted birth is not a birth')
            self.assertEqual(s.memoire.milestones(), [])

    def test_stop_interrupts_the_birth_which_plays_again_next_time(self):
        self.interrupted(lambda: self.session.command('stop', {}))
        s = self.session
        self.assertEqual(s.lifecycle, 'awake')
        self.assertTrue(s.newborn)
        self.assertIn('cancel', self.robot.calls)
        s.clip_ms = 0
        s.vision = SimpleNamespace(closed=threading.Event())
        self.robot.enable_camera = lambda value: None
        with self.assertRaises(RobotError):
            s.command('companion', {'enabled': True})
        s.command('resume', {})
        s.state_at = time.monotonic()
        with s.lock:
            RobotSession._companion_resume_tick(s, time.monotonic())
        s.lifecycle_worker.join(timeout=5)
        self.assertEqual(s.clips, ['birth', 'birth'])
        s.memoire.flush()
        self.assertFalse(s.memoire.is_newborn)

    def test_picked_up_during_the_birth_it_starts_again_once_put_down(self):
        def pick_up():
            self.robot.robot_status = 0x8
            self.session._on_state(self.robot)
        self.interrupted(pick_up)
        s = self.session
        self.assertTrue(s.pending_wake_after_put_down)
        s.clip_ms = 0
        self.robot.robot_status = 0
        s._on_state(self.robot)
        s.lifecycle_worker.join(timeout=5)
        self.assertEqual(s.clips, ['birth', 'birth'])
        s.memoire.flush()
        self.assertFalse(s.memoire.is_newborn)

    def test_a_disconnection_during_the_birth_leaves_it_to_do(self):
        self.interrupted(self.session._disconnect_now)
        self.assertFalse(self.session.newborn)        # nothing is known once disconnected
        self.close()
        self.session = self.new_session()
        self.connect()
        self.assertTrue(self.session.newborn)
        self.assertTrue(self.session.memoire.is_newborn)

    def test_the_first_face_after_the_birth_is_a_milestone(self):
        self.born()
        s = self.session
        s._play_companion_clip = lambda *args: None
        s.face_name, s.face_time = None, time.monotonic()
        observation = s._brain_observation(self.robot, time.monotonic())
        self.assertTrue(observation.first_face)
        s._companion_react('first_face', self.robot, time.monotonic())
        self.assertFalse(s.first_face_pending)
        s.memoire.flush()
        self.assertEqual([j['type'] for j in s.memoire.milestones()], ['naissance', 'premier_visage'])
        self.reconnect(after=60)
        self.assertFalse(self.session.first_face_pending)

    def meet(self, name):
        s = self.session
        s.memoire.record('visage_vu', subject='personne:' + name)
        s._companion_react('first_face', self.robot, time.monotonic())

    def test_after_days_away_the_wake_is_slower_and_someone_remembered_is_met_with_joy(self):
        self.clock[0] = datetime(2026, 11, 20, 12).astimezone().timestamp()
        self.born()
        # Finish the asynchronous birth refresh before seeding the older stage.
        self.session._life_tick(force=True)
        self.session.memoire.set_life(stade='enfant', stade_depuis=iso(self.clock[0]))
        self.session._life_tick(force=True)
        self.meet('Alice')
        self.reconnect(after=3 * DAY + 10)
        s = self.session
        self.assertAlmostEqual(s.reunion['days'], 3, places=2)
        self.wake()
        self.wake()
        self.assertEqual(s.clips, ['reunion', 'wake'], 'slower once, then as usual')
        self.assertEqual(s.stage_behavior.stage, 'enfant')
        played = []
        s._play_companion_clip = lambda *args: played.append(args)
        s.face_name, s.face_time = 'Alice', time.monotonic()
        observation = s._brain_observation(self.robot, time.monotonic())
        self.assertGreater(observation.reunion_days, 2)
        self.assertTrue(observation.reunion_known)
        before = s.humeurs.values()['envie_de_jouer']
        s._companion_react('reunion_known', self.robot, time.monotonic())
        self.assertIn('Alice', played[0][1])
        self.assertIsNone(s.reunion)
        self.assertGreater(s.humeurs.values()['envie_de_jouer'], before)
        s.memoire.flush()
        event = s.memoire.events(limit=1)[0]
        self.assertEqual((event['type'], event['sujet']), ('retrouvailles', 'personne:Alice'))
        self.assertEqual(event['donnees']['reconnu'], True)
        self.assertEqual(s._brain_observation(self.robot, time.monotonic()).reunion_days, 0.0)

    def test_baby_reunion_with_someone_remembered_is_wordless(self):
        self.clock[0] = datetime(2026, 11, 20, 12).astimezone().timestamp()
        self.born()
        self.meet('Alice')
        self.reconnect(after=3 * DAY + 10)
        s = self.session
        played = []
        s._play_companion_clip = lambda *args: played.append(args)
        s.face_name, s.face_time = 'Alice', time.monotonic()
        s._companion_react('reunion_known', self.robot, time.monotonic())
        self.assertEqual(s.life['stade'], 'bebe')
        self.assertIsNone(played[0][1])
        self.assertIsNone(s.reunion)

    def test_someone_unknown_is_not_a_known_reunion(self):
        self.born()
        self.meet('Alice')
        self.reconnect(after=5 * DAY)
        s = self.session
        s.face_name, s.face_time = 'Zoé', time.monotonic()
        self.assertFalse(s._brain_observation(self.robot, time.monotonic()).reunion_known)

    def test_a_short_absence_is_no_reunion(self):
        self.born()
        self.meet('Alice')
        self.reconnect(after=DAY)
        self.assertIsNone(self.session.reunion)
        self.wake()
        self.assertEqual(self.session.clips, ['wake'])

    def test_erasing_everything_is_a_birth_at_the_next_connection(self):
        self.born()
        self.meet('Alice')
        s = self.session
        s.memory_name({'nom': 'Pixel'})
        s.memory_erase({'portee': 'tout'})
        self.assertFalse(s.newborn, 'not born again in the middle of this connection')
        self.wake()
        self.assertEqual(s.clips, ['birth', 'wake'])
        self.assertIsNone(s._life_status(), 'the erased life stays absent until reconnection')
        self.reconnect(after=60)
        self.assertTrue(self.session.newborn)
        self.wake()
        self.assertEqual(self.session.clips, ['birth'])
        self.assertIsNone(self.session.reunion)

    def test_erasing_during_birth_keeps_the_next_connection_newborn(self):
        self.connect()
        s = self.session
        s.LIFECYCLE_MAX = {'birth': .5}
        with s.lock:
            s._start_lifecycle('wake', self.robot)
        deadline = time.monotonic() + 3
        while 'animation' not in self.robot.calls and time.monotonic() < deadline:
            time.sleep(.01)
        self.assertIn('animation', self.robot.calls)
        s.memory_erase({'portee': 'tout'})
        s.lifecycle_worker.join(3)
        self.assertFalse(s.lifecycle_worker.is_alive())
        s.memoire.flush()
        self.assertFalse(s.newborn, 'no new birth during this connection')
        self.assertIsNone(s.memoire.life()['naissance_a'])
        self.assertEqual(s.memoire.events(), [])
        self.reconnect(after=60)
        self.assertTrue(self.session.newborn)
        self.wake()
        self.assertEqual(self.session.clips, ['birth'])

    def test_erasing_while_the_birth_clip_loads_prevents_its_playback(self):
        self.connect()
        s = self.session
        loading, release = threading.Event(), threading.Event()
        clip = s.media.lifecycle_clip

        def delayed_clip(kind):
            loading.set()
            if not release.wait(3):
                raise RuntimeError('clip loading was not released')
            return clip(kind)

        s.media.lifecycle_clip = delayed_clip
        with s.lock:
            s._start_lifecycle('wake', self.robot)
        try:
            self.assertTrue(loading.wait(3))
            self.assertEqual(s.lifecycle_variant, 'birth')
            s.memory_erase({'portee': 'tout'})
        finally:
            release.set()
            s.lifecycle_worker.join(3)
        self.assertFalse(s.lifecycle_worker.is_alive())
        self.assertNotIn('animation', self.robot.calls)
        s.memoire.flush()
        self.assertTrue(s.memoire.is_newborn)
        self.assertEqual(s.memoire.events(), [])
        self.reconnect(after=60)
        self.assertTrue(self.session.newborn)

    def test_naming_cozmo(self):
        s = self.session
        with self.assertRaises(ValueError):
            s.memory_name({'nom': 'Pixel'})              # memory closed: not connected
        self.born()
        for bad in ({'nom': 3}, {'nom': 'x' * 25}, {'nom': 'Pi\x00xel'}):
            with self.assertRaises(ValueError):
                s.memory_name(bad)
        view = s.memory_name({'nom': '  Pixel   le  petit '})
        self.assertEqual(view['vie']['nom'], 'Pixel le petit')
        self.assertEqual([j['type'] for j in view['jalons']], ['naissance'])
        self.assertEqual(s._life_status()['name'], 'Pixel le petit')
        s.state_at = None                                 # no telemetry needed for this
        self.assertEqual(s.status()['life']['name'], 'Pixel le petit')
        self.reconnect(after=60)
        self.assertEqual(self.session._life_status()['name'], 'Pixel le petit')
        self.assertIsNone(self.session.memory_name({'nom': ''})['vie']['nom'])

    def test_the_interface_invites_to_name_and_meet_for_a_week_after_the_birth(self):
        self.born()
        s = self.session
        self.assertTrue(s._life_status()['invite'])
        s.vision = SimpleNamespace(registry=SimpleNamespace(labels={0: 'Alice'}), closed=threading.Event())
        s.memory_name({'nom': 'Pixel'})
        self.assertFalse(s._life_status()['invite'])
        s.vision.registry.labels = {}
        self.assertTrue(s._life_status()['invite'])
        self.clock[0] += 8 * DAY
        self.assertFalse(s._life_status()['invite'])

    def test_making_acquaintance_is_remembered(self):
        self.born()
        s = self.session
        s.vision = SimpleNamespace(enroll=lambda name: None, closed=threading.Event())
        s.command('enroll_face', {'name': 'Alice'})
        s.memoire.flush()
        self.assertEqual(s.memoire.events(limit=1)[0]['type'], 'personne_connue')
        self.assertEqual(s.memoire.milestones()[-1]['texte'], 'Fait connaissance avec Alice')


class BirthClipTests(unittest.TestCase):
    def test_each_birth_story_is_distinct_bounded_and_has_no_treads(self):
        from pycozmo import protocol_encoder as p
        from pycozmo.image_encoder import ImageDecoder
        from cozmonaute.media import MediaLibrary
        from cozmonaute.sequences import BIRTH_VARIANTS
        library, signatures = MediaLibrary(), set()
        allowed = (p.DisplayImage, p.AnimHead, p.AnimLift, p.AnimBackpackLights, p.OutputAudio)
        for ident, (name, _label) in BIRTH_VARIANTS.items():
            with self.subTest(story=ident):
                kind = 'birth:' + ident
                clip = library.lifecycle_clip(kind)
                packets = [packet for frame in clip.keyframes.values() for packet in frame]
                self.assertTrue(all(isinstance(packet, allowed) for packet in packets))
                self.assertTrue(all(-12 <= packet.angle_deg <= 18 for packet in packets if isinstance(packet, p.AnimHead)))
                self.assertTrue(all(32 <= packet.height_mm <= 48 for packet in packets if isinstance(packet, p.AnimLift)))
                self.assertTrue(any(isinstance(packet, p.OutputAudio) for packet in packets))
                self.assertTrue(18000 <= max(clip.keyframes) < RobotSession.LIFECYCLE_MAX['birth'] * 1000 - 1000)
                self.assertTrue(all(at % 33 == 0 for at in clip.keyframes))
                frames = tuple(packet.image for packet in packets if isinstance(packet, p.DisplayImage))
                self.assertEqual(sum(ImageDecoder(frames[0]).decode()), 0)
                signatures.add(frames)
                self.assertIs(library.lifecycle_clip(kind), clip, 'cache each story separately')
                self.assertEqual(library.lifecycle_audio(kind), [])
                self.assertNotIn(name, library.animation_names(), 'births belong to the lifecycle')
        self.assertEqual(len(signatures), 4)

    def test_the_lone_eye_and_the_spark_are_visible(self):
        from cozmonaute.sequences import procedural_image
        image = procedural_image(hide_right=True)
        self.assertIsNotNone(image.crop((0, 0, 64, 32)).getbbox())
        self.assertIsNone(image.crop((64, 0, 128, 32)).getbbox())
        self.assertIsNotNone(procedural_image(sparks=((60, 18, 0),)).getbbox())
        image = procedural_image(left={'height': 1.2}, right={'height': .3})
        self.assertGreater(sum(image.crop((0, 0, 64, 32)).convert('L').tobytes()),
                           sum(image.crop((64, 0, 128, 32)).convert('L').tobytes()))

    def test_the_birth_opens_from_a_dark_screen_then_tries_the_head_then_the_lift(self):
        from pycozmo import protocol_encoder as p
        from pycozmo.image_encoder import ImageDecoder
        from cozmonaute.sequences import expressive
        clip = expressive('rea:naissance')
        frames = sorted(clip.keyframes.items())
        images = [sum(ImageDecoder(pkt.image).decode()) for _, frame in frames for pkt in frame
                  if isinstance(pkt, p.DisplayImage)]
        self.assertEqual(images[0], 0, 'dark screen first')
        self.assertGreater(max(images), 0)
        first = lambda kind: min(at for at, frame in frames if any(isinstance(pkt, kind) for pkt in frame))
        self.assertLess(first(p.AnimHead), first(p.AnimLift))
        self.assertTrue(10000 < max(clip.keyframes) < RobotSession.LIFECYCLE_MAX['birth'] * 1000 - 1000)

    def test_the_slow_wake_is_slower_than_the_wake(self):
        from cozmonaute.sequences import expressive
        self.assertGreater(max(expressive('rea:reveil_lent').keyframes), 1.5 * max(expressive('rea:reveil').keyframes))

    def test_life_reactions_keep_still_near_an_edge(self):
        from pycozmo import protocol_encoder as p
        from cozmonaute.sequences import animation
        for name in ('rea:sursaut', 'rea:joie', 'rea:joie_forte'):
            moving = [pkt for frame in animation(name).keyframes.values() for pkt in frame]
            still = [pkt for frame in animation(name, still=True).keyframes.values() for pkt in frame]
            self.assertTrue(any(isinstance(pkt, p.AnimLift) for pkt in moving), name)
            self.assertFalse(any(isinstance(pkt, (p.AnimLift, p.AnimHead)) for pkt in still), name)


class LastActivityTests(unittest.TestCase):
    def test_the_last_activity_is_read_before_the_connection_writes(self):
        with tempfile.TemporaryDirectory() as root:
            clock = [1000.0]
            memory = Memoire(root, clock=lambda: clock[0])
            memory.open(7)
            self.assertIsNone(memory.last_activity)
            memory.record('touche')
            clock[0] = 2000.0
            memory.save_states({'calme': (.1, 3.0)})
            memory.close()
            clock[0] = 9000.0
            memory.open(7)
            self.assertAlmostEqual(memory.last_activity, 2000.0, places=2)
            memory.record('touche')
            memory.close()


if __name__ == '__main__':
    unittest.main()
