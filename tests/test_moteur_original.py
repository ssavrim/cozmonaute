"""Synthetic policy and session checks for the original engine."""

import ast
import math
import random
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from pycozmo.anim import AnimationGroupMember
from pycozmo.needs import Bracket, NeedId

from cozmonaute.moteur import original_enabled
from cozmonaute.moteur.policy import FAMILIES, Policy, TRIGGERS
from cozmonaute.protection import Refusal
from cozmonaute.reactions import TriggerLibrary
from cozmonaute.reaction_ledger import Pending
from cozmonaute.robot import RobotSession
from test_robot import FakeRobot, place


class PolicyTests(unittest.TestCase):
    def setUp(self):
        self.now = 0
        self.journal = []
        self.policy = Policy(lambda: self.now, random.Random(4),
                             lambda e, state, reason: self.journal.append((e.id, state, reason)))

    def trace(self, event):
        return [(state, reason) for ident, state, reason in self.journal if ident == event.id]

    def run_event(self, event, duration=1):
        p = self.policy
        self.assertIs(p.reserve(wheels=True), event)
        p.admit(event, self.now + duration)
        self.now += duration
        p.advance()

    def test_rank_and_preemption(self):
        p = self.policy
        self.assertEqual([item.rank for item in TRIGGERS.values()], [100, 95, 90, 85, 70, 45, 40, 30, 20])
        current = p.receive('freeplay', situation='fun', family='idle')
        self.assertIs(p.reserve(wheels=True), current)
        p.admit(current, 120)
        cube = p.receive('cube_moved', source=1)
        self.assertIsNone(p.reserve(wheels=True))
        self.assertEqual(cube.state, 'pending')
        lower = p.receive('lower', rank=64)
        threshold = p.receive('threshold', rank=65)
        fall = p.receive('fall')
        self.assertIs(p.reserve(wheels=True), fall)
        p.admit(fall, 2)
        self.assertEqual(self.trace(current)[-1], ('interrupted', 'interrupted_by_fall'))
        self.assertIsNone(p.reserve(wheels=True))
        self.now = 2
        self.run_event(threshold)
        self.run_event(lower)
        self.run_event(cube)

    def test_every_event_has_trace_through_merge_overflow_and_expiry(self):
        p = self.policy
        face = p.receive('face')
        self.run_event(face)
        self.assertEqual([state for state, _ in self.trace(face)],
                         ['received', 'pending', 'reserved', 'admitted', 'done'])
        p.groggy = 2
        landing = p.receive('landing')
        self.assertEqual(self.trace(landing)[-1], ('merged', f'groggy_event_{landing.id + 1}'))
        events = [p.receive('extra') for _ in range(66)]
        active = p.reserve(wheels=True)
        p.admit(active, self.now + 100)
        self.now += 36
        p.advance()
        p.cancel('stop')
        for event in [landing, active, *events]:
            self.assertIn(event.state, ('merged', 'interrupted', 'refused', 'expired'))
        self.assertIn(('expired', 'lower_rank_while_busy'), self.trace(events[0]))
        self.assertIn(('refused', 'queue_full'), self.trace(events[-1]))

    def test_cooldown_only_at_admission_and_per_cube(self):
        p = self.policy
        one = p.receive('cube_moved', source=1)
        self.assertIs(p.reserve(wheels=True), one)
        member = AnimationGroupMember('clip', 1, 60, 'Default')
        self.assertIs(p.variants.choose([member], 'Default', 0), member)
        p.refuse(one, 'motion_gate:cliff')
        self.assertEqual(p.cooldowns, {})
        self.assertEqual(p.variants.cooldowns, {})
        self.run_event(p.receive('cube_moved', source=1))
        repeat = p.receive('cube_moved', source=1)
        self.run_event(p.receive('cube_moved', source=2))
        self.assertEqual(self.trace(repeat)[-1], ('refused', 'cooldown'))
        self.run_event(p.receive('face'))
        repeat_face = p.receive('face')
        self.assertIsNone(p.reserve(wheels=True))
        self.assertEqual(self.trace(repeat_face)[-1], ('refused', 'cooldown'))
        self.now += 45
        self.run_event(p.receive('face'))

    def test_shake_grades_cooldown_and_groggy(self):
        p = self.policy
        for situation in ('robot_shaken', 'robot_dizzy', 'robot_annoyed'):
            event = p.receive('shake')
            self.assertEqual(event.situation, situation)
            self.run_event(event, 1.5)
        extra = p.receive('shake')
        self.assertEqual(self.trace(extra)[-1], ('merged', 'groggy_after_repeated_shakes'))
        landing = p.receive('landing')
        self.assertEqual(landing.state, 'merged')
        groggy = p.reserve(wheels=True)
        self.assertEqual(groggy.situation, 'robot_groggy_strong')
        self.assertGreaterEqual(groggy.hold, 1.5)
        self.assertLessEqual(groggy.hold, 3)

    def test_probabilistic_triggers(self):
        p = self.policy
        for kind in ('fist_bump', 'hiccup'):
            states = {p.receive(kind).state for _ in range(20)}
            self.assertEqual(states, {'pending', 'refused'})

    def test_freeplay_scoring_repetition_needs_and_cap(self):
        freeplay = self.policy.freeplay
        self.assertEqual(freeplay.choose(True, False, unavailable=('exploration',)), 'social')
        freeplay.admitted('social')
        self.now += 1
        self.assertEqual(freeplay.choose(True, False), 'social')
        freeplay.end()
        self.assertEqual(freeplay.scoring._score(0), FAMILIES['social'][1] * .12)
        self.assertNotEqual(freeplay.choose(True, False), 'social')
        self.policy.needs.model.levels[NeedId.ENERGY] = 0
        self.assertEqual(freeplay.choose(True, False), 'calm')
        self.policy.needs.feed()
        self.now += 10
        freeplay.admitted('idle')
        self.now += 60
        with patch.dict(FAMILIES, idle=('fun', 1, 80, 120)):
            freeplay.choose(False, False)
            self.assertIsNone(freeplay.current)

    def test_anti_silence(self):
        for face, threshold in [(True, 20), (False, 30)]:
            self.now = 0
            p = Policy(lambda: self.now, random.Random(4), lambda *_: None)
            p.next_hiccup = p.next_freeplay = 100
            self.now = threshold - .01
            p.background(face, False)
            self.assertFalse(p.pending)
            self.now = threshold
            p.background(face, False)
            self.assertEqual(p.reserve(wheels=True).kind, 'fallback')

    def test_refused_fallback_has_separate_retry_delay(self):
        p = self.policy
        self.now = 30
        attempts = []
        for tick in range(151):
            self.now = 30 + tick / 10
            p.background(False, False)
            event = p.reserve(wheels=True)
            if event:
                attempts.append(self.now)
                p.refuse(event, 'motion_gate:battery')
        self.assertEqual(attempts, [30, 35, 40, 45])
        self.assertEqual(p.last_expression, 0)
        self.assertFalse(p.cooldowns)

    def test_variants_are_weighted_and_respect_mood_angle_repeat_and_cooldown(self):
        library = TriggerLibrary(Path('.'), ())
        library._groups = {'synthetic': [
            {'Name': 'high', 'Mood': 'Happy', 'UseHeadAngle': True, 'HeadAngleMin_Deg': 15,
             'HeadAngleMax_Deg': 35, 'Weight': 200},
            {'Name': 'zero', 'Mood': 'Happy', 'Weight': 0, 'Cooldown_s': 4},
            {'Name': 'default', 'CooldownTime_Sec': 10},
        ]}
        members = library.members(('synthetic',))
        variants = self.policy.variants
        self.assertEqual(variants.choose(members, 'Sad', None).name, 'default')
        self.assertEqual(variants.choose(members, 'Happy', 0).name, 'zero')
        head = math.radians(20)
        pick = variants.choose(members, 'Happy', head)
        self.assertEqual(pick.name, 'high')
        self.assertEqual(variants.cooldowns, {})
        variants.admit(pick)
        self.assertEqual(variants.cooldowns[pick.name], 60)
        self.now = 61
        self.assertEqual(variants.choose(members, 'Happy', head).name, 'zero')
        self.assertEqual(variants.choose([pick], 'Happy', head).name, 'high')
        default = next(member for member in members if member.name == 'default')
        self.assertEqual(variants.choose([pick, default], 'Happy', head).name, 'default')

    def test_needs_offline_cap_and_mood_thresholds(self):
        p = self.policy
        needs = p.needs
        self.assertTrue(all(needs.model.bracket(n) is Bracket.FULL for n in NeedId))
        needs.update(False)
        self.now = 9 * 3600
        needs.update(False)
        self.assertAlmostEqual(needs.model.level(NeedId.ENERGY), 73)
        self.assertIs(needs.model.bracket(NeedId.ENERGY), Bracket.NORMAL)
        self.now += 3600
        needs.update(True)
        self.assertAlmostEqual(needs.model.level(NeedId.ENERGY), 73)
        self.now += 80 * 60
        needs.update(True)
        self.assertIs(needs.model.bracket(NeedId.PLAY), Bracket.WARNING)
        self.now += 800000
        needs.update(True)
        self.assertTrue(all(needs.model.bracket(n) is Bracket.CRITICAL for n in NeedId))
        needs.feed()
        self.assertIs(needs.model.bracket(NeedId.PLAY), Bracket.FULL)
        self.assertIs(needs.model.bracket(NeedId.ENERGY), Bracket.FULL)
        self.assertEqual(needs.model.num_damaged_parts, 0)
        for happy, confident, expected in ((.33, -.29, 'Default'), (.331, 0, 'Happy'),
                                             (-.33, 0, 'Default'), (-.331, 0, 'Sad'),
                                             (.9, -.291, 'Sad')):
            p.mood.emotion_types['Happy'].set(happy)
            p.mood.emotion_types['Confident'].set(confident)
            self.assertEqual(p.mood.simple_mood(), expected)

    def test_frustration_changes_family_and_refuses_wheels(self):
        p = self.policy
        p.freeplay.admitted('idle')
        for _ in range(2):
            p.outcome(False)
        minor = p.reserve(wheels=True)
        self.assertEqual(minor.situation, 'frustrated')
        p.admit(minor, 2)
        self.assertEqual(p.freeplay.excluded, 'idle')
        self.now = 2
        for _ in range(2):
            p.outcome(False)
        major = p.reserve(wheels=True)
        self.assertEqual(major.situation, 'frustrated_strong')
        wheel = p.receive('freeplay', family='exploration', situation='explore_look', wheels=True)
        self.assertIsNone(p.reserve(wheels=False))
        self.assertEqual(self.trace(wheel)[-1], ('refused', 'wheels_disabled'))


