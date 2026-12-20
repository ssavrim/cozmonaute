"""Life scenarios over a real PyCozmo link to a simulated robot.

The memory wall clock advances without accelerating UDP transport. Needs ticks
explicitly accept monotonic time; only these ticks advance for the few minutes
of activity in the first scenario.
"""
import datetime
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

from pycozmo import protocol_encoder as pe

from cozmonaute import life
from cozmonaute.memory import Memoire, iso
from cozmonaute.simulator import (close_session, connect_session, inject_faces,
                                   loopback_available, make_session, start_simulator, wait_until)
from cozmonaute.simulator.simulator import SimulatedCozmo


class CommandLogTests(unittest.TestCase):
    def test_animation_audio_and_face_packets_have_timestamps_and_compact_fields(self):
        """Le journal conserve aussi le flux, sans recopier ses gros tableaux."""
        sim = SimulatedCozmo(realtime=False, markers=False, log_size=4)
        packets = [pe.OutputAudio(samples=[0] * 744), pe.OutputSilence(),
                   pe.DisplayImage(image=[0] * 512), pe.AnimHead(duration_ms=100, angle_deg=15)]
        before = time.monotonic()
        for packet in packets:
            sim.advance(.25)
            sim._on_packet(packet)
        after = time.monotonic()
        commands = sim.commands(since=before)
        self.assertEqual([c.name for c in commands], [type(p).__name__ for p in packets])
        for command, expected in zip(commands, [.25, .5, .75, 1.0]):
            self.assertAlmostEqual(command.sim_time, expected)
        self.assertEqual([c.at for c in commands], sorted(c.at for c in commands))
        for command in commands:
            self.assertTrue(before <= command.at <= after)
            self.assertEqual(sim.counts[command.name], 1)
            self.assertEqual(sim.commands(command.name), [command])
        self.assertEqual(commands[0].fields['samples'], '<744 bytes>')
        self.assertEqual(commands[2].fields['image'], '<512 bytes>')
        self.assertEqual(commands[3].fields['angle_deg'], 15)
        sim._on_packet(pe.OutputSilence())
        self.assertEqual(len(sim.commands()), 4)
        self.assertFalse(sim.commands('OutputAudio'))
        self.assertEqual(sim.counts['OutputAudio'], 1)
        self.assertEqual(sim.counts['OutputSilence'], 2)


