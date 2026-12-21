"""Test helpers shared by several test files (first written for test_life_session)."""
import datetime
from pathlib import Path
import tempfile
import time
from types import SimpleNamespace
from cozmonaute import life
from cozmonaute.memory import Memoire, iso
from cozmonaute.robot import RobotSession
from support.robot import FakeRobot, place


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
