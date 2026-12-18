"""Helpers to run Cozmonaute's RobotSession against a simulated robot in tests.

    with simulated_robot('127.0.0.2') as sim, connected_session(sim) as session:
        session.command('drive', {'left': 40, 'right': 40})
        sim.wait_for(lambda s: s.world.robot.x > 20)

Each simulator needs its own loopback address (127.0.0.2, 127.0.0.3, ...): PyCozmo
always connects to port 5551. ``loopback_available()`` tells whether UDP sockets can
be bound there at all (sandboxes may forbid it), for tests to skip cleanly.
"""
import contextlib
import itertools
import socket
import threading
import time

from .simulator import SimulatedCozmo
from .transport import ROBOT_PORT

_next_host = itertools.cycle(range(2, 255))
_host_lock = threading.Lock()


def loopback_available(host='127.0.0.1'):
    """(True, None) if a UDP socket can be bound and reached on ``host``, else (False, reason)."""
    sock = other = None
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.bind((host, 0))
        other = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        other.settimeout(1.0)
        other.sendto(b'ping', sock.getsockname())
        sock.settimeout(1.0)
        data, _ = sock.recvfrom(16)
        return (data == b'ping', None if data == b'ping' else 'datagram altered')
    except OSError as exc:
        return False, '{}: {}'.format(type(exc).__name__, exc)
    finally:
        for s in (sock, other):
            if s is not None:
                s.close()


def free_loopback_host(first=None):
    """A loopback address (127.0.0.x) whose port 5551 is free, trying from ``first`` on."""
    with _host_lock:
        for _ in range(250):
            n = next(_next_host) if first is None else first
            first = None
            if n > 254:
                continue
            host = '127.0.0.{}'.format(n)
            probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            try:
                probe.bind((host, ROBOT_PORT))
            except OSError:
                continue
            finally:
                probe.close()
            return host
    raise OSError('no free loopback address for the simulator')


def start_simulator(host=None, attempts=20, **options):
    """A started SimulatedCozmo on ``host``, or on the first free 127.0.0.x (another process may take an
    address between the probe and the bind: the next one is tried)."""
    if host is not None:
        return SimulatedCozmo(host, **options).start()
    for attempt in range(attempts):
        sim = SimulatedCozmo(free_loopback_host(), **options)
        try:
            return sim.start()
        except OSError:
            sim._thread = None
            if attempt == attempts - 1:
                raise


@contextlib.contextmanager
def simulated_robot(host=None, **options):
    """A started SimulatedCozmo on ``host`` (a free 127.0.0.x by default), stopped on exit."""
    sim = start_simulator(host, **options)
    try:
        yield sim
    finally:
        sim.stop()


def make_session(**options):
    """A RobotSession that keeps nothing on disk (memory in RAM, no carried charger file)."""
    from ..robot import RobotSession
    return RobotSession(**options)


def connect_session(session, sim, timeout=15.0, wake=True, companion=True):
    """Connect ``session`` to ``sim`` and wait for phase 'connected' and a first telemetry.

    ``wake=False`` skips the wake animation that RobotSession plays at connection
    (the lifecycle goes straight to 'awake'). Automatic companionship stays wanted;
    ``companion=False`` explicitly opts a technical fixture out of automatic companionship.
    Raises AssertionError with the session's error on failure.
    """
    if not companion:
        session.companion_wanted = False
    if not wake:
        _skip_wake(session)
    session.connect(sim.host)
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        # Under the session lock: the connection sets the phase and starts the wake in one locked block.
        with session.lock:
            phase, error, telemetry = session.phase, session.error, session.state_at is not None
        if phase == 'connected' and telemetry:
            return session
        if phase == 'error':
            raise AssertionError('connection failed: {}'.format(error))
        time.sleep(0.02)
    raise AssertionError('not connected after {:.0f} s (phase {}, error {})'.format(
        timeout, session.phase, session.error))


def _skip_wake(session):
    original = session._start_lifecycle

    def start_lifecycle(kind, client, disconnect_after=False):
        if kind == 'wake':
            with session.lock:
                session.lifecycle = 'awake'
            return None
        return original(kind, client, disconnect_after)

    session._start_lifecycle = start_lifecycle


def wait_until(predicate, timeout=5.0, interval=0.02):
    """Poll ``predicate()`` until it is true; returns its last value."""
    deadline = time.monotonic() + timeout
    while True:
        value = predicate()
        if value or time.monotonic() >= deadline:
            return value
        time.sleep(interval)


@contextlib.contextmanager
def connected_session(sim, timeout=15.0, wake=False, companion=True, **options):
    """A RobotSession connected to ``sim``; closed (and disconnected) on exit."""
    session = make_session(**options)
    try:
        connect_session(session, sim, timeout=timeout, wake=wake, companion=companion)
        yield session
    finally:
        close_session(session)


def close_session(session):
    """Disconnect at once (no falling-asleep animation) and close the session."""
    try:
        session._disconnect_now()
    finally:
        session.close()


class _InjectedVision:
    """Stands in for FaceVision when a test injects detections (no camera analysis)."""

    def __init__(self):
        self.closed = threading.Event()
        self.registry = _EmptyRegistry()

    def submit(self, image, captured_at=None):
        pass


class _EmptyRegistry:
    def clear(self):
        pass


def inject_faces(session, faces, width=320, height=240, identity=None, names=None, motion=0.0, at=None):
    """Deliver a face detection to ``session`` as its face vision would.

    ``faces``: list of (x, y, w, h) boxes in a ``width`` × ``height`` image. Faces
    are not rendered by the simulator; this calls the session's detection callback
    directly, installing a stand-in vision when face detection is off.
    """
    with session.lock:
        if session.vision is None:
            session.vision = _InjectedVision()
    session._on_detection([tuple(face) for face in faces], width, height,
                          time.monotonic() if at is None else at, identity=identity, motion=motion, names=names)