class LifeScenarios(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        available, reason = loopback_available()
        if not available:
            raise unittest.SkipTest('UDP sur la boucle locale indisponible : ' + str(reason))

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name) / 'memoire'
        self.wall = datetime.datetime(2026, 11, 20, 12).astimezone().timestamp()
        self.sim = start_simulator(markers=False, cubes=(), serial=0x51C0DE42)
        self.addCleanup(self.sim.stop)

    def memory(self):
        return Memoire(self.root, clock=lambda: self.wall)

    def seed_birth(self):
        # The other scenarios start with an established, previously met companion.
        memory = self.memory()
        memory.open(self.sim.serial)
        try:
            memory.set_life(naissance_a=iso(self.wall - life.DAY), stade='bebe')
            memory.add_milestone('naissance', 'Premier éveil')
            memory.add_milestone('premier_visage', 'Premier visage')
        finally:
            memory.close()

    def connect(self, wake=False, require_life=True):
        session = make_session(memoire=self.memory())
        self.addCleanup(close_session, session)
        lifecycle = session._start_lifecycle
        connect_session(session, self.sim, wake=wake, companion=wake)
        # The helper skips only this connection's wake, not a subsequent birth.
        session._start_lifecycle = lifecycle
        self.assertTrue(wait_until(lambda: not session.memory_opening and
                                   (not require_life or session.status()['vie'] is not None), 8))
        return session

    def companion(self, session):
        # Install the simulator's detection source before enabling the companion.
        inject_faces(session, [])
        session.command('companion', {'enabled': True})
        self.assertTrue(wait_until(lambda: session.brain.enabled, 3))

    def needs(self, session):
        return {name: session.status()['besoins'][name]['valeur']
                for name in ('repos', 'jeu', 'entretien')}

    def refresh(self, session):
        session._life_tick(force=True)

    def test_first_connection_birth_and_minutes_of_activity(self):
        """The actual birth plays once, then age and needs evolve."""
        session = self.connect(require_life=False)
        self.assertTrue(session.newborn)
        self.assertIsNone((session.memoire.life() or {}).get('naissance_a'))
        self.companion(session)
        self.assertTrue(wait_until(lambda: not session.newborn and session.lifecycle == 'awake', 30),
                        session.status()['events'])
        self.assertTrue(wait_until(lambda: session.status()['vie'] is not None, 8))
        self.refresh(session)
        self.assertEqual(session.status()['vie']['stade'], 'bebe')
        self.assertTrue(session.memoire.flush())
        self.assertEqual(len(session.memoire.events(kind='naissance')), 1)
        for name in ('StartAnimation', 'OutputAudio', 'DisplayImage', 'AnimHead'):
            self.assertTrue(self.sim.wait_for_command(name, timeout=5), name)

        self.sim.place_robot(-100, 0, 0)
        self.assertTrue(wait_until(lambda: not session.status()['telemetry']['status'] & 0x1000, 3))
        initial = self.needs(session)
        tick = time.monotonic()
        for minute in range(1, 4):
            started = time.monotonic()
            session.command('drive', {'left': 10, 'right': 10})
            self.assertIsNotNone(self.sim.wait_for_command('DriveWheels', since=started, timeout=3))
            self.wall += 60
            with session.lock:
                session._needs_tick(tick + minute * 60)
            session.command('stop', {})
            self.assertTrue(session.motion.stop_latched)
            session.command('resume', {})
            self.assertFalse(session.motion.stop_latched)
        self.refresh(session)
        self.assertEqual(session.status()['vie']['stade'], 'bebe')
        self.assertAlmostEqual(session.status()['vie']['age_s'], 180, delta=1)
        for name, value in self.needs(session).items():
            self.assertTrue(0 < value < initial[name], (name, initial, self.needs(session)))

    def test_evening_is_quieter_then_night_stays_calm_on_charger(self):
        """Evening reduces energy; at night on the charger he stays calm and awake."""
        self.seed_birth()
        session = self.connect()
        with session.lock:
            daytime_energy = session.day_phase.energy_factor
        self.wall = datetime.datetime(2026, 11, 20, 21).astimezone().timestamp()
        self.refresh(session)
        self.assertEqual(session.status()['vie']['phase'], 'soiree')
        with session.lock:
            evening_energy = session.day_phase.energy_factor
            evening_sleepy = session.day_phase.sleepy
        self.assertLess(evening_energy, daytime_energy)
        self.assertTrue(evening_sleepy)

        self.wall += 2 * 3600
        self.refresh(session)
        with session.lock:
            self.assertTrue(session.day_phase.quiet_reactions)
        self.sim.set_charge_duration(0)
        self.assertTrue(wait_until(lambda: not session.status()['telemetry']['charging'], 3))
        self.companion(session)
        started = time.monotonic()
        # Single engine: no autonomous night sleep or charger exit.
        self.assertTrue(wait_until(lambda: session.brain.enabled, 3))
        time.sleep(2)
        self.assertEqual(session.lifecycle, 'awake')
        self.assertEqual(session.status()['vie']['phase'], 'nuit')
        self.assertTrue(self.sim.world.on_charger())
        self.assertFalse(self.sim.commands('DriveWheels', since=started))
        self.assertTrue(session._rest_sleep_held())

    def test_reconnect_after_three_days_is_a_joyful_reunion_without_penalty(self):
        """Three days restore neutral needs and a joyful reaction."""
        self.seed_birth()
        first = self.connect()
        with first.lock:
            first.besoins.needs.update(repos=.1, jeu=.2, entretien=.3)
        close_session(first)
        self.wall += 3 * life.DAY
        session = self.connect(wake=True)
        self.assertTrue(wait_until(lambda: session.lifecycle == 'awake', 15))
        self.assertEqual(session.lifecycle_variant, 'reunion')
        self.assertAlmostEqual(session.reunion['days'], 3)
        for value in self.needs(session).values():
            self.assertAlmostEqual(value, .7, delta=.01)
        started = time.monotonic()
        situations = []
        admitted = []
        orig_journal = session.moteur.journal
        def journal(event, state, reason=None):
            if state in ('pending', 'admitted'):
                situations.append(event.situation)
            if state == 'admitted':
                admitted.append(event.situation)
            return orig_journal(event, state, reason)
        session.moteur.journal = journal
        try:
            self.companion(session)

            def reunited():
                inject_faces(session, [(120, 60, 60, 60)])
                return any(name.startswith('reunion') for name in situations)

            self.assertTrue(wait_until(reunited, 8), session.status()['events'])
            # The reunion is remembered when the engine admits it, a moment after it is pending.
            self.assertTrue(wait_until(lambda: any(name.startswith('reunion') for name in admitted), 5),
                            session.status()['events'])
            self.assertFalse(any('sad' in name or 'frustrat' in name for name in situations), situations)
            self.assertTrue(wait_until(lambda: self.sim.commands('DisplayImage', since=started), 5))
        finally:
            session.moteur.journal = orig_journal
        self.assertTrue(session.memoire.flush())
        self.assertEqual(session.memoire.events(kind='retrouvailles')[0]['donnees']['jours'], 3)

    def test_ten_days_of_holidays_freeze_age_and_do_not_count_as_absence(self):
        """Holiday mode survives a restart and its end creates no debt."""
        self.seed_birth()
        first = self.connect()
        with first.lock:
            first.besoins.needs.update(repos=.83, jeu=.42, entretien=.91)
        first.start_holidays()
        age, needs = first.status()['vie']['age_s'], self.needs(first)
        close_session(first)
        self.wall += 10 * life.DAY
        second = self.connect()
        self.assertTrue(second.status()['vie']['vacances'])
        self.assertAlmostEqual(second.status()['vie']['age_s'], age)
        self.assertEqual(self.needs(second), needs)
        self.assertIsNone(second.reunion)
        second.stop_holidays()
        self.assertFalse(second.status()['vie']['vacances'])
        self.assertEqual(second.status()['vie']['vacances_cumul_s'], 10 * life.DAY)
        self.assertAlmostEqual(second.status()['vie']['age_s'], age)
        close_session(second)
        self.wall += 60
        third = self.connect()
        self.assertIsNone(third.reunion)
        self.assertAlmostEqual(third.status()['vie']['age_s'], age + 60)
        self.assertEqual(third.status()['vie']['vacances_cumul_s'], 10 * life.DAY)
        for value in self.needs(third).values():
            self.assertGreater(value, .4)

    def test_whims_never_block_stop(self):
        """An active refusal to play lets Stop reach the robot immediately."""
        self.seed_birth()
        session = self.connect()
        self.sim.place_robot(-100, 0, 0)
        self.assertTrue(wait_until(lambda: not session.status()['telemetry']['status'] & 0x1000, 3))
        self.companion(session)
        with session.lock:
            session.besoins.needs['repos'] = .1
            whim = session.besoins.whim('play_cube', now=time.monotonic(), person_present=True)
            self.assertTrue(whim and whim.refused)
            self.assertTrue(session.besoins.whim_history)
            # Keep an SDK motor command in flight while the companion has a refusal.
            session.companion_busy_until = time.monotonic() + 5
            session.client.drive_wheels(10, 10)
        self.assertTrue(self.sim.wait_for(lambda s: s.world.wheels_moving(), timeout=3))
        started = time.monotonic()
        session.command('stop', {})
        self.assertIsNotNone(self.sim.wait_for_command('StopAllMotors', since=started, timeout=3))
        self.assertTrue(self.sim.wait_for(lambda s: not s.world.wheels_moving(), timeout=3))
        self.assertTrue(wait_until(lambda: not session.brain.enabled and not session.companion_wanted, 3))
        self.assertTrue(wait_until(lambda: session.status()['telemetry']['left_mmps'] == 0
                                   and session.status()['telemetry']['right_mmps'] == 0, 3))
        self.assertFalse(session.autonomy)


if __name__ == '__main__':
    unittest.main()
