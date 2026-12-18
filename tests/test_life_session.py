"""Life wiring against a fake robot, plus a real protocol reconnection when UDP is available."""
import datetime
from pathlib import Path
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from cozmonaute import life
from cozmonaute.memory import Memoire, iso
from cozmonaute.robot import RobotSession
from test_robot import FakeRobot, place


class SessionFixture:
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name) / 'memoire'
        self.wall = [datetime.datetime(2026, 11, 20, 12).astimezone().timestamp()]
        self.s = self.new_session()

    def new_session(self):
        session = RobotSession(memoire=Memoire(self.root, clock=lambda: self.wall[0]))
        session.closed.set()
        session.watchdog.join(timeout=2)
        robot = FakeRobot()
        robot.serial_number = 0x2468
        robot.head_angle = SimpleNamespace(radians=0.0)
        robot.lift_position = SimpleNamespace(height=SimpleNamespace(mm=0))
        place(robot)
        session.client, session.phase, session.state_at = robot, 'connected', time.monotonic()
        session._open_memory(robot, session.connection_generation)
        self.addCleanup(session.close)
        return session

    def born(self, days=0, stage='bebe'):
        self.s.life.update(naissance_a=iso(self.wall[0] - days * life.DAY), stade=stage,
                           stade_depuis=iso(self.wall[0] - days * life.DAY))
        self.s.memoire.set_life(**self.s.life)
        self.s.newborn = False
        self.s._life_tick(force=True)

    def reconnect(self, after=0):
        self.s._disconnect_now()
        self.s.close()
        self.wall[0] += after
        self.s = self.new_session()