class SessionTests(unittest.TestCase):
    def test_selector_routes_exactly_one_policy(self):
        for value in (None, '', 'ORIGINAL', 'other', 'original'):
            environ = {} if value is None else {'COZMONAUTE_MOTEUR': value}
            with self.subTest(value=value), patch.dict('os.environ', environ, clear=True):
                self.assertEqual(original_enabled(), value == 'original')
                s = RobotSession()
                try:
                    with patch.object(s, '_moteur_tick') as original, patch.object(s, '_retry_reactions') as legacy:
                        s._brain_tick(0)
                        self.assertEqual(original.call_count, int(value == 'original'))
                        legacy.assert_called_once_with(0)
                finally:
                    s.close()

    def test_no_reference_to_client_driving_brain(self):
        root = Path(__file__).resolve().parents[1] / 'cozmonaute'
        integration = ('robot.py', 'session/moteur.py', 'session/brain_loop.py', 'session/clips.py')
        for path in [*(root / 'moteur').glob('*.py'), *(root / name for name in integration)]:
            source = path.read_text()
            self.assertNotIn('pycozmo.brain', source)
            for node in ast.walk(ast.parse(source)):
                if isinstance(node, ast.ImportFrom) and node.module == 'pycozmo':
                    self.assertNotIn('brain', [alias.name for alias in node.names])

    @patch.dict('os.environ', {'COZMONAUTE_MOTEUR': 'original'})
    def test_original_uses_gate_and_stop_cancels_queue(self):
        s = RobotSession(companion_wheels=False)
        try:
            with s.lock:
                c = s.client = FakeRobot()
                c.enable_animations = lambda enabled: None
                c.play_anim_ppclip = lambda clip: c.commands.append(("clip", clip))
                s.phase, s.lifecycle = 'connected', 'awake'
                s.state_at = now = time.monotonic()
                s.brain.start(now)
                s._moteur_body(c, now)
                c.robot_status = 8
                voltage = c.battery_voltage
                s.moteur.needs.feed()
                self.assertEqual(c.battery_voltage, voltage)
                with patch.object(s.brain, 'step', side_effect=AssertionError('legacy policy ran')), \
                        patch.object(s.motion, 'play_clip', wraps=s.motion.play_clip) as play:
                    with patch.object(s.motion, 'play_clip', return_value=Refusal('cliff', 'test')):
                        s._brain_tick(now)
                    self.assertIsNone(s.moteur.active)
                    self.assertFalse(s.moteur.cooldowns)
                    pickup = s.moteur.receive('pickup')
                    s._brain_tick(now)
                    play.assert_called_once()
                    self.assertEqual(play.call_args.args[0], 'secousse')
                    self.assertEqual(pickup.state, 'admitted')
                    self.assertEqual(s.moteur.active.kind, 'pickup')
                    pending = s.moteur.receive('face')
                    wheels = s.moteur.receive('freeplay', family='exploration', situation='explore_look', wheels=True)
                    s._brain_tick(now)
                    self.assertEqual(pending.state, 'pending')
                    self.assertEqual(wheels.state, 'refused')
                    play.assert_called_once()
                    s.command('stop', {})
                    self.assertTrue(s.motion.stop_latched)
                    self.assertEqual(pending.state, 'refused')
                    self.assertIsNone(s.moteur.active)
                    s._brain_tick(now)
                    play.assert_called_once()
        finally:
            s.close()

