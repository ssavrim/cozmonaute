"""Life wiring against a fake robot, plus a real protocol reconnection when UDP is available."""
from pathlib import Path
import tempfile
import time
import unittest

from cozmonaute import life
from cozmonaute.memory import Memoire, iso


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