class LifeWiringTests(SessionFixture, unittest.TestCase):
    def test_adult_is_reachable_without_unproduced_competency_milestones(self):
        self.born(days=31, stage='enfant')
        self.assertEqual(self.s.status()['vie']['besoins_prochain_stade']['skills'], 0)
        for _ in range(life.STAGE_ADULTE_MIN_VISITS):
            self.s.memoire.record('visage_vu')
        for _ in range(life.STAGE_ADULTE_MIN_GAMES):
            self.s.memoire.record('jeu_fini')
        self.s._life_tick(force=True)
        self.assertEqual(self.s.status()['vie']['stade'], 'adulte')
        self.assertEqual(self.s.status()['vie']['besoins_prochain_stade'], {})

    def test_a_full_night_on_the_charger_stays_calm_and_never_leaves(self):
        self.born()
        s, now = self.s, time.monotonic()
        self.wall[0] = datetime.datetime(2026, 11, 20, 22).astimezone().timestamp()
        wall_start = self.wall[0]
        s._life_tick(force=True)
        s.brain.start(now)
        transitions = []

        def lifecycle(kind, client):
            transitions.append(kind)
            s.lifecycle = 'asleep' if kind == 'sleep' else 'awake'

        with patch.object(s, '_start_lifecycle', side_effect=lifecycle), \
                patch.object(s, '_companion_react'), patch.object(s, '_start_charger_exit') as leave:
            # Charging at bedtime, then a full battery for the rest of the night.
            for elapsed in range(0, 9 * 3600, 15):
                tick = now + elapsed
                self.wall[0] = wall_start + elapsed
                s._life_tick(now=tick)
                s.state_at = tick
                s.client.robot_status = 0x3000 if elapsed < 60 else 0x1000
                s.client.battery_voltage = 4.2
                s._track_charge_time(True, tick, charging=elapsed < 60)
                s._needs_tick(tick)
                s._companion_sleep_tick(tick)
                s._brain_tick(tick)
            self.assertEqual(transitions, [], 'no autonomous sleep in the single engine')
            leave.assert_not_called()
            self.assertEqual(s.lifecycle, 'awake')
            self.assertFalse(any(c[0] == 'drive' and (c[1] or c[2]) for c in s.client.commands))
            self.wall[0] = wall_start + 9 * 3600
            s._life_tick(force=True)
            s.state_at = now + 9 * 3600
            s._companion_sleep_tick(s.state_at)
            self.assertEqual(transitions, [])

    def test_night_still_wakes_on_touch_and_respects_the_awake_delay(self):
        self.born()
        s, now = self.s, time.monotonic()
        s.day_phase = life.compute_day_phase('23:00')
        s.brain.start(now)
        s.lifecycle = 'asleep'
        s.client.robot_status = 0x3000
        s.poked_at = now
        with patch.object(s, '_start_lifecycle') as lifecycle:
            s._companion_sleep_tick(now)
            lifecycle.assert_called_once_with('wake', s.client)
        s.lifecycle, s.poked_at = 'awake', None
        s.state_at = now + 1
        with patch.object(s, '_start_lifecycle') as lifecycle:
            s._brain_tick(now + 1)
            lifecycle.assert_not_called()

    def test_night_does_not_return_home_by_itself(self):
        self.born()
        s, now = self.s, time.monotonic()
        self.wall[0] = datetime.datetime(2026, 11, 20, 23).astimezone().timestamp()
        s._life_tick(force=True)
        s.charger_home = (-100, 0, 0, 1)
        s.brain.start(now)
        with patch.object(s, '_go_home') as home:
            s.state_at = now
            s._brain_tick(now)
            s.brain.start(now + 1)
            self.wall[0] += 3 * 3600
            s._life_tick(force=True)
            s.state_at = now + 2
            s._brain_tick(now + 2)
            home.assert_not_called()

    def test_stage_progresses_with_real_experience_and_is_never_regressed(self):
        self.born(days=4)
        self.assertEqual(self.s.status()['vie']['stade'], 'bebe')
        for _ in range(3):
            self.s.memoire.record('visage_vu')
        for _ in range(2):
            self.s.memoire.record('jeu_fini')
        self.s._life_tick(force=True)
        self.s.memoire.flush()
        self.assertEqual(self.s.status()['vie']['stade'], 'enfant')
        self.assertEqual(self.s.memoire.life()['stade'], 'enfant')
        self.assertEqual([(m['type'], m['sujet']) for m in self.s.memoire.milestones()].count(('stade', 'enfant')), 1)
        self.s._life_tick(force=True)
        self.s.memoire.flush()
        self.assertEqual(len([m for m in self.s.memoire.milestones() if m['type'] == 'stade']), 1)
        self.s.memoire.erase('avant', before=self.wall[0] + 1)
        self.s._life_tick(force=True)
        self.assertEqual(self.s.status()['vie']['stade'], 'enfant')

    def test_missed_birthdays_and_persisted_first_cube_are_recorded_once(self):
        self.born(days=40)
        self.s.memoire.record('cube_retrouve')
        for _ in range(2):
            self.s._life_tick(force=True)
        self.s.memoire.flush()
        milestones = self.s.memoire.milestones()
        self.assertEqual(len([m for m in milestones if m['type'] == 'premier_cube']), 1)
        self.assertEqual([m['sujet'] for m in milestones if m['type'] == 'anniversaire'], ['1_semaine', '1_mois'])
        self.assertIsNotNone(self.s.status()['vie']['prochain_anniversaire'])
        self.assertEqual(len(milestones), len({(m['type'], m['sujet']) for m in milestones}))

    def test_periodic_refresh_and_local_bedtime_feed_the_day_phase(self):
        self.born()
        self.s.memoire.set_life(heure_coucher='21:00')
        self.wall[0] = datetime.datetime(2026, 11, 20, 22).astimezone().timestamp()
        # life_updated_at holds the host's time.monotonic() (its uptime). Near a power of two, (tick + period) - tick
        # rounds below the period and the exact-boundary refresh is skipped, so pin a representable tick instead.
        tick = self.s.life_updated_at = 4096.0
        self.s._life_tick(tick + self.s.LIFE_UPDATE_PERIOD - 1)
        self.assertEqual(self.s.status()['vie']['phase'], 'journee')
        self.s._life_tick(tick + self.s.LIFE_UPDATE_PERIOD)
        self.assertEqual(self.s.day_phase.phase, 'nuit')
        self.assertTrue(self.s.day_phase.sleepy and self.s.day_phase.quiet_reactions)
        self.assertEqual(self.s.stage_behavior.unlocked_games, ('inspect', 'tap'))
        self.assertEqual(self.s.stage_behavior.activity_level, .5)

    def test_holidays_freeze_age_needs_and_moods_across_reconnection(self):
        self.born(days=5)
        self.s._mood_event('cube_retrouve')
        self.s.besoins.needs['repos'] = .83
        self.s.start_holidays()
        age = self.s.status()['vie']['age_s']
        needs = self.s.besoins.values()
        mood = self.s.humeurs.values()['confiance']
        self.reconnect(after=10 * life.DAY)
        self.assertTrue(self.s.status()['vie']['vacances'])
        self.assertAlmostEqual(self.s.status()['vie']['age_s'], age)
        self.assertEqual(self.s.besoins.values(), needs)
        self.assertAlmostEqual(self.s.humeurs.values()['confiance'], mood, places=3)
        self.assertIsNone(self.s.reunion)
        result = self.s.stop_holidays()
        self.assertFalse(result['vacances'])
        self.assertEqual(result['vacances_cumul_s'], 10 * life.DAY)
        self.assertAlmostEqual(result['age_s'], age)
        self.s.stop_holidays()
        self.assertEqual(self.s.memoire.life()['vacances_cumul_s'], 10 * life.DAY)
        self.reconnect(after=60)
        self.assertAlmostEqual(self.s.status()['vie']['age_s'], age + 60)

    def test_activity_mid_holiday_keeps_only_the_remaining_holiday_out_of_absence(self):
        self.born(days=5)
        s = self.s
        s.memoire.add_milestone('premier_visage', 'Premier visage')
        s.start_holidays()
        s.memoire.flush()
        s._disconnect_now()
        s.close()
        self.wall[0] += 5 * life.DAY
        memory = Memoire(self.root, clock=lambda: self.wall[0])
        memory.open(0x2468)
        memory.record('touche')
        memory.flush()
        self.assertEqual(memory.life()['activite_vacances_cumul_s'], 5 * life.DAY)
        self.wall[0] += 5 * life.DAY
        memory.set_life(**life.end_holidays(memory.life(), self.wall[0]))
        memory.close()
        self.wall[0] += 3 * life.DAY
        self.s = self.new_session()
        self.assertAlmostEqual(self.s.reunion['days'], 3)

    def test_long_absence_reuses_reunion_path_and_neutralizes_without_losing_traits(self):
        self.born(days=5)
        self.s.first_face_pending = False
        self.s.memoire.add_milestone('premier_visage', 'Premier visage')
        self.s._mood_event('jeu_gagne')
        self.s.besoins.needs['repos'] = .1
        trait = self.s.besoins.traits()['joueur']
        self.reconnect(after=8 * life.DAY)
        self.assertEqual(self.s.reunion['level'], 'chaleureux')
        self.assertGreater(self.s.reunion['joy_scale'], 1)
        self.assertEqual(self.s.humeurs.values()['envie_de_jouer'], 0)
        self.assertEqual(self.s.besoins.values()['repos'], .7)
        self.assertEqual(self.s.besoins.traits()['joueur'], trait)

    def test_disconnected_birthdays_are_recorded_at_their_due_date(self):
        self.born(days=6)
        due = self.wall[0] + life.DAY
        self.reconnect(after=3 * life.DAY)
        self.s.memoire.flush()
        birthdays = [m for m in self.s.memoire.milestones() if m['type'] == 'anniversaire']
        self.assertEqual([(m['sujet'], m['a']) for m in birthdays], [('1_semaine', iso(due))])
        self.s._life_tick(force=True)
        self.s.memoire.flush()
        self.assertEqual([m for m in self.s.memoire.milestones() if m['type'] == 'anniversaire'], birthdays)

    def test_erasure_baseline_blocks_even_unrecorded_old_birthdays(self):
        self.born(days=6)
        birth = life.to_datetime(self.s.life['naissance_a'])
        self.wall[0] += 10 * life.DAY
        self.s.memoire.erase('avant', before=self.wall[0])
        self.reconnect(after=20 * life.DAY)
        self.s.memoire.flush()
        birthdays = [m for m in self.s.memoire.milestones() if m['type'] == 'anniversaire']
        self.assertEqual([(m['sujet'], m['a']) for m in birthdays],
                         [('1_mois', iso(life.add_months(birth, 1).timestamp()))])

    def test_finished_holidays_do_not_count_as_absence_after_reconnection(self):
        self.born(days=5)
        s = self.s
        s.memoire.add_milestone('premier_visage', 'Premier visage')
        s.start_holidays()
        s.memoire.flush()
        s._disconnect_now()
        s.close()
        self.wall[0] += 10 * life.DAY
        # End holidays in persistence without recording any new activity.
        memory = Memoire(self.root, clock=lambda: self.wall[0])
        memory.open(0x2468)
        memory.set_life(**life.end_holidays(memory.life(), self.wall[0]))
        memory.close()
        self.wall[0] += life.DAY
        self.s = self.new_session()
        self.assertIsNone(self.s.reunion)
        self.assertAlmostEqual(self.s.status()['vie']['age_s'], 6 * life.DAY)

    def test_legacy_undated_stage_is_not_a_new_stage_milestone(self):
        self.born(days=40, stage='adulte')
        self.s.memoire.set_life(stade_depuis=None)
        self.s._life_tick(force=True)
        self.s.memoire.flush()
        self.assertFalse(any(m['type'] == 'stade' for m in self.s.memoire.milestones()))
        self.assertEqual(self.s.status()['vie']['stade'], 'adulte')

    def test_full_erase_suspends_birth_and_first_face_before_touching_the_disk(self):
        self.born()
        s = self.s
        erase = s.memoire.erase

        def erasing(*args, **kwargs):
            self.assertFalse(s.lock._is_owned())
            self.assertTrue(s.life_paused)
            self.assertIsNone(s.life)
            self.assertFalse(s.first_face_pending)
            s._record_birth()
            s._life_met('first_face')
            s._life_tick(force=True)
            return erase(*args, **kwargs)

        with patch.object(s.memoire, 'erase', side_effect=erasing):
            s.memory_erase({'portee': 'tout'})
        s.memoire.flush()
        self.assertEqual(s.memoire.milestones(), [])
        self.assertIsNone(s.memoire.life()['naissance_a'])
        self.assertEqual(s.memoire.life()['oubli_avant'], iso(self.wall[0]))

    def test_life_reads_and_flush_never_hold_the_robot_lock(self):
        self.born(days=4)
        s = self.s
        completed = threading.Event()
        original = s.memoire.flush

        def flush(*args, **kwargs):
            self.assertFalse(s.lock._is_owned())
            return original(*args, **kwargs)

        original_refresh = s._refresh_life
        errors = []
        def refresh(generation):
            try:
                original_refresh(generation)
            except Exception as exc:
                errors.append(exc)
            finally:
                completed.set()

        with patch.object(s.memoire, 'flush', side_effect=flush), \
                patch.object(s.memoire, 'life', side_effect=lambda: self.read_without_robot_lock(s)), \
                patch.object(s, '_refresh_life', side_effect=refresh):
            with s.lock:
                s._life_tick(force=True)
            self.assertTrue(completed.wait(3))
        self.assertEqual(errors, [])

    def read_without_robot_lock(self, session):
        self.assertFalse(session.lock._is_owned())
        return session.memoire._read('SELECT * FROM vie WHERE id = 1')[0]

    def test_erased_milestones_stay_erased_after_ticks_and_reconnection(self):
        self.born(days=40, stage='adulte')
        s = self.s
        for kind, subject in (('naissance', None), ('premier_cube', None), ('anniversaire', '1_mois'), ('stade', 'adulte')):
            s.memoire.add_milestone(kind, 'Souvenir', subject=subject, at=iso(self.wall[0] - 1))
        s.memoire.record('cube_retrouve')
        s.memoire.flush()
        # Keep stale RAM evidence deliberately; persisted erasure must win.
        s.cube_seen = {'at': time.monotonic(), 'distance': 100, 'xy': (100, 0)}
        s.life['stade_depuis'] = iso(self.wall[0])
        tomorrow = datetime.date.fromtimestamp(self.wall[0]) + datetime.timedelta(days=1)
        s.memory_erase({'portee': 'avant', 'avant': tomorrow.isoformat()})
        for _ in range(6):
            self.wall[0] += 60
            s._life_tick(force=True)
        s.memoire.flush()
        self.assertEqual(s.memoire.milestones(), [])
        self.reconnect()
        s = self.s
        s._life_tick(force=True)
        s.memoire.flush()
        self.assertEqual(s.memoire.milestones(), [])
        self.assertEqual(s.life['stade'], 'adulte')
        s.memory_erase({'portee': 'tout'})
        self.assertIsNone(s.life)
        for _ in range(6):
            self.wall[0] += 60
            s._life_tick(force=True)
        s.memoire.flush()
        self.assertEqual(s.memoire.milestones(), [])
        self.assertIsNone(s.memoire.life()['naissance_a'])

    def test_naming_invalidates_a_refresh_already_reading_the_old_life(self):
        self.born(days=4)
        s = self.s
        original = s.memoire.life
        previous_info = dict(s.life_info)

        def read():
            life = original()
            # Complete a setter after the snapshot was read, before it is applied.
            with patch.object(s, 'memory_view', return_value={}):
                s.memory_name({'nom': 'Cosmo'})
            return life

        with patch.object(s.memoire, 'life', side_effect=read):
            s._life_tick(force=True)
        self.assertEqual(s._life_status()['name'], 'Cosmo')
        self.assertEqual(s.memoire.life()['nom'], 'Cosmo')
        self.assertEqual(s.life_info, previous_info)
        s._life_tick(force=True)
        self.assertEqual(s._life_status()['name'], 'Cosmo')

    def test_naming_invalidates_the_initial_memory_snapshot_too(self):
        self.born(days=4)
        s = self.s
        original = s.memoire.life

        def read():
            life = original()
            with patch.object(s, 'memory_view', return_value={}):
                s.memory_name({'nom': 'Cosmo'})
            return life

        with patch.object(s.memoire, 'life', side_effect=read), \
                patch.object(s, '_life_tick'):
            s._read_memory(s.client, s.connection_generation)
        self.assertEqual(s._life_status()['name'], 'Cosmo')
        self.assertEqual(s.memoire.life()['nom'], 'Cosmo')

    def test_erasure_invalidates_all_character_state_in_the_initial_snapshot(self):
        self.born(days=4)
        s = self.s
        s.besoins.needs['repos'] = .1
        s._save_moods(force=True)
        s.memoire.flush()
        original = s.memoire.life

        def read():
            life = original()
            with patch.object(s, 'memory_view', return_value={}):
                s.memory_erase({'portee': 'tout'})
            return life

        with patch.object(s.memoire, 'life', side_effect=read), \
                patch.object(s, '_restore_world') as restore_world:
            s._read_memory(s.client, s.connection_generation)
        self.assertIsNone(s.life)
        self.assertIsNone(s.life_info)
        self.assertGreater(s.besoins.values()['repos'], .1)
        restore_world.assert_not_called()

    def test_full_erase_invalidates_a_refresh_already_reading_the_old_life(self):
        self.born(days=7)
        s = self.s
        entered, resume = threading.Event(), threading.Event()
        original = s.memoire.life
        errors = []
        def read():
            life = original()
            entered.set()
            if not resume.wait(3):
                errors.append('refresh did not resume')
            return life
        with patch.object(s.memoire, 'life', side_effect=read):
            worker = threading.Thread(target=s._life_tick, kwargs={'force': True})
            worker.start()
            try:
                self.assertTrue(entered.wait(3))
                with patch.object(s, 'memory_view', return_value={}):
                    s.memory_erase({'portee': 'tout'})
                self.assertIsNone(s.life)
            finally:
                resume.set()
                worker.join(3)
        self.assertFalse(worker.is_alive())
        self.assertEqual(errors, [])
        s.memoire.flush()
        self.assertEqual(s.memoire.milestones(), [])
        self.assertIsNone(s.memoire.life()['naissance_a'])

    def test_full_battery_and_long_stay_stay_calm_all_night(self):
        self.born(stage='adulte')
        s, now = self.s, time.monotonic()
        s.day_phase = life.compute_day_phase('23:00')
        s.brain.start(now)
        s.client.robot_status, s.client.battery_voltage = 0x1000, 4.2
        s._track_charge_time(True, now - 12 * 3600, charging=False)
        transitions = []
        def lifecycle(kind, client):
            transitions.append(kind)
            s.lifecycle = 'asleep' if kind == 'sleep' else 'awake'
        with patch.object(s, '_start_lifecycle', side_effect=lifecycle), \
                patch.object(s, '_companion_react'), patch.object(s, '_start_charger_exit') as leave:
            for elapsed in range(0, 8 * 3600, 30):
                tick = now + elapsed
                s.state_at = tick
                s._companion_sleep_tick(tick)
                s._brain_tick(tick)
            self.assertEqual(transitions, [], 'no autonomous sleep in the single engine')
            leave.assert_not_called()
            self.assertEqual(s.lifecycle, 'awake')
            # A manually slept robot still wakes on touch.
            s.lifecycle = 'asleep'
            s.poked_at, s.state_at = now + 8 * 3600, now + 8 * 3600
            s._companion_sleep_tick(s.state_at)
            self.assertEqual(transitions, ['wake'])