class OriginalRegressionTests(unittest.TestCase):
    def setUp(self):
        self.env = patch.dict('os.environ', {'COZMONAUTE_MOTEUR': 'original'})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.s = s = RobotSession()
        self.addCleanup(s.close)
        self.c = c = FakeRobot()
        c.enable_animations = Mock()
        c.play_anim_ppclip = Mock()
        # RobotSession may start a monitor. Keep manual ticks deterministic.
        s.lock.acquire()
        self.addCleanup(s.lock.release)
        s.client, s.phase, s.lifecycle = c, 'connected', 'awake'
        s.vocalizations_enabled = False
        self.now = s.state_at = time.monotonic()
        s.brain.start(self.now)
        s.moteur.next_hiccup = s.moteur.next_freeplay = math.inf

    def tick(self, offset=0):
        with patch.object(self.s, '_connect_available_cube'):
            self.s.state_at = self.now + offset
            self.s._brain_tick(self.now + offset)

    def test_battery_refusal_backs_off_after_playback_attempt(self):
        s = self.s
        engine = s.moteur
        engine.last_expression = self.now - 30
        self.c.battery_voltage = 3.0

        def run_worker(*, target, args, **kwargs):
            return Mock(start=lambda: target(*args))

        with patch('cozmonaute.session.moteur.threading.Thread', side_effect=run_worker), \
                patch.object(s.motion, 'play_clip', return_value=Refusal('battery', 'test')) as play, \
                patch.object(s, '_event') as journal:
            self.tick()
            for offset in (.1, .2, .3, 1, 2):
                self.tick(offset)
            play.assert_called_once()
            journal.assert_any_call('1 fallback/bored refused (motion_gate:battery)', category='robot.moteur')
            self.assertFalse(engine.cooldowns)
            self.assertIsNone(engine.active)

    def test_legacy_queue_plays_expires_and_refuses_with_trace(self):
        s = self.s
        s.companion_busy_until = self.now + .1
        s._companion_react('cube_colour', self.c, self.now)
        self.assertEqual([item.situation for item in s.reactions.pending], ['cube_colour'])
        s.reactions.pending.append(Pending('robot_greeting', self.now - 3, self.now, None, s.brain_generation))
        s.reactions.pending.append(Pending('game_finish_win', self.now, self.now + 2, None, s.brain_generation - 1))
        with patch('cozmonaute.session.clips.threading.Thread') as thread, patch.object(s, '_event') as event:
            self.tick(.2)
            worker = thread.call_args.kwargs
            self.assertEqual(worker['args'][5], 'cube_colour')
            with patch.object(s, '_try_play_companion_clip', return_value=True):
                worker['target'](*worker['args'], **worker['kwargs'])
            event.assert_any_call('cube_colour played', category='robot.reaction')
            event.assert_any_call('robot_greeting expired', category='robot.reaction')
            event.assert_any_call('game_finish_win refused:superseded', category='robot.reaction')
        self.assertFalse(s.reactions.pending)

    def test_game_retry_retains_legacy_context(self):
        s = self.s
        s.game = Mock(active=True, state='waking')
        context = s.game_generation, s.game.state
        item = Pending('game_body_wake', self.now, self.now + 2, None, s.brain_generation, context)
        s.reactions.pending.append(item)
        with patch.object(s, '_companion_react') as react:
            self.tick()
            react.assert_called_once_with(item.situation, self.c, self.now, None, pending=item)
        s.game = Mock(active=False)

    def test_activity_owners_block_exploration_and_freeplay(self):
        s = self.s
        s.companion_wheels = s.companion_explore = True
        event = s.moteur.receive('freeplay', situation='explore_look', family='exploration', wheels=True)
        with patch.object(s, '_start_explore') as explore, patch.object(s.moteur, 'background') as background:
            for slot in ('searching', 'escape_lease', 'cube_play', 'cube_search', 'put_down_run',
                         'fw_dock', 'learning_trial'):
                with self.subTest(slot=slot), patch.object(s, slot, True):
                    self.tick()
                    self.assertEqual(event.state, 'pending')
            s.escape.steps.append(object())
            self.tick()
            s.escape.steps.clear()
            with patch.object(s, '_preparing_game', return_value=True):
                self.tick()
            explore.assert_not_called()
            background.assert_not_called()
            self.tick()
            explore.assert_called_once()

    def test_search_started_during_clip_build_keeps_media_ownership(self):
        s = self.s
        event = s.moteur.receive('freeplay', situation='fun', family='idle')
        with patch('cozmonaute.session.moteur.threading.Thread') as thread:
            self.tick()
        self.assertEqual(event.state, 'reserved')
        worker = thread.call_args.kwargs
        with patch.object(s, 'searching', True), patch.object(s.motion, 'play_clip') as play:
            worker['target'](*worker['args'])
            play.assert_not_called()
        self.assertEqual(event.state, 'pending')
        self.assertIsNone(s.moteur.active)

    def test_user_search_takes_over_admitted_exploration_and_keeps_sweeping(self):
        s, c = self.s, self.c
        place(c)
        c.set_lift_height = Mock()
        s.companion_wheels = s.companion_explore = True
        engine = s.moteur
        event = engine.receive('freeplay', situation='explore_look', family='exploration', wheels=True)
        self.tick()
        s.explore.pause_until = self.now
        s._explore_tick(self.now)
        self.assertEqual(event.state, 'admitted')
        self.assertEqual(s.motion.origin, 'compagnon')

        s.autonomy = s.camera_enabled = True
        s.vision = Mock()
        s.face_time = self.now
        s.command('search', {'enabled': True})
        now = s.search_started
        c.commands.clear()
        s._search_tick(now)
        s._explore_tick(now)
        self.assertIsNone(s.explore)
        self.assertEqual(event.state, 'interrupted')
        self.assertEqual(s.motion.origin, 'interface')
        self.assertAlmostEqual(s.drive_deadline, now + .6)
        s._drive_deadline_tick(now + .61)
        s.state_at = s.face_time = time.monotonic()
        s._search_tick(now + 1.25)
        self.assertTrue(s.searching)
        self.assertTrue(s.search_wheels_active)
        self.assertEqual(s.search_step, 2)
        self.assertEqual(c.commands.count(('drive', -25, 25)), 2)
        self.assertFalse(engine.failures)

    def test_raw_cliff_on_charger_keeps_landing_pending_until_expiry(self):
        s, c = self.s, self.c
        c.robot_status = 0x5000
        clock = Mock(return_value=self.now)
        with patch.object(s.moteur, 'clock', clock), patch.object(s, '_near_charger', return_value=True), \
                patch.object(s, '_event') as journal, patch.object(s, '_moteur_play') as play:
            event = s.moteur.receive('landing', situation='put_down')
            for tick in range(41):
                clock.return_value = self.now + tick / 10
                self.tick(tick / 10)
            play.assert_not_called()
        self.assertEqual([call.args[0].split()[2] for call in journal.call_args_list
                          if call.kwargs.get('category') == 'robot.moteur'],
                         ['received', 'pending', 'expired'])
        self.assertEqual(event.state, 'expired')

    def test_groggy_mood_follows_admitted_recovery(self):
        s = self.s
        with patch.object(s, '_mood_event') as mood:
            for severity, expected in ((1, 'secoue_apres'), (2, 'secoue_fort')):
                with self.subTest(severity=severity):
                    s.moteur.groggy = severity
                    event = s.moteur.recover()
                    self.tick()
                    self.assertEqual(event.state, 'admitted')
                    mood.assert_called_once_with(expected, apply_needs=False)
                    mood.reset_mock()
                    s.moteur.finish()
                    s.companion_busy_until = 0

    def test_retreat_completion_merges_with_recent_cliff_expression(self):
        s, c = self.s, self.c
        clock = Mock(return_value=self.now)
        with patch.object(s.moteur, 'clock', clock), patch.object(s, '_event') as journal:
            cliff = s.moteur.receive('cliff')
            s.moteur.admit(s.moteur.reserve(wheels=True), self.now + 1)
            clock.return_value = self.now + 3
            s.moteur.advance()
            self.assertEqual(cliff.state, 'done')
            s._run_retreat_commands(c, [('done', 'safe')], clock.return_value)
            self.assertFalse(s.moteur.pending)
            journal.assert_any_call('2 cliff/cliff merged (cliff_event_1)', category='robot.moteur')
            clock.return_value = self.now + s.moteur.CLIFF_MERGE_S
            self.assertEqual(s.moteur.receive('cliff').state, 'pending')

    def test_charger_seed_stop_resume_and_flicker(self):
        s, c = self.s, self.c
        c.robot_status = 0x1000
        with patch.object(s.moteur, 'receive', wraps=s.moteur.receive) as receive:
            self.tick()
            s.command('stop', {})
            self.tick(.1)
            s.command('resume', {})
            s.brain.start(self.now + .2)
            self.tick(.2)
            for offset, flag in ((.3, 0), (.4, 0x1000), (.5, 0), (.6, 0x1000)):
                c.robot_status = flag
                self.tick(offset)
            receive.assert_not_called()
            # A sustained disconnect and reconnect establishes a new contact.
            c.robot_status = 0
            self.tick(.7)
            self.tick(1.1)
            c.robot_status = 0x1000
            with patch.object(s.moteur, 'reserve', return_value=None):
                self.tick(1.2)
                self.tick(1.6)
                c.robot_status = 0
                self.tick(1.7)
                self.tick(2.1)
                c.robot_status = 0x1000
                self.tick(2.2)
                self.tick(2.6)
            receive.assert_called_once_with('landing', situation='placed_on_charger')

    def test_put_down_survives_flicker_during_release(self):
        s, c = self.s, self.c
        with patch.object(s.moteur, 'reserve', return_value=None):
            c.robot_status = 8
            self.tick()
            c.robot_status = 0x1000
            self.tick(.1)
            self.assertFalse(s.moteur.pending)
            c.robot_status = 0
            self.tick(.2)
        self.assertEqual([(e.kind, e.situation) for e in s.moteur.pending], [('landing', 'put_down')])

    def test_pickup_applies_legacy_mood_once_per_edge(self):
        s = self.s
        with patch.object(s, '_mood_event') as mood, patch.object(s.moteur, 'reserve', return_value=None):
            self.tick()
            self.c.robot_status = 8
            self.tick(.1)
            self.tick(.2)
            mood.assert_called_once_with('souleve', apply_needs=True)
            self.assertEqual(s.moteur.pending[0].kind, 'pickup')

    def test_first_face_commits_milestone_and_submits_at_cooldown(self):
        s = self.s
        s.life = {'stade': 'adulte'}
        s.first_face_pending = True
        s.last_face_seen_at = self.now
        with patch.object(s.memoire, 'add_milestone') as milestone, \
                patch('cozmonaute.session.moteur.threading.Thread') as thread:
            self.tick()
            args = thread.call_args.kwargs['args']
            self.assertEqual(args[0].situation, 'first_face')
            self.assertTrue(s.first_face_pending)
            with patch.object(s, '_try_play_companion_clip',
                              side_effect=lambda *a, on_admitted, **kw: on_admitted()):
                s._moteur_play(*args)
            self.assertFalse(s.first_face_pending)
            self.assertEqual(milestone.call_args.args[0], 'premier_visage')
            thread.reset_mock()
            s.last_face_seen_at = self.now + 6
            with patch.object(s.moteur, 'background'):
                self.tick(6)
            thread.assert_not_called()
            self.assertFalse(s.moteur.pending)

    def test_stale_face_and_fist_bump_wait_and_expire(self):
        s = self.s
        face = s.moteur.receive('face')
        with patch.object(s.moteur, '_probable', return_value=True):
            bump = s.moteur.receive('fist_bump')
        with patch('cozmonaute.session.moteur.threading.Thread') as thread:
            self.tick()
            self.assertEqual([face.state, bump.state], ['pending', 'pending'])
            with patch.object(s.moteur, 'clock', return_value=self.now + 36), \
                    patch.object(s.moteur, 'background'):
                self.tick(36)
            self.assertEqual([face.state, bump.state], ['expired', 'expired'])
            thread.assert_not_called()

    def test_session_events_replenish_needs_without_changing_battery(self):
        s = self.s
        model = s.moteur.needs.model
        voltage = self.c.battery_voltage
        model.levels.update(dict.fromkeys(NeedId, 0))
        s._mood_event('visage_vu')
        self.assertGreater(model.level(NeedId.PLAY), 0)
        self.assertEqual(model.level(NeedId.ENERGY), 0)
        self.c.robot_status = 0x2000
        self.tick()
        self.tick(s.MOTEUR_CHARGE_INTERVAL_S)
        self.assertGreater(model.level(NeedId.ENERGY), 0)
        s._remember('jeu_fini', data={'jeu': 'test', 'gagne': True})
        self.assertIs(model.bracket(NeedId.PLAY), Bracket.FULL)
        self.assertIs(model.bracket(NeedId.ENERGY), Bracket.FULL)
        s._mood_event('entretien')
        self.assertIs(model.bracket(NeedId.REPAIR), Bracket.FULL)
        self.assertEqual(model.num_damaged_parts, 0)
        self.assertEqual(self.c.battery_voltage, voltage)
