"""Robot session and command boundary, independent of the web transport."""
import math
import os
import secrets
import random
import threading
import time
from collections import deque
from .brain import CompanionBrain
from .curiosity import CubeCuriosity
from .goal_bandit import GoalBandit
from .protection import (Motion, MotionGate, Refusal, PROVISIONAL_FLOOR_STEP_MM, PROVISIONAL_FLOOR_STEP_DEG,
                         PROVISIONAL_TRACK_WIDTH_MM, BODY_PACKETS, WHEEL_PACKETS)
from .cube_game import CubeReactionGame
from .cube_slots import SlotAllocator
from .games import CacheCacheGame, SuiteCouleursGame
from .programs import compile_program
from .moods import Humeurs
from .needs import Besoins
from . import expression, speech_development, vocalizations
from .memory import Memoire
from .progress import LocalProgress
from .event_journal import EventJournal, Level
from .goal_reasons import GoalJournal
from . import colors
from .i18n import _
from .navigation import angle

# Session domains, one mixin each (docs/plans/robot-split.md). Moved module-level names are
# re-exported here: `from cozmonaute.robot import X` keeps working.
from .session.common import RobotError
from .session.limits import (PROVISIONAL_HAND_FPS, PROVISIONAL_HAND_ENROLL_FPS, PROVISIONAL_HAND_FRESH_S,
                             PROVISIONAL_HAND_ACTIVITY_S, PROVISIONAL_HAND_CAMERA_SETTLE_S,
                             PROVISIONAL_SIGN_HEAD_NUDGE_DEG, PROVISIONAL_SIGN_PAUSE_S, PROVISIONAL_HAND_MOVE_MMPS,
                             PROVISIONAL_HAND_MOVE_S, PROVISIONAL_HAND_TURN_S, PROVISIONAL_HAND_LIFT_MM,
                             PROVISIONAL_HAND_REST_MM, PROVISIONAL_HAND_LIFT_SPEED, PROVISIONAL_HAND_LIFT_LEASE_S,
                             PROVISIONAL_COLOUR_CAMERA_SETTLE_S, PROVISIONAL_HAND_CONFIDENCE,
                             PROVISIONAL_HAND_CURIOSITY, PROVISIONAL_HAND_ABORT_SPEED, PROVISIONAL_HAND_SHAKE_GYRO,
                             PROVISIONAL_HAND_SHAKE_ACCEL, PROVISIONAL_HAND_COOLDOWN_S, PROVISIONAL_HAND_HABITUATION,
                             PROVISIONAL_HAND_SHAKEN_S, PROVISIONAL_HIGH_FIVE_TIMEOUT_S, PROVISIONAL_HIGH_FIVE_SETTLE_S,
                             PROVISIONAL_HIGH_FIVE_ACCEL, PROVISIONAL_HIGH_FIVE_GYRO, PROVISIONAL_COLOUR_COOLDOWN_S,
                             PROVISIONAL_COLOUR_SCAN_S, PROVISIONAL_COLOUR_MIN_CAMERA_FPS,
                             PROVISIONAL_COLOUR_CAMERA_WINDOW_S, PROVISIONAL_COLOUR_RATE_MIN_SPAN_S,
                             PROVISIONAL_CAMERA_GAP_S, PROVISIONAL_COLOUR_HAND_REGION, PROVISIONAL_HAND_FRAME_WAIT_S,
                             PROVISIONAL_ENROLL_TIMEOUT_S, PROVISIONAL_ENROLL_MAX_FRAMES, PROVISIONAL_SIGN_CONFIRM_S,
                             PROVISIONAL_CREATION_HEAD_TOLERANCE_DEG, PROVISIONAL_CREATION_LIFT_TOLERANCE_MM)
from .session.body_learning import BodyLearningMixin
from .session.life import LifeMixin
from .session.lifecycle import LifecycleMixin
from .session.mood import MoodMixin
from .session.speaking import SpeakingMixin
from .session.meeting import MeetingMixin
from .session.memory_views import MemoryViewsMixin
from .session.world import WorldMixin
from .session.navigating import NavigationMixin
from .session.charger import ChargerMixin, volts, duration
from .session.righting import RightingMixin
from .session.docking import DockingMixin
from .session.cubes import CubesMixin
from .session.games import GamesMixin
from .session.program_runs import ProgramRunsMixin
from .session.gaze import GazeMixin
from .session.hands import HandsMixin
from .session.hand_actions import HandActionsMixin
from .session.faces import FacesMixin
from .session.status import StatusMixin
from .session.edge_safety import EdgeSafetyMixin
from .session.cube_activities import CubeActivitiesMixin
from .session.fw_dock import FirmwareDockMixin
from .session.companion import CompanionMixin
from .session.brain_loop import BrainLoopMixin
from .session.engine import MoteurMixin
from .session.clips import ClipsMixin, SITUATION_LABELS
from .session.commands import CommandsMixin, CommandContext


class SessionMotionGate(MotionGate):
    """Observe accepted commands at the common gate, without using wheel telemetry."""

    SETTLE_S_PROVISIONAL = .25
    POSITION_COMMAND_S_PROVISIONAL = 1.5
    POSITION_FLAG_DELAY_S_PROVISIONAL = .03
    POSITION_FLAGS = {'head': 0x200, 'lift': 0x100, 'lift_speed': 0x100}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.body_client = None
        self.body_until = -math.inf
        self.position_moves = {}

    @staticmethod
    def _moves_body(move):
        if move.kind == 'wheels':
            return bool(move.left or move.right)
        if move.kind == 'animation':
            return any(type(p).__name__ in BODY_PACKETS | WHEEL_PACKETS
                       for ps in move.value.keyframes.values() for p in ps)
        if move.kind == 'packet':
            return type(move.value).__name__ in BODY_PACKETS | WHEEL_PACKETS
        return move.kind in ('head', 'lift', 'lift_speed')

    def _note_body(self, client, seconds):
        until = self.clock() + seconds + self.SETTLE_S_PROVISIONAL
        self.body_until = max(self.body_until, until) if self.body_client is client else until
        self.body_client = client

    def _dispatch(self, lease):
        super()._dispatch(lease)
        if lease.motion.kind in self.POSITION_FLAGS:
            now = self.clock()
            self.position_moves[self.POSITION_FLAGS[lease.motion.kind]] = (
                lease.client, now, now + self.POSITION_COMMAND_S_PROVISIONAL + self.SETTLE_S_PROVISIONAL)
        elif self._moves_body(lease.motion):
            duration = (max(lease.motion.value.keyframes, default=0) / 1000
                        if lease.motion.kind == 'animation' else
                        self.POSITION_COMMAND_S_PROVISIONAL
                        if lease.motion.kind in ('head', 'lift', 'lift_speed', 'packet') else 0)
            self._note_body(lease.client, duration)

    def _finish(self, lease, reason, **kwargs):
        if self._moves_body(lease.motion) and lease.motion.kind not in self.POSITION_FLAGS:
            self._note_body(lease.client, 0)
        return super()._finish(lease, reason, **kwargs)

    def play_clip(self, origin, client, clip, *, lifecycle=False):
        result = super().play_clip(origin, client, clip, lifecycle=lifecycle)
        # Lifecycle clips without wheels bypass _dispatch in the common gate.
        if lifecycle and not self.has_wheels(clip) and self._moves_body(Motion('animation', value=clip)):
            self._note_body(client, max(clip.keyframes, default=0) / 1000)
        return result

    def own_body_motion(self, client, now):
        self.tick()
        flags = client.robot_status if type(client.robot_status) is int else 0
        for flag, (owner, started, until) in list(self.position_moves.items()):
            if (owner is not client or now >= until
                    or now - started >= self.POSITION_FLAG_DELAY_S_PROVISIONAL and flags & flag):
                self.position_moves.pop(flag, None)
        lease = self.active
        if (lease and lease.client is client and lease.active and self._moves_body(lease.motion)
                and lease.motion.kind not in self.POSITION_FLAGS):
            self._note_body(client, 0)
            return True
        return bool(self.position_moves) or self.body_client is client and now < self.body_until