class LifeSimulatorTests(unittest.TestCase):
    def test_status_and_needs_survive_a_wire_protocol_reconnection(self):
        from cozmonaute.simulator import (close_session, connect_session, loopback_available,
                                          make_session, start_simulator, wait_until)
        available, reason = loopback_available('127.0.0.213')
        if not available:
            self.skipTest('UDP sur la boucle locale indisponible : ' + str(reason))
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        sim = start_simulator(host='127.0.0.213', markers=False, serial=0x332211)
        self.addCleanup(sim.stop)
        root = Path(temporary.name) / 'memoire'
        memory = Memoire(root)
        memory.open(0x332211)
        memory.set_life(naissance_a=iso(time.time() - 4 * life.DAY), stade='enfant')
        memory.close()
        first = make_session(memoire=Memoire(root))
        self.addCleanup(close_session, first)
        connect_session(first, sim, wake=False, companion=False)
        self.assertTrue(wait_until(lambda: first.status()['vie'] is not None, 5))
        with first.lock:
            first.besoins.needs['jeu'] = .42
        first.start_holidays()
        self.assertEqual(first.status()['vie']['stade'], 'enfant')
        self.assertEqual(first.status()['besoins']['jeu']['valeur'], .42)
        saved_needs = first.besoins.values()
        close_session(first)
        second = make_session(memoire=Memoire(root))
        self.addCleanup(close_session, second)
        connect_session(second, sim, wake=False, companion=False)
        self.assertTrue(wait_until(lambda: second.status()['vie'] is not None, 5))
        self.assertEqual(second.status()['vie']['stade'], 'enfant')
        self.assertEqual(second.status()['besoins']['jeu']['valeur'], .42)
        self.assertEqual(second.besoins.values(), saved_needs)
        self.assertTrue(second.status()['vie']['vacances'])
