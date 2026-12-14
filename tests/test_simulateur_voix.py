"""Voice packets and editor movements over the real simulated wire protocol."""
import time
import unittest
from unittest.mock import patch

from cozmonaute.simulateur import (close_session, connect_session, free_loopback_host,
    loopback_available, make_session, start_simulator, wait_until)


def setUpModule():
    available, reason = loopback_available()
    if not available:
        raise unittest.SkipTest('UDP sur la boucle locale indisponible ici ({}).'.format(reason))
    try:
        free_loopback_host()
    except OSError as exc:
        raise unittest.SkipTest(str(exc))


class SimulatorVoiceTests(unittest.TestCase):
    def prepare(self):
        sim = start_simulator(markers=False)
        self.addCleanup(sim.stop)
        session = make_session()
        self.addCleanup(close_session, session)
        connect_session(session, sim, wake=False, companion=False)
        return sim, session

    def test_reaction_vocalization_reaches_speaker_and_stop_clears_it(self):
        sim, session = self.prepare()
        with session.lock:
            session.brain.start(time.monotonic())
            session.day_phase = None
            generation = session.brain_generation
        self.assertTrue(session._try_play_companion_clip('rea:joie', None, generation,
                                                         session.client, False, 'fun', still=True))
        self.assertTrue(sim.wait_for(lambda s: any(c.name == 'OutputAudio' for c in s.commands()), timeout=5))
        stop_at = time.monotonic()
        session.command('stop', {})
        self.assertTrue(session.motion.stop_latched)
        self.assertIsNone(session._voice_pending)
        audio_queue = session.client.anim_controller.queue
        with audio_queue.lock:
            self.assertFalse(audio_queue.audio_queue)
        # EndAnimation marks reception of Stop, after any packets in flight.
        ended = sim.wait_for_command('EndAnimation', since=stop_at)
        self.assertIsNotNone(ended)
        self.assertFalse(sim.wait_for(lambda s: s.commands('OutputAudio', since=ended.at), timeout=.5))
        with audio_queue.lock:
            self.assertFalse(audio_queue.audio_queue)

    def test_creation_uses_interface_gate_and_sends_audio_and_head_packets(self):
        sim, session = self.prepare()
        document = {'version': 2, 'kind': 'animation', 'name': 'sim_voix', 'duration_ms': 1000,
                    'tracks': {'head': [{'at_ms': 0, 'deg': 10}, {'at_ms': 800, 'deg': 20}],
                               'sound': [{'at_ms': 0, 'voice': {'emotion': 'curiosite'}}]}}
        with patch.object(session.motion, 'play_clip', wraps=session.motion.play_clip) as gate:
            session.command('creation_play', {'document': document})
        self.assertEqual(gate.call_args.args[0], 'interface')
        self.assertTrue(sim.wait_for(lambda s: any(c.name == 'AnimHead' for c in s.commands()), timeout=5))
        self.assertTrue(sim.wait_for(lambda s: any(c.name == 'OutputAudio' for c in s.commands()), timeout=5))
        session.command('stop', {})
        self.assertTrue(session.motion.stop_latched)