class RobotSession(BodyLearningMixin, LifeMixin, LifecycleMixin, MoodMixin, SpeakingMixin, MeetingMixin,
                   MemoryViewsMixin, WorldMixin, NavigationMixin, ChargerMixin, RightingMixin, DockingMixin, CubesMixin,
                   GamesMixin, ProgramRunsMixin, GazeMixin, HandsMixin, HandActionsMixin, FacesMixin, StatusMixin,
                   EdgeSafetyMixin, CubeActivitiesMixin, FirmwareDockMixin, CompanionMixin, BrainLoopMixin, MoteurMixin, ClipsMixin,
                   CommandsMixin):
    TELEMETRY_TIMEOUT = 3.0
    # Speaker volume sent at every connection: low by default (user request
    # 2026-11-12); the robot's own volume cannot be read back.
    DEFAULT_VOLUME_PERCENT = 25
    # Picked up, falling, on charger, charging, cliff detected.
    SEARCH_UNSAFE_FLAGS = 0x8 | 0x20 | 0x1000 | 0x2000 | 0x4000
    # Wi-Fi gaps of up to a second happen; the wheel commands' own 0.6 s lease still bounds motion.
    MOTION_TELEMETRY_MAX_AGE = 1.5

    def __init__(self, client_factory=None, progress=None, memoire=None, *, companion_wheels=True):
        self.lock = threading.RLock()
        self.connection_lock = threading.RLock()
        # Inert state first: one _init_*_state() per domain (docs/plans/robot-split.md). Then every
        # statement with an effect (disk, environment, randomness, helpers, threads), in its original order.
        self._init_core_state()
        self._init_speaking_state()
        self._init_lifecycle_state()
        self._init_charger_state()
        self._init_faces_state()
        self._init_gaze_state()
        self._init_brain_loop_state()
        self._init_moteur_state()
        self._init_companion_state()
        self._init_edge_safety_state()
        self._init_docking_state()
        self._init_status_state()
        self._init_cubes_state()
        self._init_games_state()
        self._init_world_state()
        self._init_memory_views_state()
        self._init_life_state()
        self._init_mood_state()
        self._init_program_runs_state()
        self._init_navigation_state()
        self._init_cube_activities_state()
        self._init_fw_dock_state()
        self._init_righting_state()
        self._init_clips_state()
        self.client_factory = client_factory
        self.companion_wheels = companion_wheels
        self.companion_explore = companion_wheels  # wander when nothing else happens (needs wheels)
        from .media import MediaLibrary
        self.media = MediaLibrary()
        from .voice import load_choice
        # The saved file is left untouched: without the optional Piper module the voice falls back to
        # eSpeak NG for this run only, so reinstalling the extra restores the saved choice.
        self.voice_variant = self.media.voice_effective(load_choice())
        self.speech_stage = speech_development.SPEECH_BABILLAGE
        self.speech_rng = random.Random()
        self.carried_home = self._load_carried_home()   # charger relative to the robot when the link dropped
        # The robot's own memory (docs/specs/memory.md): RAM only unless the app gives a folder.
        self.memoire = memoire if memoire is not None else Memoire()
        bandit = None
        if os.getenv('COZMONAUTE_GOAL_BANDIT') == '1':
            curiosity = None
            if os.getenv('COZMONAUTE_CURIOSITY') == '1':
                self.memoire.curiosity_limit = CubeCuriosity.DAY_BUDGET
                curiosity = CubeCuriosity(source=self.memoire.curiosity_history)
            bandit = GoalBandit(curiosity=curiosity)
        self.brain = CompanionBrain(bandit=bandit, alive=os.getenv('COZMONAUTE_ALIVE_FREEPLAY') == '1')
        self.event_journal = EventJournal(events=self.events)
        self.game = CubeReactionGame()
        self.gesture_thresholds = os.environ.get('COZMONAUTE_CUBE_THRESHOLDS') or None
        self.cube_gestures = self._make_cube_gestures()
        self.progress = progress if progress is not None else LocalProgress()
        self._rich_memory_snapshot = {**self.memoire.snapshot(), 'episodes': [], 'reflections': []}
        self._rich_memory_token = self._memory_view_token()
        self._init_meeting()
        self._init_hands()
        # Character moods (docs/specs/character-states.md), saved in the memory.
        self.humeurs = Humeurs(clock=lambda: (self.mood_holiday_started if self.mood_holiday_started is not None
                                              else time.monotonic()) - self.mood_holiday_offset,
                              wall=self.memoire.clock)
        self.besoins = Besoins(clock=time.monotonic)
        self.variant_chooser = expression.VariantChooser()
        self.pose_reference = secrets.token_hex(16)
        self._reset_world()
        from .edge_sensor import ChargerEdgeSensor
        from .self_righting import SelfRighting
        self.charger_edge = ChargerEdgeSensor()
        self.self_righting = SelfRighting()
        from .reactions import CaressPraise, TapDetector
        self.tap_detector = TapDetector()
        self.caress_praise = CaressPraise()
        from .shake_detector import ShakeDetector
        from .sequences import shake_reaction
        self.shake_detector = ShakeDetector()
        self._fast_reaction_silent = {kind: shake_reaction(kind) for kind in ('startle', 'dizzy', 'annoyed', 'recovery', 'stunned', 'groggy', 'groggy_strong')}
        self._fast_reaction_still_silent = {kind: shake_reaction(kind, motors=False)
                                            for kind in ('startle', 'dizzy', 'annoyed', 'recovery', 'stunned', 'groggy', 'groggy_strong')}
        self._fast_reaction_fallback = self._fast_reaction_silent['startle']
        self._init_motor_learning()
        self.motion = SessionMotionGate(lambda: self.client, state=self._motion_state,
                                 journal=self._motion_event, migration=True,
                                 migration_state=self._migration_motion_state)
        self.goal_journal = GoalJournal(self.event_journal)
        self.motion.start_monitor(stop_event=self.closed)
        self.watchdog = threading.Thread(target=self._watchdog, daemon=True)
        self.watchdog.start()
        self.memory_worker = threading.Thread(target=self._memory_refresh_loop, daemon=True, name='memory-views')
        self.memory_worker.start()

    def _init_core_state(self):
        self.connection_generation = 0
        self.connection_ip = None
        self.client = None
        self.phase = 'disconnected'
        self.error = None
        self.image = None
        self.camera_enabled = False
        self.state_at = None
        self.drive_deadline = 0.0
        self.volume_percent = None
        self.loss_handled = False
        self.link_gaps = []                # (time, seconds) of telemetry gaps over 1 s
        self.events = deque(maxlen=40)
        self._last_pose_origin = None
        self._pose_was_unsafe = False
        self.manual_edge = False
        self.closed = threading.Event()

    def _motion_event(self, entry):
        self._goal_motion_event(entry)
        if (entry['stopped_by'] == 'stop_not_confirmed'
                or entry.get('revoked') and entry['stopped_by'] not in
                ('finished', 'lease_expired', 'stop_latched', 'preempted')):
            self._event(entry['reason'], category='motion')

    @staticmethod
    def _require_motion(result):
        if isinstance(result, Refusal):
            raise RobotError(result.reason)
        return result

    def _migration_motion_state(self):
        c = self.client
        flags = getattr(c, 'robot_status', 0)
        flags = flags if type(flags) is int else 0
        from .reactions import orientation
        head = getattr(getattr(c, 'head_angle', None), 'radians', 0.0)
        body_orientation = orientation(self._accel(c), math.degrees(head),
            getattr(getattr(c, 'pose_pitch', None), 'radians', None), self.companion_orientation)
        return {'cliff_protection_confirmed': self.cliff_guard_requested_at is None or self._cliff_protection_ready(),
                'charger_motion': any(run is not None for run in (self.charger_exit, self.docking, self.charger_search)),
                'companion_wheels': self.companion_wheels,
                'connected': bool(c and self.phase == 'connected' and c.conn.state == c.conn.CONNECTED),
                'state_at': self.state_at, 'telemetry_timeout': self.TELEMETRY_TIMEOUT,
                'picked_up': bool(flags & 0x8), 'falling': bool(flags & 0x20),
                'upside_down': body_orientation != 'upright',
                'charger_void': self._near_charger(time.monotonic()) and self.charger_edge.void,
                'cliff': bool(self._edge_flags(c) & 0x4000) or self.manual_edge}

    def _motion_state(self):
        # Read without the session lock: Stop and lease expiry must stay independent.
        c = self.client
        flags = getattr(c, 'robot_status', 0)
        flags = flags if type(flags) is int else 0
        pose = self._navigation_pose() if c else None
        now = time.monotonic()
        from .reactions import orientation
        head = getattr(getattr(c, 'head_angle', None), 'radians', 0.0)
        body_orientation = orientation(self._accel(c), math.degrees(head),
            getattr(getattr(c, 'pose_pitch', None), 'radians', None), self.companion_orientation)

        def edges_safe(move):
            if not (move.left or move.right):
                return True
            if pose is None:
                return False
            if move.left != move.right and not self.table.can_turn(pose.x_mm, pose.y_mm, pose.origin_id, now):
                return False
            distance = max(abs(move.distance_mm), abs((move.left + move.right) / 2) * .6)
            if move.left + move.right < 0:
                return self.table.backup_room(pose.x_mm, pose.y_mm, pose.heading_rad, pose.origin_id,
                                              limit_mm=distance) + 5 >= distance
            return self.table.clear_ahead(pose.x_mm, pose.y_mm, pose.heading_rad, pose.origin_id,
                                          now, limit_mm=distance) >= distance

        def known_floor(move):
            if pose is None or self.table.origin != pose.origin_id:
                return False
            from .edges import FRONT_MM, REAR_MM, HALF_WIDTH_MM
            # Firmware steering and composite wheel clips do not expose a provable
            # footprint trajectory. Learning uses explicit wheel primitives instead.
            if move.kind == 'packet':
                return False
            if move.kind == 'animation' and self.motion.has_wheels(move.value):
                return False
            speed = (move.left + move.right) / 2
            omega = (move.right - move.left) / PROVISIONAL_TRACK_WIDTH_MM
            horizon = max(move.duration_s, .6)
            if speed:
                horizon = max(horizon, abs(move.distance_mm / speed))
            if omega:
                horizon = max(horizon, abs(math.radians(move.angle_deg) / omega))
            distance, turn = abs(speed) * horizon, omega * horizon
            steps = max(1, math.ceil(distance / PROVISIONAL_FLOOR_STEP_MM),
                        math.ceil(abs(turn) / math.radians(PROVISIONAL_FLOOR_STEP_DEG)))
            for index in range(steps + 1):
                elapsed = horizon * index / steps
                heading = pose.heading_rad + omega * elapsed
                if abs(omega) > 1e-9:
                    radius = speed / omega
                    x = pose.x_mm + radius * (math.sin(heading) - math.sin(pose.heading_rad))
                    y = pose.y_mm - radius * (math.cos(heading) - math.cos(pose.heading_rad))
                else:
                    x = pose.x_mm + speed * elapsed * math.cos(pose.heading_rad)
                    y = pose.y_mm + speed * elapsed * math.sin(pose.heading_rad)
                for along in (-REAR_MM, 0, FRONT_MM):
                    for across in (-HALF_WIDTH_MM, 0, HALF_WIDTH_MM):
                        px = x + along * math.cos(heading) - across * math.sin(heading)
                        py = y + along * math.sin(heading) + across * math.cos(heading)
                        if not self.table.on_floor(px, py):
                            return False
            return True

        return {'cliff_protection_confirmed': self.cliff_guard_requested_at is None or self._cliff_protection_ready(),
                'connected': bool(c and self.phase == 'connected' and c.conn.state == c.conn.CONNECTED),
                'state_at': self.state_at, 'picked_up': bool(flags & 0x8), 'falling': bool(flags & 0x20),
                'upside_down': body_orientation != 'upright', 'cliff': bool(self._edge_flags(c) & 0x4000),
                'self_right_permitted': self._self_right_permitted(now),
                'battery_critical': bool(c and 0 < c.battery_voltage < self.low_battery_voltage),
                'companion_wheels': self.companion_wheels, 'edges_safe': edges_safe,
                'learning_motion_allowed': lambda at: self.learning_mode is None or bool(self.learning_budget and
                    self.learning_budget.motion_allowed(at, stopped=self.motion.stop_latched)),
                'known_floor': known_floor, 'clearance_mm': (self.table.clear_ahead(
                    pose.x_mm, pose.y_mm, pose.heading_rad, pose.origin_id, now, limit_mm=150) if pose else 0)}

    def connect(self, ip='172.31.1.1'):
        import ipaddress
        ip = str(ipaddress.ip_address(ip))
        with self.connection_lock:
            self._request_connection(ip)

    def _request_connection(self, ip):
        with self.lock:
            c = self.client
            lost = self.phase == 'lost' or (self.phase == 'connected' and (
                not c or c.conn.state != c.conn.CONNECTED or
                self.state_at is not None and time.monotonic() - self.state_at > self.TELEMETRY_TIMEOUT))
            if self.phase in ('connected', 'connecting') and not lost:
                if self.connection_ip is not None and self.connection_ip != ip:
                    raise RobotError(_('Another address is already in use. Disconnect Cozmo before switching robots.'))
                return  # Repeated requests must not create a second client or fail a successful connection.
        if lost:
            # Close the obsolete transport before starting another one. Keep the
            # watchdog/stop lock free during the transport's shutdown.
            self._disconnect_now()
        with self.lock:
            if self.phase == 'error':
                if self.client is not None:
                    raise RobotError(_('The previous attempt is ending. Try again in a moment.'))
                self.phase = 'disconnected'
            if self.phase != 'disconnected':
                raise RobotError(_('Disconnecting. Wait for it to finish before reconnecting Cozmo.'))
            self.connection_generation += 1
            # A new explicit connection restores the automatic defaults.
            self.companion_disabled_controls.clear()
            self.camera_continuous = False
            self.camera_idle_since = self.camera_paused_until = None
            self.camera_viewed_at = -math.inf
            self.shake_detector.reset()
            self.robot_shaken_at = None
            self.robot_shake_times.clear()
            self._shake_motion_until = -math.inf
            self._fast_reaction_cache = {}
            self._fast_reaction_stop = threading.Event()
            generation = self.connection_generation
            self.connection_ip = ip
            self.pose_reference = secrets.token_hex(16)
            self._last_pose_origin = None
            self._pose_was_unsafe = False
            self.cliff_guard_receipt = self.cliff_guard_requested_at = None
            from .edge_sensor import ChargerEdgeSensor
            self.charger_edge = ChargerEdgeSensor()
            self.phase, self.error = 'connecting', None
        threading.Thread(target=self._connect, args=(ip, generation), daemon=True).start()

    def _connect(self, ip, generation):
        client = None
        try:
            import pycozmo
            from pycozmo import event
            from pycozmo import protocol_encoder
            from pycozmo.exception import ConnectionTimeout
            from .face_compat import install
            install()
            from .protocol_client import ProtocolClient
            factory = self.client_factory or ProtocolClient
            client = factory(robot_addr=(ip, 5551), enable_animations=True, enable_procedural_face=True)
            ready = threading.Event()
            client.add_handler(event.EvtRobotReady, lambda *_: ready.set())
            client.add_handler(event.EvtRobotStateUpdated, self._on_state)
            client.add_handler(event.EvtNewRawCameraImage, self._on_image)
            client.add_handler(protocol_encoder.ObjectAvailable, self._on_object_available)
            client.add_handler(protocol_encoder.RobotPoked, self._on_poked)
            client.add_handler(protocol_encoder.ObjectConnectionState, self._on_cube_connection)
            client.add_handler(protocol_encoder.ObjectTapped, self._on_cube_signal)
            client.add_handler(protocol_encoder.ObjectMoved, self._on_cube_signal)
            client.add_handler(protocol_encoder.ObjectAccel, self._on_cube_signal)
            client.add_handler(protocol_encoder.ObjectPowerLevel, self._on_cube_power)
            client.add_handler(protocol_encoder.ObjectStoppedMoving, self._on_cube_radio_fact)
            client.add_handler(protocol_encoder.ObjectUpAxisChanged, self._on_cube_radio_fact)
            client.add_handler(protocol_encoder.RobotState, self._on_robot_state_packet)
            for docking_event in ('PickAndPlaceResult', 'DockingStatus', 'MovingLiftPostDock', 'LiftLoad'):
                if hasattr(protocol_encoder, docking_event):
                    client.add_handler(getattr(protocol_encoder, docking_event), self._on_dock_event)
            with self.lock:
                if self.phase != 'connecting' or self.connection_generation != generation:
                    return
                self.client = client
                client.start()
                client.connect()
            deadline = time.monotonic() + 12
            while not ready.wait(.2):
                with self.lock:
                    if self.client is not client or self.phase != 'connecting':
                        return
                if time.monotonic() >= deadline:
                    raise ConnectionTimeout('Failed to connect to Cozmo.')
            with self.lock:
                if self.client is not client or self.phase != 'connecting':
                    return
                if client.conn.state != client.conn.CONNECTED:
                    raise ConnectionTimeout('Lost connection during initialization.')
                self._request_cliff_protection(client)
            # A ready transport is not yet a protected robot. Keep connection
            # pending until the command is acknowledged and later telemetry is
            # received. Never wait under the lock needed by _on_state or Stop.
            protection_deadline = time.monotonic() + 5.0
            while True:
                with self.lock:
                    if self.client is not client or self.phase != 'connecting':
                        return
                    if client.conn.state != client.conn.CONNECTED:
                        raise ConnectionTimeout('Lost connection while confirming cliff protection.')
                    if self._cliff_protection_ready():
                        break
                if time.monotonic() >= protection_deadline:
                    raise RobotError(_('Edge protection not confirmed: reconnect Cozmo.'))
                time.sleep(.02)
            with self.lock:
                if self.client is not client or self.phase != 'connecting':
                    return
                if client.conn.state != client.conn.CONNECTED:
                    raise ConnectionTimeout('Lost connection during initialization.')
                try:
                    client.set_volume((self.DEFAULT_VOLUME_PERCENT * 65535 + 50) // 100)
                    self.volume_percent = self.DEFAULT_VOLUME_PERCENT
                except Exception:
                    self.volume_percent = None
                self.phase = 'connected'
                # The first RobotState establishes the charger baseline.
                self.charger_present = self.charger_candidate = None
                self._event(_('Connected; edge protection requested'))
                self.saved_cubes, self.saved_cubes_state = {}, 'reading'
                threading.Thread(target=self._read_saved_cubes, args=(client,), daemon=True).start()
                self.memory_opening = True
                threading.Thread(target=self._open_memory, args=(client, generation), daemon=True).start()
                if client.robot_status & (0x8 | 0x20):
                    self.pending_wake_after_put_down = True
                    self._event(_('Wake on hold: robot picked up'))
                else:
                    self._start_lifecycle('wake', client)
        except Exception as exc:
            with self.lock:
                if self.client is client and self.connection_generation == generation:
                    if type(exc).__name__ == 'ConnectionTimeout':
                        self.error = _('The robot is not responding. Check his power and his Wi-Fi network, then try again.')
                    else:
                        self.error = str(exc) or type(exc).__name__
                    self.phase = 'error'
            if client:
                try:
                    client.stop()
                except Exception:
                    pass
                with self.lock:
                    if self.client is client:
                        self.client = None

    def _watch_manual_edge(self, client):
        """Remember a drop met while driving by hand: the reading may flicker once stopped."""
        flags = self._edge_flags(client)        # brief platform dips near the charger are ignored
        if flags & 0x8:
            self.manual_edge = False            # the person moved Cozmo away
        elif flags & 0x4000 and not self.manual_edge:
            lease = self.motion.active
            if (lease is not None and lease.origin in ('interface', 'sequence')
                    and self.motion.has_forward_wheels(lease.motion)
                    and self.charger_exit is None and self.docking is None and self.charger_search is None):
                self.manual_edge = True
                self._event(_('Drop ahead: driving stopped, only reversing is possible'))

    def _on_state(self, client):
        with self.lock:
            if client is self.client:
                now = time.monotonic()
                if self.state_at is not None:
                    gap = now - self.state_at
                    if gap > 1.0:
                        self.link_gaps = (self.link_gaps + [(round(now, 1), round(gap, 2))])[-20:]
                self.state_at = now
                self.loss_handled = False
                self._update_charger_edge(client, now)
                self._watch_manual_edge(client)
                self._self_right_tick(now)
                self.motion.state_updated()
                pose = self._navigation_pose()
                unsafe_pose = bool(client.robot_status & (0x8 | 0x20))
                if unsafe_pose:
                    self._interrupt_goals('picked_up' if client.robot_status & 0x8 else 'falling')
                if ((pose and self._last_pose_origin is not None and pose.origin_id != self._last_pose_origin)
                        or unsafe_pose and not self._pose_was_unsafe):
                    self.pose_reference = secrets.token_hex(16)
                    self.world.frame_lost(now)
                    self.charger_home = self.charger_home_source = None
                    self.carried_home = None
                self._last_pose_origin = pose.origin_id if pose else self._last_pose_origin
                if unsafe_pose != self._pose_was_unsafe:
                    self._camera_activity()
                self._pose_was_unsafe = unsafe_pose
                if pose and not unsafe_pose:
                    previous = self.world_last_pose
                    if previous and previous[2] == pose.origin_id:
                        self.world_driven += math.hypot(pose.x_mm - previous[0], pose.y_mm - previous[1])
                    self.world_last_pose = (pose.x_mm, pose.y_mm, pose.origin_id)
                    self.world.odometry(self.world_driven)
                else:
                    self.world_last_pose = None
                self._restore_carried_home(pose, unsafe_pose)
                home = None if unsafe_pose else self._valid_home()
                if home is not None:
                    self.world.charger(home, pose.origin_id)
                self._detect_robot_shake(client, self.state_at)
                if (self.moteur is not None and self.brain.enabled and self.phase == 'connected'
                        and self.lifecycle == 'awake' and not self.motion.stop_latched):
                    self._moteur_body(client, now)
                self._detect_tap(client, self.state_at)
                if self.phase == 'connected':
                    self._program_tick(self.state_at, advance=False)
                    self._game_tick(self.state_at, advance=False)
                    self._navigation_tick(self.state_at, advance=False)
                    on_charger = bool(client.robot_status & (0x1000 | 0x2000))
                    self._track_charge_time(on_charger, self.state_at, charging=bool(client.robot_status & 0x2000))
                    self._track_battery(on_charger, getattr(client, 'battery_voltage', None), self.state_at)
                    if self.charger_present is None:
                        self.charger_present = self.charger_candidate = on_charger
                    elif on_charger != self.charger_candidate:
                        self.charger_candidate = on_charger
                        self.charger_changed_at = self.state_at
                    unsafe_to_move = bool(client.robot_status & (0x8 | 0x20))
                    if unsafe_to_move and self.lifecycle in ('waking', 'sleeping'):
                        interrupted_wake = self.lifecycle == 'waking'
                        interrupted_sleep = self.lifecycle == 'sleeping'
                        self._cancel_lifecycle(_('Transition interrupted: robot picked up'))
                        self.pending_wake_after_put_down = interrupted_wake
                        self.pending_sleep_after_put_down = interrupted_sleep and bool(self.charger_candidate)
                    elif not unsafe_to_move and self.pending_wake_after_put_down:
                        self.pending_wake_after_put_down = False
                        self._start_lifecycle('wake', client)
                    elif (not unsafe_to_move and self.pending_sleep_after_put_down
                          and self.charger_present is True):
                        self.pending_sleep_after_put_down = False
                        self._start_lifecycle('sleep', client)

    def _event(self, message, *, category='console', level=Level.EVENT):
        self.event_journal.emit(category, level, message)

    def _finish_planner_stop(self, callback):
        # Planner execution can hold its lock while entering command(). Never
        # wait for that lock under the session lock. Reapply Stop afterwards
        # so a plan racing cancellation cannot leave the motors running.
        try:
            callback()
        finally:
            try:
                self.command('stop', {}, _cancel_planner=False, _stop_source='planner')
            except RobotError:
                pass  # Already disconnected; no motors remain under this session.

    def command(self, action, data, *, _cancel_planner=True, _user=True, _stop_source=None):
        # Keep an uncontended Stop atomic without sending it twice. A contended
        # Stop still runs before waiting, then silences the previous lock owner.
        stop_lock = (action == 'stop' and (not _cancel_planner or self.stop_callback is None)
                     and self.lock.acquire(blocking=False))
        try:
            return self._command(action, data, _cancel_planner=_cancel_planner, _user=_user,
                                 _repeat_stop=not stop_lock, _stop_source=_stop_source)
        finally:
            if stop_lock:
                self.lock.release()

    def _command(self, action, data, *, _cancel_planner=True, _user=True, _repeat_stop=True, _stop_source=None):
        closing = action == 'stop' and self.phase == 'disconnecting'
        # Offline editor commands never touch the robot: they leave its reaction alone.
        if _user and action not in ('stop', 'creation_preview', 'creation_save', 'creation_load'):
            with self.lock:
                self._end_shake_reaction()
                if action != 'camera':
                    self._camera_activity()
        if action == 'rencontre' or action.startswith('rencontre_'):
            with self.lock:
                return self._meeting_command(action, data, user=_user)
        if action in ('creation_preview', 'creation_save', 'creation_load'):
            from .animation_editor import Timeline, preview_timeline
            if action == 'creation_load':
                document = self.media.creations.get(data.get('kind', 'animation'), data.get('name'))
                if document is None:
                    raise ValueError(_('Unknown creation.'))
                self.media.parse_creation(document)
                return document
            recipe = self.media.parse_creation(data.get('document'))
            if action == 'creation_preview':
                if not isinstance(recipe, Timeline):
                    raise ValueError(_('The preview expects a version 2 timeline.'))
                return preview_timeline(recipe)
            document = recipe.to_document() if isinstance(recipe, Timeline) else data['document']
            self.media.creations.save(document)
            return document
        if action == 'voice_settings':
            enabled = data.get('vocalisations')
            if set(data) != {'vocalisations'} or type(enabled) is not bool:
                raise ValueError(_('Invalid vocalisations setting.'))
            with self.lock:
                self.vocalizations_enabled = enabled
                self._voice_setting_pending = enabled
                if not enabled:
                    # Only remove our own queued PCM; preserve eyes, motors and
                    # speech/creations that have since replaced this reaction.
                    queue = getattr(getattr(self.client, 'anim_controller', None), 'queue', None)
                    if queue is not None and self._companion_vocal_audio:
                        owned = {id(packet) for packet in self._companion_vocal_audio}
                        with queue.lock:
                            for index, packet in enumerate(queue.audio_queue):
                                if id(packet) in owned:
                                    queue.audio_queue[index] = None
                    self._companion_vocal_audio = ()
                if self._save_voice():
                    self._voice_setting_pending = None
                return self._voice_status()
        if _user and action != 'stop':
            with self.lock:
                self._voice_tick(time.monotonic())
                if action not in ('volume', 'companion_settings', 'voice_variant'):
                    self._voice_pending = None
        if action == 'stop':
            was_latched = self.motion.stop_latched
            stopped_client = self.client
            early_stop_confirmed = self.motion.stop(stopped_client)
            if not was_latched:
                # Journal after the motor stop, never before it: logging must
                # not delay Stop. Source distinguishes gesture/sign/interface.
                source = _stop_source or ('interface' if _user else 'internal')
                try:
                    self._event(_('Stop requested (source: {source})', source=source),
                                category='robot.stop')
                except Exception:
                    pass
            # Stop also cancels a wanted companion even when disconnected, so a
            # later reconnection never resumes it under the Stop latch.
            self.companion_wanted = False
        elif action == 'resume':
            if not _user:
                raise RobotError(_('Resuming needs an explicit action.'))
            with self.lock:
                self.motion.resume(user=True)
                self.companion_wanted = True
                if self.lifecycle == 'asleep' and self.client and self.phase == 'connected':
                    self._start_lifecycle('wake', self.client)
            return
        elif self.motion.stop_latched and (
                action in self.STOP_LATCHED_ACTIONS
                or action.endswith(('_start', '_enroll_sample', '_enroll_finish'))
                or action in ('companion', 'autonomy', 'search') and data.get('enabled') is not False):
            from .protection import REASONS
            raise RobotError(REASONS['stop_latched'])
        if action == 'stop' and _cancel_planner and self.stop_callback is not None:
            if self.lock._is_owned():
                self.planner_stop_thread = threading.Thread(target=self._finish_planner_stop,
                    args=(self.stop_callback,), name='arret-planificateur', daemon=True)
                self.planner_stop_thread.start()
            else:
                self.stop_callback()
        if action.startswith(('gesture_', 'sign_')) or action in ('colour_learn', 'colour_delete'):
            with self.lock:
                return self._hands_command(action, data)
        for name in self.GAME_TYPES:
            if action == name + '_start':
                action, data = 'game_start', dict(data, game=name)
            elif action == name + '_stop':
                action = 'game_stop'
        if action == 'reveille_moi_start':
            raise ValueError(_('This game has been removed.'))
        if action == 'navigate':
            return self._start_navigation(data)
        enrolling = None
        plan = compile_program(data.get('program')) if action == 'program_start' else None
        audio = self.media.decode_voice(data.get('id')) if action == 'voice' else None
        if action == 'speech':
            audio = self.media.synthesize(data.get('text'), self.voice_variant)
        clip = None
        timeline_recipe = None
        animation_snapshot = None
        if action == 'creation_play':
            with self.lock:
                if self.program.active or self.game.active or self.navigation.active:
                    raise RobotError(_('Stop the current activity before playing this creation.'))
                animation_snapshot = (self.client, self.connection_generation, self.brain_generation)
                pose = self.media.measured_pose(self.client)
            from .animation_editor import Timeline
            recipe = (self.media.parse_creation(data['document']) if 'document' in data else
                      self.media._creation_recipe('animation', 'mine:' + str(data.get('name', ''))))
            if not isinstance(recipe, Timeline):
                raise ValueError(_('Playback expects a version 2 timeline.'))
            timeline_recipe = recipe
            clip, _extra = self.media._compose(recipe, **pose)
            action = 'animation'
        elif action == 'animation':
            name = data.get('name')
            if not isinstance(name, str) or name not in self.media.animation_names():
                raise ValueError(_('Unknown animation.'))
            if 'motion' in data and type(data['motion']) is not bool:
                raise ValueError(_('Invalid movement value.'))
            with self.lock:
                animation_snapshot = (self.client, self.connection_generation, self.brain_generation)
                pose = self.media.measured_pose(self.client)
            clip = self.media.build_animation(name, motion=data.get('motion', False), **pose)
            timeline_recipe = getattr(clip, 'timeline', None)
        with self.lock:
            c = self.client
            if action == 'return_to_charger' and data.get('purpose') == 'rest':
                return self._rest_home(c, time.monotonic())
            if animation_snapshot is not None:
                if (animation_snapshot != (c, self.connection_generation, self.brain_generation)
                        or self.motion.stop_latched):
                    raise RobotError(_('Playback cancelled: the session changed during preparation.'))
                if timeline_recipe is not None:
                    if self.program.active or self.game.active or self.navigation.active:
                        raise RobotError(_('Stop the current activity before playing this creation.'))
                    measured = self.media.measured_pose(c)
                    if not (abs(pose['initial_head_deg'] - measured['initial_head_deg']) <= PROVISIONAL_CREATION_HEAD_TOLERANCE_DEG
                            and abs(pose['initial_lift_mm'] - measured['initial_lift_mm']) <= PROVISIONAL_CREATION_LIFT_TOLERANCE_MM):
                        raise RobotError(_("Cozmo's posture changed: run the creation again."))
            if action == 'stop':
                # Silence anything queued by the previous lock owner after the
                # early lock-free stop, even when disconnecting or already lost.
                stop_confirmed = self.motion.stop(c) if _repeat_stop else early_stop_confirmed
                while self.reactions.pending:
                    self._reaction_result(self.reactions.pending.popleft().situation, 'refused:stop')
                self.game_invitation = None
                self._disable_meeting()
            if action == 'navigation_stop':
                self._stop_navigation('requested_stop')
                return
            if action == 'program_stop':
                self._stop_program(_('Sequence stopped.'))
                return
            if action == 'game_stop':
                self._stop_game(_('Game stopped.'))
                return
            if action in ('game_ready', 'game_color'):
                if not self.game.active:
                    raise RobotError(_('No game running.'))
                now = time.monotonic()
                self._game_tick(now, advance=False)
                if not self.game.active:
                    return
                if action == 'game_ready' and isinstance(self.game, CacheCacheGame):
                    self.game.ready(now)
                elif action == 'game_color' and isinstance(self.game, SuiteCouleursGame):
                    from .cube_lights import COLORS
                    if data.get('color') not in COLORS:
                        raise ValueError(_('Unknown colour.'))
                    self.game.input_color(self.game.object_id, data['color'], now)
                else:
                    raise ValueError(_('This input does not match the current game.'))
                self.game_had_input = True
                self.game_shared |= bool(self._people_present(now) or self._face_in_view(now))
                self._dispatch_game_actions(now)
                return
            if action == 'stop':
                self._interrupt_goals('stop')
                self.cube_connect_pending = None
                self._finish_cubes_diagnostic(_('Three-cube check stopped.'))
                self._release_cube_reservations()
                self._stop_motor_sessions(_('Stop requested.'))
                self._finish_charger_exit('stopped', _('Stop requested'))
                self._finish_docking('stopped', _('Stop requested'))
                self._finish_charger_search('stopped', _('Stop requested'))
                self._stop_navigation('requested_stop')
                self._stop_program(_('Stop requested.'))
                self._stop_game(_('Stop requested.'))
            if self.learning_mode and action != 'stop':
                self._stop_motor_sessions(_('Discovery interrupted by an explicit command.'))
            if self.charger_exit is not None and action != 'stop':
                raise RobotError(_('Cozmo is leaving his charger: wait or stop.'))
            # Settings and switching the companion off stay available while it moves.
            companion_off = action == 'companion_settings' or (action == 'companion' and data.get('enabled') is False)
            if self.charger_search is not None and action != 'stop' and not companion_off:
                raise RobotError(_('Cozmo is looking for his charger: wait or stop.'))
            if self.docking is not None and action != 'stop' and not companion_off:
                raise RobotError(_('Cozmo is heading to his charger: wait or stop.'))
            if self.program.active and action != 'stop':
                raise RobotError(_('Stop the sequence before another command.'))
            if self.cubes_multi_diagnostic and action not in ('stop', 'cubes_diagnostic', 'volume', 'companion_settings'):
                raise RobotError(_('Three-cube check running: wait or stop.'))
            if self._preparing_game() and action not in ('stop', 'volume', 'companion_settings'):
                raise RobotError(_('Game preparation running: wait or stop.'))
            if self.game.active and action not in ('stop',):
                if action == 'game_start':
                    raise RobotError(_('A game is already running: stop it before starting another.'))
                if action in ('cube_color', 'cube_lights', 'cube_blink') and self._game_owns_cube(data.get('object_id')):
                    raise RobotError(_('This cube is used by the game: stop the game before changing its colour.'))
                raise RobotError(_('Stop the game before another command.'))
            if self.navigation.active and action not in ('drive', 'stop') and not companion_off:
                raise RobotError(_('Stop navigation before another command.'))
            if action == 'stop' and self.phase == 'disconnecting' and c:
                self._cancel_lifecycle(_('Falling asleep interrupted'))
                try:
                    self.motion.halt(c)
                finally:
                    threading.Thread(target=self._disconnect_now, daemon=True).start()
                return
            if closing and self.phase == 'disconnected':
                # The disconnection completed while this Stop was being applied
                # (the latch ends the sleep clip at once): Stop is already satisfied.
                return
            if self.phase != 'connected' or not c or c.conn.state != c.conn.CONNECTED:
                raise RobotError(_('Robot not connected.'))
            if action != 'stop' and (self.state_at is None or time.monotonic() - self.state_at > self.TELEMETRY_TIMEOUT):
                raise RobotError(_('Telemetry unavailable: reconnect the robot.'))
            if action in self.INTERRUPTING_ACTIONS:
                self.pending_wake_after_put_down = False
                self.pending_sleep_after_put_down = False
            if (self.lifecycle != 'awake' and (action == 'stop' or not self.motion.stop_latched)
                    and not (action == 'search' and data.get('enabled') is False)
                    and action in self.INTERRUPTING_ACTIONS):
                self._cancel_lifecycle(_('Transition interrupted by a command'))
            handler = self.COMMAND_HANDLERS.get(action)
            if handler is None:
                raise ValueError(_('Unknown command.'))
            enrolling = getattr(self, handler)(action, c, data, CommandContext(
                _user, plan, audio, clip,
                early_stop_confirmed if action == 'stop' else None,
                stop_confirmed if action == 'stop' else None))
        if enrolling is not None:
            try:
                self._finish_enrollment(data['name'].strip(), *enrolling)
            finally:
                with self.lock:
                    self.enrolling = False
                    # No glance at the table right after: the person is still there.
                    self.cube_glance_next = max(self.cube_glance_next, time.monotonic() + self.CUBE_GLANCE_PERIOD)

    @staticmethod
    def _number(data, name, low, high):
        value = data.get(name)
        if isinstance(value, bool) or not isinstance(value, (float, int)) or not low <= value <= high or not math.isfinite(value):
            raise ValueError(_('{name} must be between {low} and {high}.', name=name, low=low, high=high))
        return value

    def _drive_deadline_tick(self, now):
        if self.drive_deadline and now >= self.drive_deadline:
            self._end_goal('drive_deadline', 'completed', 'movement_window_elapsed')
            self._stop_navigation('command_lease_expired', failed=True)
            self.drive_deadline = 0
            if self.client:
                try:
                    lease = self.motion.active
                    if self.search_wheels_active or lease and lease.deadline_at is not None:
                        self.motion.wheels('compagnon', self.client, 0, 0)
                    elif lease is not None:
                        self.motion.halt(self.client)
                except Exception:
                    pass
            self.search_wheels_active = False

    def _watchdog(self):
        while not self.closed.wait(.1):
            with self.lock:
                if (self.phase == 'connected' and self.client and self.state_at is not None
                        and time.monotonic() - self.state_at > self.TELEMETRY_TIMEOUT
                        and not self.loss_handled):
                    self.loss_handled = True
                    self.autonomy = False
                    self._stop_companion(_('Telemetry lost'), keep_wanted=True)
                    self.explore = None
                    if self.lifecycle != 'awake':
                        self._cancel_lifecycle(_('Transition interrupted: telemetry lost'))
                    self.searching = False
                    self.search_wheels_active = False
                    self.search_reason = _('Telemetry lost')
                    try:
                        self.client.cancel_anim()
                        self.motion.halt(self.client)
                    except Exception:
                        pass
                self._voice_tick(time.monotonic())
                self._drive_deadline_tick(time.monotonic())
                self._goal_tick(time.monotonic())
                if self.phase == 'connected':
                    self._save_moods()
                    self._save_world()
                try:
                    if self.phase == 'connected':
                        self._needs_tick(time.monotonic())
                        self._life_tick()
                        self._intention_tick(time.monotonic())
                    self._edge_tick(time.monotonic())
                    self._escape_tick(time.monotonic())
                    self._navigation_tick(time.monotonic())
                    self._program_tick(time.monotonic())
                    self._game_tick(time.monotonic())
                    self._companion_resume_tick(time.monotonic())
                    self._companion_sleep_tick(time.monotonic())
                    self._charger_exit_tick(time.monotonic())
                    self._home_tick()
                    self._charger_search_tick(time.monotonic())
                    self._docking_tick(time.monotonic())
                    self._charge_tick(time.monotonic())
                    self._search_tick(time.monotonic())
                    self._explore_tick(time.monotonic())
                    self._cube_watch_tick(time.monotonic())
                    self._cube_play_tick(time.monotonic())
                    self._cube_search_tick(time.monotonic())
                    self._put_down_tick(time.monotonic())
                    self._lift_check_tick(time.monotonic())
                    self._cube_blink_tick(time.monotonic())
                    self._gaze_maintenance(time.monotonic())
                    self._hands_maintenance(time.monotonic())
                    self._learning_tick(time.monotonic())
                    self._following_tick(time.monotonic())
                    self._meeting_tick(time.monotonic())
                    if not (self.companion_errors and time.monotonic() < self.companion_resume_after):
                        self._brain_tick(time.monotonic())
                    self._camera_duty_tick(time.monotonic())
                    if self.brain.enabled:
                        if self.companion_healthy_since is None:
                            self.companion_healthy_since = time.monotonic()
                        elif time.monotonic() - self.companion_healthy_since >= 30.0:
                            self.companion_errors = 0
                    else:
                        self.companion_healthy_since = None
                except Exception:
                    self._interrupt_goals('controller_error')
                    self.companion_errors = min(self.companion_errors + 1, 6)
                    self.companion_healthy_since = None
                    retry = min(60.0, 2.0 ** self.companion_errors)
                    self.companion_resume_after = max(self.companion_resume_after, time.monotonic() + retry)
                    self._event(_('Companion error; trying again in {seconds} seconds', seconds='{:.0f}'.format(retry)), level=Level.WARN)
                    self._finish_charger_exit('failed', _('Internal error'))
                    self._finish_docking('failed', _('Internal error'))
                    self._finish_charger_search('failed', _('Internal error'))
                    self._stop_navigation('navigation_update_failed', failed=True)
                    self._stop_program(_('Error during the sequence.'), failed=True)
                    self._stop_game(_('Error during the game.'))
                    self._stop_companion(_('Companion mode error'))
                    self.explore = None
                    self.cube_play = None
                    self.cube_search = None
                    self.searching = False
                    self.search_wheels_active = False
                    self.search_reason = _('Error during the search')
                    if self.client:
                        try:
                            self.motion.halt(self.client)
                        except Exception:
                            pass

    def disconnect(self):
        with self.connection_lock:
            self._request_disconnection()

    def _request_disconnection(self):
        self._fast_reaction_stop.set()
        if self.phase == 'disconnecting':
            # The lifecycle queue owns the sleep face/audio until teardown.
            if self.client:
                try:
                    self.motion.halt(self.client)
                except Exception:
                    pass
            return
        self.motion.stop(self.client, motors_first=True, latch=False)
        self._stop_fast_reactions()
        with self.lock:
            c = self.client
            self.cube_connect_pending = None
            self._stop_navigation('disconnected')
            self._stop_program(_('Disconnection requested.'))
            self._stop_game(_('Disconnection requested.'))
            self._finish_cubes_diagnostic(_('Check interrupted: disconnection requested.'))
            self._finish_charger_exit('stopped', _('Disconnection requested'))
            self._finish_docking('stopped', _('Disconnection requested'))
            self._finish_charger_search('stopped', _('Disconnection requested'))
            if self.phase == 'disconnecting':
                return
            can_animate = (c is not None and self.phase == 'connected'
                           and not self.newborn and not self.memory_opening and not self.motion.stop_latched
                           and c.conn.state == c.conn.CONNECTED
                           and hasattr(c, 'play_anim_ppclip')
                           and self.state_at is not None
                           and time.monotonic() - self.state_at < self.TELEMETRY_TIMEOUT)
            if can_animate and self.lifecycle != 'asleep':
                self._stop_search(_('Disconnection requested'))
                self._stop_companion(_('Robot disconnecting'))
                self.autonomy = False
                self.drive_deadline = 0
                self.phase = 'disconnecting'
                try:
                    self.motion.halt(c)
                except Exception:
                    pass
                self._start_lifecycle('sleep', c, disconnect_after=True)
                return
        self._disconnect_now()

    def _disconnect_now(self):
        with self.connection_lock:
            self._close_connection()

    def _close_connection(self):
        self._stop_fast_reactions()
        with self.lock:
            self._self_right_preparation = None
            self._disable_meeting()
            c = self.client
            self._clear_gaze(close=True)
            self._restore_gift_lights()
            # Save the restored character before suspending life writes for teardown.
            # An erase already in progress keeps this save disabled.
            self._voice_pending = None
            self._save_voice()
            self._save_moods(force=True)
            self.life_generation += 1
            self._interrupt_goals('disconnected')
            self.life_paused = True
            self.home_purpose = None
            self.rest_return_error = None
            self.camera_reward = None
            # Discard outcomes before finishing controllers; teardown must never start a reaction worker.
            self.pending_home = None
            self.intentions.clear()
            self._finish_charger_exit('failed', _('Robot disconnected'))
            self._finish_docking('failed', _('Robot disconnected'))
            self._finish_charger_search('failed', _('Robot disconnected'))
            # A Wi-Fi drop restarts the robot's odometry on reconnection: keep the charger as
            # an offset from where the robot stood, to re-anchor it if the link comes back soon.
            home, pose = self._valid_home(), self._navigation_pose()
            if home is not None and pose is not None and not (c and type(c.robot_status) is int
                                                              and c.robot_status & (0x8 | 0x20)):
                dx, dy = home[0] - pose.x_mm, home[1] - pose.y_mm
                ch, sh = math.cos(-pose.heading_rad), math.sin(-pose.heading_rad)
                self.carried_home = {'at': time.monotonic(), 'source': self.charger_home_source,
                                     'rel': (dx * ch - dy * sh, dx * sh + dy * ch, angle(home[2] - pose.heading_rad))}
                self._save_carried_home()
            self.charger_home = None
            self._stop_navigation('disconnected')
            self._stop_program(_('Robot disconnected.'))
            self._stop_game(_('Robot disconnected.'))
            self.lifecycle_generation += 1
            self.connection_generation += 1
            self.connection_ip = None
            self.client = None
            self._save_world(force=True)
            self._clear_memory_snapshot()
            self.pose_reference = secrets.token_hex(16)
            self._last_pose_origin = None
            self._pose_was_unsafe = False
            self.phase = 'disconnected'
            self.lifecycle = 'awake'
            self.charger_present = self.charger_candidate = None
            self.charger_since = self.charger_off_at = None
            self.charge_seen, self.charge_ended_at = False, None
            self.battery_samples.clear()
            self.battery_sampled_at = None
            self.pending_wake_after_put_down = False
            self.pending_sleep_after_put_down = False
            self.drive_deadline = 0
            self.state_at = None
            self.image = None
            self.camera_idle_since = self.camera_paused_until = None
            self.camera_enabled = self.camera_colour = False
            self.camera_frames.clear()
            self.volume_percent = None
            self.autonomy = False
            self._stop_companion(_('Robot disconnected'), keep_wanted=True)
            self._forget_hand_people()
            self.searching = False
            self.search_wheels_active = False
            if self.vision:
                self.vision.closed.set()
                self.vision = None
            self.faces = []
            self.objects.clear()
            self._cancel_game_preparation(_('Cozmo is disconnected. Reconnect him to play.'))
            self._finish_cubes_diagnostic(_('Check interrupted: robot disconnected.'))
            self.cube_connections.clear()
            self.cube_slots = SlotAllocator()
            self.cube_connect_pending = None
            self.cubes_multi_confirmed = False
            self.cubes_multi_result = _('Three-cube check to run again after reconnecting.')
            self.cubes_multi_reports.clear()
            self.cube_reported_slots.clear()
            self.game_cubes.clear()
            self.game_saved_lights = []
            self.cube_moved_at.clear()
            self.presence = None
            self._reset_world()
            self._init_motor_learning(keep_budget=True)
            self.discovered_cubes.clear()
            self.cube_discoveries.clear()
            self.cube_colors.clear()
            self.cube_shaken_at = None
            self.cube_gestures = self._make_cube_gestures()
            self.cube_accel_streams.clear()
            self.cube_pending_moves.clear()
            self.cube_carried = self.cube_put_down_due = False
            self.cube_shake_until.clear()
            self.cube_blinks.clear()
            self.cube_slot_colors.clear()
            self.saved_cubes, self.saved_cubes_state = {}, 'unknown'
            self.cube_tap_timestamps.clear()
            self.cube_diagnostics.clear()
            self.cube_attempts.clear()
            self.cube_signal_at = 0
            self.face_time = 0
            self.last_face_seen_at = 0
            self.last_face_event_at = 0
            self.people_seen.clear()
            self.positive_social.clear()
            self.touch_times.clear()
            self.caress_praise.pending = None
            self.caress_praise.last_touch = None
            self.face_count = 0
            self.game_people = set()
            self.motion_at = self.poked_at = 0
            self.memory_opening = False
            self.life, self.newborn, self.first_face_pending, self.reunion = None, False, False, None
            self.life_info = self.stage_behavior = self.day_phase = None
            self.life_updated_at = None
            self.needs_activity_at = self.needs_rest_since = None
            self.needs_was_active = False
            self.needs_activity_intervals.clear()
            self.lifecycle_variant = None
        # Drain the final needs save outside the session lock, before another
        # session/connection can read this robot's database. A second close after
        # close(wait=False) cannot join the detached memory writer.
        self.memoire.close()
        if c:
            try:
                if c.conn.state == c.conn.CONNECTED:
                    self.motion.halt(c)
                    c.disconnect()
                    time.sleep(.3)
                c.stop()
            except Exception:
                pass

    def close(self):
        with self.lock:
            self._disable_meeting()
        self.disconnect()
        worker = self.lifecycle_worker
        if worker and worker.is_alive() and worker is not threading.current_thread():
            worker.join(timeout=12)
        if self.phase != 'disconnected':
            self._disconnect_now()
        self.closed.set()
        self.motion.close()
        self.watchdog.join(timeout=1)
        self.memory_worker.join(timeout=1)
        self.progress.close()
        self.memoire.close()
        worker = self.navigation_worker
        if worker and worker is not threading.current_thread() and worker.is_alive():
            worker.join(timeout=1)
        self.goal_journal.close()
        self.event_journal.close()
