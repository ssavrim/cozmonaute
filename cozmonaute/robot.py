"""Robot session and command boundary, independent of the web transport."""
import datetime
from dataclasses import replace
import io
import copy
import logging
import math
import os
import secrets
import random
import threading
import time
from collections import deque
from .brain import CompanionBrain, Observation
from .apprentissage import (LearningState, LearningSession, BodyTrial, BodyObservation,
                            CubeObservation, BudgetExceeded)
from .protection import (Motion, MotionGate, Refusal, OBSERVATION_MAX_AGE_S, PROVISIONAL_FLOOR_STEP_MM, PROVISIONAL_FLOOR_STEP_DEG,
                         PROVISIONAL_TRACK_WIDTH_MM, BODY_PACKETS, WHEEL_PACKETS)
from .edges import CliffRetreat, TableMemory
from .cube_game import CubeReactionGame
from .cube_slots import SlotAllocator, connect_cube, free_slot
from .jeux import CacheCacheGame, ReveilleMoiGame, SuiteCouleursGame, MemoireCubesGame
from .gestes_cube import CubeGestureRecognizer
from .programs import ProgramRun, compile_program, MAX_SECONDS
from .firmware import describe_firmware
from .humeurs import Humeurs, LABELS as MOOD_LABELS, MOODS
from .besoins import Besoins
from . import vie, expression, parole, vocalises
from .memoire import Memoire, MemoryClosed
from .progress import LocalProgress
from .event_journal import EventJournal, Level
from .reactions import REACTIONS, battery_percent, gentle_touch
from . import regard
from . import gestes_mains, signes, couleurs
from . import i18n
from .i18n import _, N_
from .monde import CUBES, CubeWorld
from .navigation import (NavigationRequest, NavigationRun, PoseSample, angle, charger_frame,
                         dock_reverse_command, plan_navigation, predock_goal, reason_message)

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
from .session.charger import ChargerMixin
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
from .session.clips import ClipsMixin
from .session.commands import CommandsMixin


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


def volts(value):
    text = '{:.2f} V'.format(value)
    return text.replace('.', ',') if i18n.language() == 'fr' else text


def duration(seconds):
    return '{:.0f} s'.format(seconds) if seconds < 120 else '{:.0f} min'.format(seconds / 60)


SITUATION_LABELS = {
    'gift_show': N_('little show'), 'called_by_name': N_('called by my name'),
    'game_body_wake': N_('woken by a body shake'),
    'touch_happy': N_('touched, happy'), 'touch_annoyed': N_('gently'),
    'robot_shaken': N_('shaken'), 'robot_dizzy': N_('dizzy'), 'robot_annoyed': N_('annoyed by the shaking'), 'robot_recovery': N_('coming round'),
    'robot_stunned': N_('stunned in the hand'), 'robot_groggy': N_('groggy on the ground'),
    'robot_groggy_strong': N_('very groggy on the ground'),
    'falling': N_('fall'), 'picked_up': N_('picked up'), 'held': N_('held in arms'), 'put_down': N_('put down'),
    'upside_down': N_('upside down'), 'on_back': N_('on his back'), 'on_face': N_('on his face'), 'on_left': N_('on his side'),
    'on_right': N_('on his side'), 'stuck_left': N_('asking for help'), 'stuck_right': N_('asking for help'),
    'stuck_over': N_('asking for help'), 'placed_on_charger': N_('put on the charger'), 'cliff': N_('edge'),
    'poked': N_('touched'), 'cube': N_('cube'), 'cube_again': N_('cube, again'), 'face': N_('hello'), 'motion': N_('movement'), 'battery_low': N_('tiredness'),
    'battery_critical': N_('battery very low'), 'bored': N_('little life'), 'idle_on_charger': N_('resting on the charger'),
    'obstacle': N_('obstacle'), 'face_greet': N_('hi there'), 'face_track': N_('looking at you'), 'face_play': N_('shall we play?'),
    'attention': N_('call'), 'fun': N_('little dance'), 'explore_look': N_('quick look'),
    'too_close_scared': N_('fear'), 'too_close_wary': N_('wariness'), 'too_close_annoyed': N_('too close'),
    'cube_seen': N_('a cube!'), 'cube_ready': N_('ready'), 'cube_pounce': N_('lift swipe'), 'cube_win': N_('joy'),
    'cube_sad': N_('disappointment'), 'game_finish_win': N_('joy'), 'game_finish_lose': N_('disappointment'), 'cube_invite': N_('tap the cube'), 'cube_inspect': N_('inspection'), 'cube_lost': N_('cube lost'),
    'first_face': N_('first face'), 'reunion': N_('reunion'), 'reunion_known': N_('reunion'),
    'face_known': N_('hello by name'), 'face_known_play': N_('shall we play?'), 'face_known_replay': N_('play again?'),
    'face_known_calm': N_('quiet hello'), 'stranger_shy': N_('shy'), 'acquaintance_study': N_('studying the face'),
    'acquainted': N_('nice to meet you'),
    'hand_curious': N_('hand held out, curiosity'), 'hand_wary': N_('hand held out, caution'),
    'high_five_happy': N_('high five done'), 'high_five_timeout': N_('high five, another time'),
    'sign_greet': N_('hello in sign'), 'sign_play': N_('invitation to play in sign'),
    'sign_praise': N_('well done in sign'), 'sign_yes': N_('yes in sign'), 'sign_no': N_('no in sign'),
    'colour_found': N_('colour recognised'),
}


class RobotSession(BodyLearningMixin, LifeMixin, LifecycleMixin, MoodMixin, SpeakingMixin, MeetingMixin,
                   MemoryViewsMixin, WorldMixin, NavigationMixin, ChargerMixin, RightingMixin, DockingMixin, CubesMixin,
                   GamesMixin, ProgramRunsMixin, GazeMixin, HandsMixin, HandActionsMixin, FacesMixin, StatusMixin,
                   EdgeSafetyMixin, CubeActivitiesMixin, FirmwareDockMixin, CompanionMixin, BrainLoopMixin, ClipsMixin,
                   CommandsMixin):
    TELEMETRY_TIMEOUT = 3.0
    LIFE_UPDATE_PERIOD = 60.0
    NEEDS_REST_PERIOD = 300.0
    REST_RECOVERED = .7                 # a rest return lasts until the rest need reaches this level
    REST_REQUEST_MAX_S = 900.0
    CAMERA_VIEW_COLOUR_S = 4.0          # keep the colour stream while someone is watching the image
    NEEDS_ACTIVITY_PERIOD = 20 * 60.0
    NEEDS_ACTIVITY_WINDOW = 60 * 60.0
    # Speaker volume sent at every connection: low by default (user request
    # 2026-11-12); the robot's own volume cannot be read back.
    DEFAULT_VOLUME_PERCENT = 25
    SEARCH_LIMIT = 45.0
    SEARCH_HEAD_DEG = 25.0
    # Picked up, falling, on charger, charging, cliff detected.
    SEARCH_UNSAFE_FLAGS = 0x8 | 0x20 | 0x1000 | 0x2000 | 0x4000
    PROGRAM_MEDIA_QUIET_S = 2.0  # Conservative idle confirmation, not a measured hardware latency.
    # Leaving the charger: the front cliff sensor sees the platform edge as a
    # drop (observed 2026-11-12, ~22 mm), so stop-on-cliff is suspended for a
    # straight, bounded drive and always re-enabled afterwards.
    CHARGER_EXIT_SPEED = 30.0
    CHARGER_EXIT_EXTRA_MM = 60.0
    CHARGER_EXIT_MAX_MM = 90.0
    CHARGER_EXIT_CONTACT_MM = 40.0
    CHARGER_EXIT_TIMEOUT = 6.0
    DOCK_TIMEOUT = 10.0
    # Wi-Fi gaps of up to a second happen; the wheel commands' own 0.6 s lease still bounds motion.
    MOTION_TELEMETRY_MAX_AGE = 1.5
    DOCK_EXTRA_MM = 40.0
    DOCK_CLIFF_IGNORE_MM = 40.0
    def __init__(self, client_factory=None, progress=None, memoire=None):
        self.lock = threading.RLock()
        self.connection_lock = threading.RLock()
        self.connection_generation = 0
        self.connection_ip = None
        self.client_factory = client_factory
        self.client = None
        self.phase = 'disconnected'
        self.error = None
        self.image = None
        self.camera_enabled = False
        self.state_at = None
        self.drive_deadline = 0.0
        from .media import MediaLibrary
        self.media = MediaLibrary()
        from .voice import load_choice
        self.voice_variant = load_choice()
        self.volume_percent = None
        self.vocalizations_enabled = True
        self._voice_setting_pending = None
        self._voice_erased = False
        self._companion_vocal_audio = ()
        self.voice_personality = vocalises.Personality()
        self.vocabulary = parole.Vocabulary()
        self.speech_stage = parole.SPEECH_BABILLAGE
        self.speech_rng = random.Random()
        self.voice_seed = 0
        self.last_utterance = None
        self._voice_pending = None
        self._speech_new_word = None
        self.lifecycle = 'awake'
        self.lifecycle_generation = 0
        self.lifecycle_worker = None
        self.charger_present = None
        self.charger_candidate = None
        self.charger_changed_at = 0.0
        # Since when the robot is on its charger, whatever companion mode does; brief contact losses do not count.
        self.charger_since = None
        self.charger_off_at = None
        # During this stay: the charging flag was seen on, and since when it is off again (see _track_charge_time).
        self.charge_seen = False
        self.charge_ended_at = None
        # The last departure from the charger, for the diagnostics and the anti-loop; kept across reconnections.
        self.departure = None
        self.weak_return_pending = False   # went back for a low battery shortly after leaving: the next stay is longer
        self.weak_stay = False             # this stay follows such a return
        # Off the charger: (time, volts) samples for a filtered voltage; on it the robot reads the charger's voltage.
        self.battery_samples = deque()
        self.battery_sampled_at = None
        self.pending_wake_after_put_down = False
        self.pending_sleep_after_put_down = False
        self.vision = None
        self.faces = []
        self.face_names = None
        self.face_width = 1
        self.face_time = 0.0
        self.face_capture_at = 0.0
        self.gaze_state = regard.GazeState()
        self.gaze_faces = []
        self.gaze_face_serial = 0
        self.gaze_motion = None
        self.gaze_cube = None
        self.gaze_previous = None
        self.gaze_frame_at = 0.0
        self.gaze_nonstill_at = 0.0
        self.object_sightings = []
        self.object_follow_until = 0.0
        self.object_follow_since = 0.0
        self.object_follow_rest_until = 0.0
        self.gaze_body_at = None
        self.gaze_turn_sign, self.gaze_turn_count, self.gaze_turn_at = 0, 0, 0.0
        self.gaze_motion_lock = threading.Lock()
        self.reactive_face = None
        self.gaze_follower, self.gaze_follower_at = None, 0.0
        self.regard_status = {'target_kind': None, 'point': [.5, .5], 'follower': None}
        self.name_called_at = None
        self.name_look_until = 0.0
        self.name_look_step = None
        self.name_focus_until = 0.0
        self.touch_times = deque()
        self.positive_social = {}          # person label -> last praise/shared-game time
        self.gift_lights = None            # temporary colours, restored after the authored show
        self.face_name = None
        self.last_face_seen_at = 0.0
        self.last_face_event_at = 0.0
        self.autonomy = False
        self.searching = False
        self.explore = None              # ExploreRun while the companion wanders
        self.table = TableMemory()       # known edges and floor, for blind moves
        self.cliff_retreat = None        # CliffRetreat after the sensor saw a drop
        self.edge_note_at = 0.0          # last edge-safety event (rate limit)
        self.edge_stuck = False          # a retreat could not clear the drop: wait for help
        self.edge_quiet_until = 0.0      # wheels still settling after a retreat
        self.edge_grace_until = 0.0      # held or just put down: the drop seen is the air, not an edge
        self.bumped_at = None            # last collision report from the robot
        self.search_started = 0.0
        self.search_next_wheels = 0.0
        self.search_motion_origin = 'compagnon'
        self.search_step = 0
        self.search_head_raised = False
        self.search_wheels_active = False
        self.search_reason = None
        self.last_auto_move = 0.0
        self.loss_handled = False
        # Leaving the charger (Anki DriveOffChargerContacts + 60 mm): see _charger_exit_tick.
        self.charger_exit = None
        self.charger_exit_result = {'state': 'idle', 'reason': None, 'distance_mm': None}
        # Return to the charger: last robot pose seen on it (x, y, heading, origin).
        self.charger_home = None
        self.charger_home_source = None
        self.carried_home = self._load_carried_home()   # charger relative to the robot when the link dropped
        self.link_gaps = []                # (time, seconds) of telemetry gaps over 1 s
        self.docking = None
        self.docking_result = {'state': 'idle', 'phase': None, 'reason': None}
        # Visual charger search (rotate, look for its marker, then dock).
        self.charger_search = None
        self.charger_search_result = {'state': 'idle', 'reason': None, 'sightings': 0}
        self.raw_image = None
        self.raw_image_at = 0.0
        self._marker_catalog = None
        self.brain = CompanionBrain()
        self.events = deque(maxlen=40)
        self.event_journal = EventJournal(events=self.events)
        self.objects = {}
        self.cube_connections = {}
        self.cubes_multi_confirmed = False
        self.cubes_multi_diagnostic = None
        self.cubes_multi_result = _('Three-cube check not run yet.')
        self.cubes_multi_reports = deque(maxlen=30)
        self.cube_reported_slots = {}
        self.cube_slots = SlotAllocator()
        self.cube_connect_pending = None
        self.game_cubes = {}             # reserved object_id -> physical factory_id
        self.game_saved_lights = []
        self.cube_moved_at = {}
        self.cube_blinks = {}              # object_id -> time to restore its colour
        # The robot keeps a light state per connection slot and gives it to the next cube
        # connected there: the colour is remembered per slot and sent again on connection.
        self.cube_slot_colors = {}
        # Cubes the user paired in the original app, read from robot NV:
        # factory_id -> ObjectType value. Read-only.
        self.saved_cubes = {}
        self.saved_cubes_state = 'unknown'
        self.saved_cube_reader = None
        self.cube_tap_timestamps = {}
        self.game = CubeReactionGame()
        self.game_preparation = None
        self.game_invitation = None         # (game, deadline): a spoken invitation a tap on a cube accepts
        self.game_name = 'feu_vert'
        self.game_recorded = False
        self.game_generation = 0
        self.game_had_input = False
        self.game_shared = False
        self.game_saved_light = None
        self.cube_colors = {}
        self.discovered_cubes = set()
        self.cube_discoveries = deque(maxlen=3)
        self.cube_shaken_at = None
        self.gesture_thresholds = os.environ.get('COZMONAUTE_CUBE_THRESHOLDS') or None
        self.cube_gestures = self._make_cube_gestures()
        self.cube_accel_streams = set()
        self.cube_pending_moves = {}
        self.cube_shake_until = {}
        self.progress = progress if progress is not None else LocalProgress()
        # The robot's own memory (docs/specs/memory.md): RAM only unless the app gives a folder.
        self.memoire = memoire if memoire is not None else Memoire()
        self._memory_aliases = {}
        self._rich_memory_snapshot = {**self.memoire.snapshot(), 'episodes': [], 'reflections': []}
        self._rich_memory_generation = 0
        self._rich_memory_token = self._memory_view_token()
        self._init_meeting()
        self._init_hands()
        # Its life (docs/use-cases/a-birth-daily-life.md), read from the memory when it opens.
        self.memory_opening = False         # the memory of this connection is being opened and read
        self.life = None                    # {'naissance_a', 'nom'}, None until the memory was read
        self.newborn = False                # no birth in the memory: companion mode starts with the birth
        self.birth_sequence = None          # chosen once for this pending birth; kept through Stop/disconnection
        self.birth_sequence_robot = None    # a different robot must get its own choice
        self.pending_birth_sequences = {}   # robot serial -> story, until its birth completes or is erased
        self.first_face_pending = False     # born, and no face seen yet
        self.reunion = None                 # {'days', 'people', 'slow_wake'}: a long absence, until a face is met
        self.lifecycle_variant = None       # what the current wake plays: 'wake', 'reunion' or 'birth'
        # Character moods (docs/specs/character-states.md), saved in the memory.
        self.mood_holiday_started = None
        self.mood_holiday_offset = 0.0
        self.humeurs = Humeurs(clock=lambda: (self.mood_holiday_started if self.mood_holiday_started is not None
                                              else time.monotonic()) - self.mood_holiday_offset,
                              wall=self.memoire.clock)
        self.besoins = Besoins(clock=time.monotonic)
        self.variant_chooser = expression.VariantChooser()
        self.life_updated_at = None
        self.life_generation = 0            # RAM version: every life setter invalidates pending disk snapshots
        self.life_paused = False
        self.life_refresh_lock = threading.Lock()
        self.life_info = None
        self.stage_behavior = None
        self.day_phase = None
        self.needs_activity_at = None
        self.needs_was_active = False
        self.needs_activity_intervals = deque()
        self.needs_rest_since = None
        self.intentions = set()
        self.pending_home = None
        self.home_purpose = None
        self.rest_return_error = None
        self.rest_return_error_until = 0.0
        self.camera_reward = None
        self.camera_reward_serial = 0
        self.night_rest_return = None
        self.mood_saved_at = 0.0
        self.mood_face_last = None          # last time a face was in view (moods)
        self.presence = None                # {'since', 'last', 'names', 'familiar'}: people in view, for the memory
        self.people_seen = {}               # face label -> last time recognized in view (RAM, this connection)
        self.face_count = 0                 # faces in the latest frame
        self.game_people = set()            # people present when a Feu vert game started
        self.enrolling = False              # a face is being learned (B3)
        self.face_registry_generation = 0   # clearing faces invalidates any enrollment still collecting samples
        self.mood_face_since = None         # start of the current continuous presence
        self.mood_long_done = False
        self.game_light_error = None
        self.program = ProgramRun()
        self.navigation = NavigationRun()
        self.navigation_generation = 0
        self.navigation_client = None
        self.navigation_motion_origin = 'interface'
        self.navigation_worker = None
        self.pose_reference = secrets.token_hex(16)
        self._last_pose_origin = None
        self._pose_was_unsafe = False
        self.cube_diagnostics = deque(maxlen=12)
        self.cube_attempts = {}
        self.cube_signal_at = 0.0
        self.poked_at = 0.0
        self.motion_at = 0.0
        self.last_brain_state = 'off'
        # Companion reactions: animation in progress, orientation memory, triggers.
        self.companion_busy_until = 0.0
        self.companion_orientation = 'upright'
        self.companion_wheels = True
        self.companion_explore = True      # wander when nothing else happens (needs wheels)
        self.companion_sleep_full_since = None
        self.companion_slept_at = None
        self.companion_off_charger_since = None
        self.face_follow_until = 0.0       # turn the body toward the face in view until then
        self.face_sizes = []               # (time, width fraction) of the largest face, recent
        self.cube_seen = None              # {'at', 'xy', 'name', 'distance'}: latest cube from the camera
        self.cube_look_at = 0.0            # when the latest cube look finished (seen or not)
        self._reset_world()
        self.cube_watch_worker = None
        self.cube_watch_next = 0.0
        self.cube_look_wanted = False      # the cube game asks for a look now
        self.cube_play = None
        self.cube_play_last_game = None
        self.cube_play_nav = None          # navigation run id started by the cube game
        self.cube_play_tap_seen = 0.0
        self.cube_play_pickup_at = None
        self.cube_glance_until = 0.0       # head lowered to look at the table for cubes
        self.cube_glance_next = 0.0
        self.cube_glance_from = None       # head angle (rad) before it was lowered for cubes
        self.cube_looks = 0
        self.cube_search = None            # turning in place looking for a cube
        self.fw_dock = None                # experimental docking with the robot's own controller
        self.fw_dock_log = []
        self.fw_dock_result = None         # latest PickAndPlaceResult: {'at', 'success', 'result'}
        self.lift_load = None              # latest LiftLoad answer: {'at', 'has_load'}
        self.lift_check_due = None
        self.put_down_run = None
        self.raw_image_ts = None           # robot timestamp of raw_image
        self.robot_ts = None               # latest robot clock from RobotState
        self.cube_look_error = None
        self.face_close_at = None
        self.manual_edge = False
        self.game_falling_since = None
        self.companion_wanted = True
        self.companion_resume_after = 0.0
        self.program_media_quiet_since = None
        self.companion_disabled_controls = set()
        self.companion_errors = 0
        self.companion_healthy_since = None
        self.cliff_guard_receipt = None
        self.cliff_guard_requested_at = None
        from .edge_sensor import ChargerEdgeSensor
        from .self_righting import SelfRighting
        self.charger_edge = ChargerEdgeSensor()
        self.self_righting = SelfRighting()
        self.self_right_lease = None
        self.self_right_back = False
        self._self_right_preparation = None
        self._self_right_help_clip = None
        self._self_right_help_at = None
        self.rest_requested_until = 0.0     # a rest return was asked: stay on the charger until rested
        self.camera_viewed_at = -math.inf   # last time a browser fetched the camera image
        self.charger_void_noted = False
        self._trigger_library = None
        from .reactions import CaressPraise, TapDetector
        self.tap_detector = TapDetector()
        self.caress_praise = CaressPraise()
        from .secousses import ShakeDetector
        from .sequences import shake_reaction
        self.shake_detector = ShakeDetector()
        self.robot_shaken_at = None
        self.robot_shake_times = deque(maxlen=16)
        self._companion_body_until = 0.0
        self._fast_reaction_cache = {}
        self._fast_reaction_worker = None
        self._fast_reaction_stop = threading.Event()
        self._fast_reaction_silent = {kind: shake_reaction(kind) for kind in ('startle', 'dizzy', 'annoyed', 'recovery', 'stunned', 'groggy', 'groggy_strong')}
        self._fast_reaction_still_silent = {kind: shake_reaction(kind, motors=False)
                                            for kind in ('startle', 'dizzy', 'annoyed', 'recovery', 'stunned', 'groggy', 'groggy_strong')}
        self._fast_reaction_fallback = self._fast_reaction_silent['startle']
        self._shake_motion_until = -math.inf
        self._shake_face_hold = None
        self.brain_generation = 0
        # Provisional, adjustable threshold; not a battery percentage.
        self.low_battery_voltage = 3.5
        self._init_motor_learning()
        self.closed = threading.Event()
        self.motion = SessionMotionGate(lambda: self.client, state=self._motion_state,
                                 journal=self._motion_event, migration=True,
                                 migration_state=self._migration_motion_state)
        self.motion.start_monitor(stop_event=self.closed)
        self.watchdog = threading.Thread(target=self._watchdog, daemon=True)
        self.watchdog.start()
        self.memory_worker = threading.Thread(target=self._memory_refresh_loop, daemon=True, name='memory-views')
        self.memory_worker.start()

    # --- Body discovery ----------------------------------------------------

    # Provisional physical limits; these require measurements on the robot.
    LEARNING_PAUSE_S = 8.0
    LEARNING_CUBE_LOOK_PERIOD_S = .2
    FOLLOW_SPEED_MMPS = 25.0
    FOLLOW_PULSE_S = .35
    FOLLOW_MAX_DISTANCE_MM = 100.0
    FOLLOW_AWAY_MM = 15.0
    FOLLOW_MIN_CUBE_MM = 180.0
    FOLLOW_BASELINE_MIN_S = 1.0
    FOLLOW_BASELINE_MAX_S = 3.0
    FOLLOW_MIN_SAMPLES = 3
    FOLLOW_TREND_FRACTION = .75

    def _init_motor_learning(self, *, keep_budget=False):
        previous_budget = getattr(self, 'learning_budget', None) if keep_budget else None
        self.learning = LearningState()
        self.learning_budget = previous_budget
        self.learning_mode = None
        self.learning_trial = None
        self.learning_reason = None
        self.learning_next_at = 0.0
        self.follow_lease = None
        self.follow_until = 0.0
        self.follow_distance = 0.0
        self.follow_samples = {}
        self.follow_totals = {}
        self.follow_seen_at = {}
        self.follow_target = None
        self.raw_image_pose = None
        self.raw_image_head = None
        self.raw_image_reference = None

    def _save_motor_learning(self):
        if self.memoire.is_open and not self.life_paused:
            self.memoire.save_motor_learning({'learning': self.learning.to_dict()})

    def _restore_motor_learning(self):
        self._stop_motor_sessions(_('Memory reloaded'))
        self.learning = LearningState()
        if self.memoire.is_open:
            try:
                saved = self.memoire.load_motor_learning()
                if saved:
                    self.learning = LearningState.from_dict(saved['learning'])
            except (ValueError, KeyError, TypeError):
                self.learning_reason = _('Motor memories unreadable: new measurements needed.')

    def _learning_status(self, now):
        # Durable acquisition dates come only from measured body discovery.
        return {'competences': [{'nom': 'corps_' + name, 'depuis': model['depuis']}
                                for name, model in self.learning.progress()['corps'].items() if model['calibre']]}

    def _stop_following(self):
        if self.follow_lease:
            self.motion.finish(self.follow_lease)
        self.follow_lease = None

    def _stop_motor_sessions(self, reason, now=None):
        now = time.monotonic() if now is None else now
        self._stop_following()
        trial = self.learning_trial
        self.learning_trial = None
        self.learning_mode = None
        self.learning_reason = reason
        if trial and trial.get('lease'):
            self.motion.finish(trial['lease'])
        if self.learning_budget:
            self.learning_budget.finish(now=now)
        if trial:
            self._save_motor_learning()

    def _learning_open(self, mode, now):
        if self.learning_mode is not None:
            raise RobotError(_('A discovery is already running.'))
        if self.motion.stop_latched:
            raise RobotError(_('Stop requested: resume the controls explicitly.'))
        if self.learning_budget and self.learning_budget.reason(now) is not None:
            raise RobotError(self.learning_budget.reason(now))
        if self.learning_budget is None:
            if not self.motion.start_learning_session(autonomous=True):
                raise RobotError(_('A trial is still running.'))
            self.learning_budget = LearningSession(now)
        elif not self.motion.start_learning_session(autonomous=True):
            raise RobotError(_('Learning budget unavailable.'))
        self.learning_mode, self.learning_reason = mode, None
        self.learning_next_at = now

    def _camera_cube(self, name, now, *, after=None, max_age=OBSERVATION_MAX_AGE_S):
        position = self.world.camera_positions.get(name)
        pose = self._navigation_pose()
        if (position is None or pose is None or position.frame_id != (self.pose_reference, pose.origin_id)
                or not 0 <= now - position.at <= max_age
                or after is not None and position.at <= after):
            return None
        return CubeObservation(position.center_mm, str(position.frame_id), name, time.time() - now + position.at)

    def _begin_learning_trial(self, trial, motion, now, **extra):
        state = self._motion_state()
        known = state['known_floor'](motion) if callable(state['known_floor']) else state['known_floor']
        try:
            self.learning_budget.begin(trial, now=now, known_floor=known,
                                       clearance_mm=state['clearance_mm'], stopped=self.motion.stop_latched)
        except BudgetExceeded as exc:
            self._stop_motor_sessions(str(exc), now)
            return False
        # Reservation is visible before the transport checks the session budget.
        self.learning_trial = {'trial': trial, 'until': now + trial.duration_s,
                               'pose': self._navigation_pose(), 'started': now, **extra}
        lease = self.motion.request('apprentissage', motion, limites={'duration_s': trial.duration_s}, client=self.client)
        if not lease:
            self.learning_budget.finish(now=now)
            self.learning_trial = None
            if self.learning_mode == 'body':
                self.learning_mode = None
            self.learning_reason = lease.reason
            self.learning_next_at = now + self.LEARNING_PAUSE_S
            return False
        self.learning_trial['lease'] = lease
        return True

    def _start_body_trial(self, now):
        if not self._gaze_motor_safe(self.client, now) or self.motion.active or now < self.learning_next_at:
            return
        try:
            head = math.degrees(self.client.head_angle.radians)
            lift = self.client.lift_position.ratio
            # Tolerate rounding noise around the lift's end stops (seen as -2.6e-9 in the simulator).
            if not math.isfinite(head) or not math.isfinite(lift) or not -30 <= head <= 50 or not -.02 <= lift <= 1.02:
                return
            lift = max(0., min(1., lift))
            known = self._motion_state()['known_floor'](Motion(left=15., right=15., distance_mm=30., duration_s=2.))
            # The companion discovers its head and lift on its own, never its wheels.
            trial = self.learning.body.plan(head_deg=max(-10., min(20., head)),
                                           lift_height=max(.15, min(.55, lift)), known_floor=known,
                                           allow_wheels=False)
        except (AttributeError, ValueError):
            return
        if trial is None:
            return
        if self.learning_mode is None:
            try:
                self._learning_open('body', now)
            except RobotError:
                return
        preparation = (trial.actuator == 'head' and not -10 <= head <= 20
                       or trial.actuator == 'lift' and not .15 <= lift <= .55)
        if preparation:
            # Enter the planner's range in small unscored steps; do not pretend
            # a clamped initial pose was actually observed during calibration.
            if trial.actuator == 'head':
                target = head + max(-6., min(6., max(-10., min(20., head)) - head))
                trial = BodyTrial('head', 0., 0., 1.2)
                move = Motion(kind='head', value=math.radians(target), duration_s=1.2,
                              kwargs={'max_speed': math.radians(5.)})
            else:
                from pycozmo.robot import LiftPosition
                target = lift + max(-.08, min(.08, max(.15, min(.55, lift)) - lift))
                trial = BodyTrial('lift', .3, .3, 1.)
                move = Motion(kind='lift', value=LiftPosition(ratio=target).height.mm, duration_s=1.,
                              kwargs={'max_speed': .15})
        elif trial.actuator == 'head':
            move = Motion(kind='head', value=math.radians(trial.target), duration_s=trial.duration_s,
                          kwargs={'max_speed': math.radians(5.)})
        else:
            from pycozmo.robot import LiftPosition
            move = Motion(kind='lift', value=LiftPosition(ratio=trial.target).height.mm,
                          duration_s=trial.duration_s, kwargs={'max_speed': .15})
        self._begin_learning_trial(trial, move, now, preparation=preparation)

    def _learning_tick(self, now):
        run = self.learning_trial
        if self.learning_mode is None:
            return
        if self.motion.stop_latched or not self.client or self.phase != 'connected':
            self._stop_motor_sessions(_('Stop or link lost.'), now)
            return
        if run:
            lease = run['lease']
            if now < run['until']:
                if not lease.active or not self.motion.renew(lease):
                    self._stop_motor_sessions(lease.reason or _('Trial interrupted.'), now)
                return
            if lease.stop_not_confirmed:
                self._stop_motor_sessions(_('Motor stop not confirmed.'), now)
                return
            if not lease.active and lease.stopped_by not in ('duration_limit', 'learning_budget'):
                self._stop_motor_sessions(lease.reason, now)
                return
            if lease.active and not self.motion.finish(lease):
                self._stop_motor_sessions(_('Motor stop not confirmed.'), now)
                return
            try:
                if not run.get('preparation'):
                    trial = run['trial']
                    observation = (BodyObservation(head_deg=math.degrees(self.client.head_angle.radians))
                                   if trial.actuator == 'head' else
                                   BodyObservation(lift_height=self.client.lift_position.ratio))
                    self.learning.body.observe(trial, observation, at=time.time())
            except (ValueError, AttributeError) as exc:
                self._stop_motor_sessions(str(exc), now)
                return
            self.learning_budget.finish(now=now)
            self.learning_trial = None
            self.learning_next_at = now + self.LEARNING_PAUSE_S
            self.learning_reason = _('Trial measured.')
            self._save_motor_learning()
            self.learning_mode = None
            return
        if now < self.learning_next_at:
            return
        reason = self.learning_budget.reason(now)
        if reason:
            self._stop_motor_sessions(reason, now)
            return
        self._start_body_trial(now)

    @staticmethod
    def _person_follow_key(target):
        return 'personne:' + target.name if target.name else target.id

    def _observe_follow_targets(self, now):
        # Visibility, rather than gaze selection, controls when caps expire.
        visible = {'cube:' + name: position.at for name, position in self.world.camera_positions.items()
                   if self._camera_cube(name, now) is not None}
        visible.update({self._person_follow_key(target): at for target, at in self.gaze_faces
                        if 0 <= now - at <= OBSERVATION_MAX_AGE_S})
        for key, at in visible.items():
            previous = self.follow_seen_at.get(key)
            if previous is not None and at - previous > OBSERVATION_MAX_AGE_S:
                self.follow_samples.pop(key, None)
                self.follow_totals.pop(key, None)
            self.follow_seen_at[key] = max(at, previous if previous is not None else at)
        for key, at in list(self.follow_seen_at.items()):
            if now - at > OBSERVATION_MAX_AGE_S:
                self.follow_samples.pop(key, None)
                self.follow_totals.pop(key, None)
                del self.follow_seen_at[key]

    def _follow_held(self, now):
        return (self.gift_lights is not None or self.brain.gift_wait_until is not None
                or now < self.name_look_until or now < self.name_focus_until
                or now < self.face_follow_until or now - self.last_auto_move < self.GAZE_SETTLE_S)

    def _following_tick(self, now):
        self._observe_follow_targets(now)
        if self.follow_lease is not None:
            target_at = self.follow_target[1] if self.follow_target else 0.
            if (now >= self.follow_until or now - target_at > OBSERVATION_MAX_AGE_S
                    or not self._gaze_motor_safe(self.client, now) or self._follow_held(now) or self.motion.stop_latched):
                self._stop_following()
            elif not self.follow_lease.active or not self.motion.renew(self.follow_lease):
                self._stop_following()

    def _follow_driving(self, decision, now):
        """Only fresh, receding identified face/cube targets earn short pulses.

        Face width is a relative distance cue, never a metric range estimate.
        Gaze's head/body handoff always gets the direction before translation.
        """
        target = decision.target
        self._observe_follow_targets(now)
        if target is None or target.kind not in ('face', 'cube'):
            return False
        if target.kind == 'cube':
            name = self._marker_cube(target.id.removeprefix('cube:'))
            observation = self._camera_cube(name, now)
            pose = self._navigation_pose()
            if observation is None or pose is None:
                return False
            measure = math.hypot(observation.position_mm[0] - pose.x_mm, observation.position_mm[1] - pose.y_mm)
            at = self.world.camera_positions[name].at
            far = measure >= self.FOLLOW_MIN_CUBE_MM
        else:
            # Detector order matches gaze_faces; use this target's own size.
            index = next((i for i, (face, _) in enumerate(self.gaze_faces) if face.id == target.id), None)
            if index is None or not self.faces or index >= len(self.faces):
                return False
            _x, _y, width, _h = self.faces[index]
            measure = width / self.face_width
            at = self.face_capture_at
            far = measure < .25
        key = 'cube:' + name if target.kind == 'cube' else self._person_follow_key(target)
        if target.kind == 'cube':
            self.cube_look_wanted = True
        if not math.isfinite(measure) or measure <= 0 or not 0 <= now - at <= OBSERVATION_MAX_AGE_S:
            return False
        samples = self.follow_samples.setdefault(key, deque())
        if samples and at <= samples[-1][1]:
            return False
        if samples and at - samples[-1][1] > OBSERVATION_MAX_AGE_S:
            samples.clear()
        samples.append((measure, at))
        while samples and at - samples[0][1] > self.FOLLOW_BASELINE_MAX_S:
            samples.popleft()
        if self.follow_target and self.follow_target[0] == key:
            self.follow_target = key, at
        if (len(samples) < self.FOLLOW_MIN_SAMPLES or at - samples[0][1] < self.FOLLOW_BASELINE_MIN_S
                or self.motion.active or self.drive_deadline
                or not self.companion_wheels or not self._gaze_motor_safe(self.client, now)
                or self.client.robot_status & (0x1000 | 0x2000) or self.learning_mode
                or not self._turn_safe(now) or self.brain.state == 'resting' or self._follow_held(now)):
            return False
        baseline = samples[0][0]
        away = measure - baseline >= self.FOLLOW_AWAY_MM if target.kind == 'cube' else measure < baseline * .9
        sign = 1 if target.kind == 'cube' else -1
        changes = [sign * (new[0] - old[0]) for old, new in zip(samples, list(samples)[1:])]
        consistent = sum(change > 0 for change in changes) >= self.FOLLOW_TREND_FRACTION * len(changes)
        if not away or not consistent or not far:
            return False
        self.follow_target = key, at
        self.follow_distance = self.follow_totals.get(key, 0.)
        # A target near an edge of the image is first redirected by regard.handoff.
        if decision.movement.body_deg or decision.movement.head_deg or not .3 <= target.point[0] <= .7:
            return False
        distance = self.FOLLOW_SPEED_MMPS * self.FOLLOW_PULSE_S
        if self.follow_distance + distance > self.FOLLOW_MAX_DISTANCE_MM:
            return False
        lease = self.motion.request('compagnon', Motion(left=self.FOLLOW_SPEED_MMPS, right=self.FOLLOW_SPEED_MMPS,
            distance_mm=distance, duration_s=self.FOLLOW_PULSE_S, observed_at=at, perception_guided=True),
            limites={'speed_mmps': self.FOLLOW_SPEED_MMPS, 'distance_mm': distance,
                     'duration_s': self.FOLLOW_PULSE_S}, client=self.client)
        if not lease:
            return False
        self.follow_lease, self.follow_until = lease, now + self.FOLLOW_PULSE_S
        self.follow_distance += distance
        self.follow_totals[key] = self.follow_distance
        self._note_gaze_follower('driving', now)
        return True

    def _motion_event(self, entry):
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

    def _open_memory(self, client, generation):
        try:
            self._read_memory(client, generation)
        finally:
            self._refresh_memory_safely()
            with self.lock:
                if self.connection_generation == generation:
                    self.memory_opening = False
            self._warm_fast_reactions(client, generation)

    def _read_memory(self, client, generation):
        """Open this robot's memory outside the robot lock; a robot without a serial keeps none."""
        serial = getattr(client, 'serial_number', None)
        if type(serial) is not int or not 0 < serial < 2**32:
            return
        try:
            token = self.memoire.open(serial)
        except Exception as exc:
            self._event(_('Memory unavailable: {error}', error=type(exc).__name__))
            return
        with self.lock:
            life_generation = self.life_generation
        try:
            states = self.memoire.load_states()
            needs_saved = self.memoire.state_details('besoins')
            places = {name: fact['valeur'] for name in CUBES for fact in self.memoire.facts(name[-5:].lower())
                      if fact['predicat'] == 'dernier_endroit'}
            life = self.memoire.life() or {}
            milestone_rows = self.memoire.milestones()
            milestones = {m['type'] for m in milestone_rows}
            discoveries = {name[-5:].lower() for name in CUBES
                           if any(f['predicat'] == 'decouvert' for f in self.memoire.facts(name[-5:].lower()))}
            discoveries.update(m['sujet'] for m in milestone_rows if m['type'] == 'premier_cube' and m['sujet'])
            colors = {name: fact['valeur'] for name in CUBES for fact in self.memoire.facts(name[-5:].lower())
                      if fact['predicat'] == 'couleur'}
            erased = self.memoire.state_details('jalons_effaces') or {}
            milestones.update(kind for kind, subject in erased.get('signatures', []))
            people = set(self.memoire.people())
        except MemoryClosed:
            states, places, life, milestones, people = None, {}, None, set(), set()
            discoveries, colors = set(), {}
        with self.lock:
            current = self.client is client and self.connection_generation == generation
            # The snapshot also restores moods, needs and places; an intervening setter
            # (especially erasure or holidays) invalidates all of that evidence together.
            snapshot_current = current and life_generation == self.life_generation
            if snapshot_current and states is not None:
                # A cumulative holiday counter needs a baseline at each saved reference.
                baseline = (needs_saved or {}).get('vacances_cumul_s', life.get('vacances_cumul_s', 0.0))
                holiday_delta = max(0.0, life.get('vacances_cumul_s', 0.0) - baseline)
                now_wall = self.memoire.clock()
                from .memoire import from_iso, iso
                adjusted = {name: (value, age, iso(now_wall - vie.effective_needs_duration(
                    from_iso(saved_at), now_wall, life.get('vacances_depuis'), vacances_cumul_s=holiday_delta)))
                            for name, (value, age, saved_at) in states.items()}
                self.mood_holiday_started = time.monotonic() if life.get('vacances_depuis') else None
                self.mood_holiday_offset = 0.0
                self.humeurs.restore(adjusted)
                saved_at = states.get('besoins', (0, 0, None))[2]
                elapsed = vie.effective_needs_duration(from_iso(saved_at), now_wall,
                    life.get('vacances_depuis'), vacances_cumul_s=holiday_delta) if saved_at else 0.0
                self.besoins.restore((needs_saved or {}).get('state', states), elapsed_seconds=elapsed)
                self.besoins.set_vacances(vie.is_on_holidays(life.get('vacances_depuis')))
                self.mood_holiday_started = time.monotonic() if self.besoins.vacances else None
                self.mood_saved_at = time.monotonic()
            if snapshot_current:
                self._restore_hand_learning()
                self._restore_motor_learning()
                self._restore_world(places)
                self.discovered_cubes.update(discoveries)
                self.cube_discoveries = deque((n for n in self.cube_discoveries
                                              if n[-5:].lower() not in discoveries), maxlen=3)
                from .cube_lights import COLORS
                self.cube_colors.update({n: c for n, c in colors.items() if isinstance(c, str) and c in COLORS})
                for ident, cube in self.cube_connections.items():
                    name = self._cube_name(cube['type'])
                    if name in self.cube_colors and not self.game.active:
                        self._cube_light(ident, self.cube_colors[name])
            if snapshot_current and life is not None:
                self.birth_sequence_robot = serial
                self.birth_sequence = self.pending_birth_sequences.get(serial)
                self._restore_life(life, milestones, people)
            if snapshot_current:
                # Life restoration lifts the write pause left by disconnection.
                self._voice_erased = False
                self._restore_voice(serial)
            if current:
                # Restoration is committed before life_info becomes observable. A
                # slow journal/view refresh must not suppress a holiday or close save.
                self.memory_opening = False
        if current:
            self._life_tick(force=True)
        if not current:
            self.memoire.close(wait=False, token=token)

    # --- Its life: birth, reunions, name (docs/use-cases/a-birth-daily-life.md) ---

    # VIE-10: after more than two days without a connection, the wake is slower and the first face a reunion.
    REUNION_AFTER = 2 * 86400.0
    # The longest transition (the birth) and the cap on the others.
    LIFECYCLE_MAX = {'birth': 24.0}
    LIFECYCLE_DEFAULT_MAX = 10.0
    NAME_MAX = 24

    def _restore_life(self, life, milestones, people):
        born = bool(life.get('naissance_a'))
        self.life_generation += 1
        self.life_paused = False
        self.life = dict(life, naissance_a=life.get('naissance_a'), nom=life.get('nom'))
        self.newborn = not born
        self.first_face_pending = born and 'premier_visage' not in milestones
        last = self.memoire.last_activity
        holiday_delta = max(0.0, life.get('vacances_cumul_s', 0.0) - life.get('activite_vacances_cumul_s', 0.0))
        absence = vie.handle_absence(last if born else None, self.memoire.clock(), life.get('vacances_depuis'),
                                     vacances_cumul_s=holiday_delta)
        away = absence.absence_days * vie.DAY
        if away >= self.REUNION_AFTER and not self.first_face_pending:
            self.reunion = {'days': away / 86400, 'people': people, 'slow_wake': False,
                            'level': absence.level, 'joy_scale': absence.joy_scale, 'greeting': absence.greeting}
            self._event(_('Reunion: {days} days apart', days=int(away // 86400)))
        elif self.newborn:
            self._event(_("New memory: companion mode will start with Cozmo's birth"))

    def _wake_variant(self):
        """What a wake plays: the birth (once per robot, in companion mode), a slow wake after a long absence,
        or the ordinary wake."""
        if self.newborn and self.companion_wanted and self.memoire.is_open:
            if self.birth_sequence is None:
                from .sequences import BIRTH_VARIANTS
                self.birth_sequence = secrets.choice(tuple(BIRTH_VARIANTS))
                self.pending_birth_sequences[self.birth_sequence_robot] = self.birth_sequence
            return 'birth'
        if self.reunion and not self.reunion['slow_wake']:
            self.reunion['slow_wake'] = True
            return 'reunion'
        return 'wake'

    def _record_birth(self):
        """The birth played to its end: remember it (an interrupted birth is played again)."""
        from .memoire import iso
        if self.life_paused or self.life is None:
            return
        self.newborn = False
        self.first_face_pending = True
        born = iso(self.memoire.clock())
        self.life_generation += 1
        self.life = dict(self.life or {'nom': None}, naissance_a=born)
        try:
            self.memoire.set_life(naissance_a=born)
            self.memoire.record('naissance', data={'sequence': self.birth_sequence})
            self.memoire.add_milestone('naissance', _('First awakening'))
        except MemoryClosed:
            pass
        self._event(_('Cozmo is born: give him a name and get acquainted'))
        self.pending_birth_sequences.pop(self.birth_sequence_robot, None)
        self._life_tick(force=True)

    LIFE_MILESTONE_GRACE = 120.0

    def _life_tick(self, now=None, force=False):
        """Schedule disk work outside the robot lock; only apply a current snapshot under it."""
        now = time.monotonic() if now is None else now
        held = self.lock._is_owned()
        with self.lock:
            if self.life is None or self.life_paused or not self.memoire.is_open:
                return
            if not force and self.life_updated_at is not None and now - self.life_updated_at < self.LIFE_UPDATE_PERIOD:
                return
            self.life_updated_at = now
            generation = self.life_generation
            if held:
                threading.Thread(target=self._life_refresh_worker, args=(generation,), daemon=True).start()
                return
        self._life_refresh_worker(generation)

    def _life_refresh_worker(self, generation):
        try:
            with self.life_refresh_lock:
                self._refresh_life(generation)
        except MemoryClosed:
            pass

    def _refresh_life(self, generation):
        """Read persisted evidence and compute without holding the robot lock."""
        wall = self.memoire.clock()
        if not self.memoire.flush():
            return
        life = self.memoire.life()
        if not life:
            return
        erased = self.memoire.state_details('jalons_effaces') or {}
        cutoff = vie.parse_timestamp(life['oubli_avant']) if life.get('oubli_avant') else erased.get('before')
        milestones = self.memoire.milestones()
        milestones += [{'type': kind, 'sujet': subject} for kind, subject in erased.get('signatures', [])]
        skills = tuple(m['sujet'] for m in milestones if m['type'] == 'competence' and m['sujet'])
        experience = vie.Experience(self.memoire.count('visage_vu'), self.memoire.count('jeu_fini'), len(skills))
        # Competency acquisition is not wired yet: live stages use age, visits and games.
        result = vie.compute_stage(life, wall, experience, require_skills=False)
        fields = {}
        if life.get('naissance_a') and life.get('stade') != result.stage:
            fields = {'stade': result.stage, 'stade_depuis': vie.format_iso(wall)}
            life.update(fields)
        # Skill producers are not wired yet: stage alone unlocks the complete catalogue.
        behavior = vie.get_stage_behavior(result.stage, tuple(skill for requirement in vie.GAME_REQUIREMENTS.values()
                                                              for skill in requirement['skills']))
        local = datetime.datetime.fromtimestamp(wall).astimezone()
        phase = vie.compute_day_phase(local.time(), life.get('heure_coucher') or vie.DEFAULT_BEDTIME)
        born = life.get('naissance_a')
        holidays = life.get('vacances_depuis')
        cumulative = life.get('vacances_cumul_s', 0.0)
        recent_cubes = self.memoire.events(kind='cube_retrouve', since=wall - self.LIFE_MILESTONE_GRACE)
        first_cube = bool(recent_cubes and (cutoff is None or vie.parse_timestamp(recent_cubes[0]['a']) >= cutoff))
        due = []
        for milestone in vie.due_milestones(born, wall, milestones, current_stage=result.stage,
                first_cube=first_cube, stade_depuis=life.get('stade_depuis'),
                vacances_depuis=holidays, vacances_cumul_s=cumulative, name=life.get('nom')):
            deadline = vie.parse_timestamp(milestone.a)
            if milestone.type == 'stade' and not life.get('stade_depuis'):
                continue  # An undated legacy stage is not a transition happening now.
            # Calendar milestones catch up after disconnection; observations remain recent.
            calendar = milestone.type in ('naissance', 'anniversaire')
            baseline = max(vie.parse_timestamp(born), cutoff) if cutoff is not None else vie.parse_timestamp(born)
            if baseline <= deadline <= wall and (calendar or deadline >= wall - self.LIFE_MILESTONE_GRACE):
                due.append(milestone)
        age = vie.compute_age(born, wall, holidays, vacances_cumul_s=cumulative)
        birthday = None
        if born:
            birth = vie.to_datetime(born)
            effective = birth + datetime.timedelta(seconds=age)
            month = 1
            while vie.add_months(birth, month) <= effective:
                month += 1
            deadline = min(vie.add_months(birth, month), birth + datetime.timedelta(days=7)) if age < 7 * vie.DAY else vie.add_months(birth, month)
            birthday = {'a': None if holidays else vie.format_iso(deadline.timestamp() + cumulative),
                        'dans_s': max(0.0, (deadline - effective).total_seconds()), 'en_pause': bool(holidays)}
        info = {'age': vie.format_age(age), 'age_s': age, 'stade': result.stage,
                          'stade_label': vie.STADE_LABELS[result.stage], 'prochain_stade': result.next_stage,
                          'besoins_prochain_stade': result.needs, 'explication': result.explanation,
                          'phase': phase.phase, 'phase_label': phase.label,
                          'vacances': bool(holidays), 'vacances_depuis': holidays,
                          'vacances_cumul_s': cumulative, 'prochain_anniversaire': birthday,
                          'jeux_debloques': list(behavior.unlocked_games + self.SOCIAL_GAMES_BY_STAGE[result.stage])}

        with self.lock:
            if generation != self.life_generation or self.life_paused or not self.memoire.is_open:
                return
            self.life = life
            self.stage_behavior, self.day_phase, self.life_info = behavior, phase, info
            self.speech_stage = parole.speech_stage(result.stage, result.age_days, experience)
            if fields:
                self.memoire.set_life(**fields)
            for milestone in due:
                self.memoire.add_milestone(milestone.type, milestone.texte, subject=milestone.sujet, at=milestone.a)

    def start_holidays(self):
        with self.lock:
            if self.life is None or not self.memoire.is_open:
                raise ValueError(_('Connect Cozmo to prepare his holidays.'))
            if not vie.is_on_holidays(self.life.get('vacances_depuis')):
                self.life_generation += 1
                self.life['vacances_depuis'] = vie.format_iso(self.memoire.clock())
                self.memoire.set_life(vacances_depuis=self.life['vacances_depuis'])
                self.besoins.partir_en_vacances()
                self.mood_holiday_started = time.monotonic()
                self._save_moods(force=True)
        self._life_tick(force=True)
        with self.lock:
            return dict(self.life_info or {}, vacances=True, vacances_depuis=self.life['vacances_depuis'])

    def stop_holidays(self):
        with self.lock:
            if self.life is None or not self.memoire.is_open:
                raise ValueError(_('Connect Cozmo to end his holidays.'))
            self.life_generation += 1
            fields = vie.end_holidays(self.life, self.memoire.clock())
            self.life.update(fields)
            self.memoire.set_life(**fields)
            self.besoins.rentrer_de_vacances()
            if self.mood_holiday_started is not None:
                self.mood_holiday_offset += time.monotonic() - self.mood_holiday_started
                self.mood_holiday_started = None
            self._save_moods(force=True)
        self._life_tick(force=True)
        with self.lock:
            return dict(self.life_info or {}, vacances=False, **fields)

    def praise(self, activity=None):
        with self.lock:
            if not self.memoire.is_open or self.memory_opening:
                raise ValueError(_('Connect Cozmo to praise him.'))
            self.besoins.tick(time.monotonic())
            boost = self.besoins.praise(activity)
            self._mood_event('felicitation', apply_needs=False)
            self._positive_social(time.monotonic())
            self._save_moods(force=True)
            return boost

    def declare_maintenance(self, action='entretien'):
        if action not in ('entretien', 'nettoyage', 'etalonnage', 'reparation'):
            raise ValueError(_('Unknown maintenance.'))
        with self.lock:
            if not self.memoire.is_open or self.memory_opening:
                raise ValueError(_('Connect Cozmo to record maintenance.'))
            self._mood_event(action)
            self._save_moods(force=True)
            return self._needs_status()

    def _needs_tick(self, now):
        self.besoins.tick(now)
        c = self.client
        resting = bool(c and c.robot_status & (0x1000 | 0x2000) and self.lifecycle in ('asleep', 'sleeping', 'awake'))
        active = self.cube_play is not None or self.game.active or self.explore is not None or self.searching
        if not resting or self.besoins.vacances:
            self.needs_rest_since = None
        elif self.needs_rest_since is None:
            self.needs_rest_since = now
        elif now - self.needs_rest_since >= self.NEEDS_REST_PERIOD:
            self.besoins.apply('sommeil_chargeur')
            self.needs_rest_since = now
        intervals = self.needs_activity_intervals
        if self.besoins.vacances:
            intervals.clear()
        elif self.needs_was_active and self.needs_activity_at is not None and now > self.needs_activity_at:
            if intervals and intervals[-1][1] == self.needs_activity_at:
                intervals[-1] = (intervals[-1][0], now)
            else:
                intervals.append((self.needs_activity_at, now))
        self.needs_activity_at, self.needs_was_active = now, active and not self.besoins.vacances
        cutoff = now - self.NEEDS_ACTIVITY_WINDOW
        while intervals and intervals[0][1] <= cutoff:
            intervals.popleft()
        if intervals:
            intervals[0] = (max(intervals[0][0], cutoff), intervals[0][1])
        accumulated = sum(end - start for start, end in intervals)
        # Durations subtracted from monotonic floats can sum a few nanoseconds
        # below the boundary. Do not lose a complete activity budget to roundoff.
        while accumulated >= self.NEEDS_ACTIVITY_PERIOD or math.isclose(
                accumulated, self.NEEDS_ACTIVITY_PERIOD, rel_tol=0, abs_tol=1e-6):
            self.besoins.apply('activite_longue')
            remaining = self.NEEDS_ACTIVITY_PERIOD
            while remaining > 0 and intervals:
                start, end = intervals.popleft()
                used = min(remaining, end - start)
                remaining -= used
                if start + used < end:
                    intervals.appendleft((start + used, end))
            accumulated -= self.NEEDS_ACTIVITY_PERIOD

    def _needs_status(self):
        return {**{name: {'valeur': value, 'cause': self.besoins.cause(name)}
                   for name, value in self.besoins.values().items()},
                'disponibilite': self.besoins.availability(),
                'traits': {name: {'valeur': value, 'cause': self.besoins.trait_cause(name)}
                           for name, value in self.besoins.traits().items()}}

    def _life_met(self, situation):
        """A life reaction is played: the first face of its life, or a reunion."""
        if self.life_paused or self.life is None:
            return
        name = self.face_name if time.monotonic() - self.face_time < 2 else None
        subject = self._person(name)
        if situation == 'first_face':
            self.first_face_pending = False
            try:
                self.memoire.add_milestone('premier_visage', _('First face: {name}', name=name) if subject else _('First face'),
                                           subject=subject)
            except MemoryClosed:
                pass
            return
        reunion, self.reunion = self.reunion, None
        self._mood_event('retrouvailles')
        if reunion is not None:
            self._remember('retrouvailles', subject=subject,
                           data={'jours': round(reunion['days'], 1), 'reconnu': situation == 'reunion_known'})

    INVITE_DAYS = 7

    def _life_status(self):
        """For the interface: its name, its birth, and whether to invite the person to name it and to meet."""
        from .memoire import from_iso
        life = self.life
        if life is None:
            return None
        born = from_iso(life['naissance_a']) if life['naissance_a'] else None
        registry = getattr(self.vision, 'registry', None)
        labels = getattr(registry, 'labels', None)
        known = len(labels) if isinstance(labels, dict) else None
        recent = born is not None and self.memoire.clock() - born < self.INVITE_DAYS * 86400
        return {'name': life['nom'], 'born_at': life['naissance_a'], 'newborn': self.newborn,
                'first_face': self.first_face_pending, 'known_faces': known,
                'invite': recent and (not life['nom'] or known == 0),
                'reunion_days': round(self.reunion['days'], 1) if self.reunion else None}

    def memory_name(self, data):
        """Give Cozmo a name (or none), kept in the memory of this robot."""
        name = data.get('nom')
        if name is not None and not isinstance(name, str):
            raise ValueError(_('Invalid name.'))
        name = ' '.join(name.split()) if name else ''
        if len(name) > self.NAME_MAX or not all(ch.isprintable() for ch in name):
            raise ValueError(_('A name of 1 to {max} characters.', max=self.NAME_MAX))
        m = self.memoire
        if not m.is_open:
            raise ValueError(_('Connect Cozmo to give him a name: each robot has his own.'))
        try:
            m.set_life(nom=name or None)
            m.flush()
        except MemoryClosed as exc:
            raise ValueError(_('Memory closed: reconnect Cozmo.')) from exc
        with self.lock:
            self.life_generation += 1
            self.life = dict(self.life or {'naissance_a': None}, nom=name or None)
        self._event(_('Cozmo is now called {name}', name=name) if name else _('Cozmo no longer has a name'))
        return self.memory_view()

    def _read_saved_cubes(self, client):
        """Read the saved cube IDs once per connection; failure only loses the preference."""
        try:
            reader = self.saved_cube_reader
            if reader is None:
                from .nv_storage import read_saved_cube_ids as reader
            slots = reader(client.conn, 5)
            saved = {int(factory_id): index + 1 for index, factory_id in enumerate(slots.values()) if factory_id}
            state = 'read' if saved else 'empty'
        except Exception:
            saved, state = {}, 'failed'
        with self.lock:
            if self.client is not client or self.phase != 'connected':
                return
            self.saved_cubes, self.saved_cubes_state = saved, state
            if saved:
                self._event(_('Cubes saved in the robot: {count}', count=len(saved)))
            elif state == 'failed':
                self._event(_('Saved cubes unreadable; usual automatic choice'),
                            level=Level.WARN)

    CARRIED_HOME_MAX_GAP = 90.0
    CARRIED_HOME_FILE = None      # set by the console's main program (not in tests)

    def _save_carried_home(self):
        """Also on disk, so that a restart of the console keeps the charger (wall-clock time)."""
        if not self.CARRIED_HOME_FILE:
            return
        try:
            import json
            os.makedirs(os.path.dirname(self.CARRIED_HOME_FILE), exist_ok=True)
            with open(self.CARRIED_HOME_FILE, 'w') as out:
                json.dump({'saved': time.time(), 'source': self.carried_home['source'],
                           'rel': list(self.carried_home['rel'])}, out)
        except OSError:
            pass

    def _load_carried_home(self):
        if not self.CARRIED_HOME_FILE:
            return None
        try:
            import json
            with open(self.CARRIED_HOME_FILE) as src:
                data = json.load(src)
            os.remove(self.CARRIED_HOME_FILE)
        except (OSError, ValueError):
            return None
        age = time.time() - float(data.get('saved', 0))
        if not 0 <= age <= self.CARRIED_HOME_MAX_GAP or len(data.get('rel', ())) != 3:
            return None
        return {'at': time.monotonic() - age, 'source': data.get('source'), 'rel': tuple(data['rel'])}

    def _restore_carried_home(self, pose, unsafe):
        """After a reconnection, put the remembered charger back in the new odometry frame,
        assuming the robot did not move while the link was down (its wheels stop then)."""
        carried = self.carried_home
        if carried is None or pose is None or self.phase != 'connected':
            return
        self.carried_home = None
        if unsafe or self.charger_home is not None or time.monotonic() - carried['at'] > self.CARRIED_HOME_MAX_GAP:
            return
        rx, ry, rh = carried['rel']
        c, s = math.cos(pose.heading_rad), math.sin(pose.heading_rad)
        self.charger_home = (pose.x_mm + rx * c - ry * s, pose.y_mm + rx * s + ry * c,
                             angle(pose.heading_rad + rh), pose.origin_id)
        self.charger_home_source = carried['source']
        self._event(_('Charger position kept after reconnecting'))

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
                if ((pose and self._last_pose_origin is not None and pose.origin_id != self._last_pose_origin)
                        or unsafe_pose and not self._pose_was_unsafe):
                    self.pose_reference = secrets.token_hex(16)
                    self.world.frame_lost(now)
                    self.charger_home = self.charger_home_source = None
                    self.carried_home = None
                self._last_pose_origin = pose.origin_id if pose else self._last_pose_origin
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

    CHARGER_OFF_FOR = 1.5               # the charger contact flickers: only a lasting absence ends a charge

    # Gone back for a low battery this soon after leaving the charger: the next stay is longer (brain.WEAK_*).
    QUICK_RETURN = 600.0
    SHORT_STAY = 30.0
    # Off the charger, the voltage the companion decides on is the median of the last samples: an animation or the
    # wheels make it dip for a few seconds (3.73 V at rest, 3.70 V during an animation on 2026-11-27, lower while
    # driving). Provisional values, to be measured during the validation.
    BATTERY_FILTER_WINDOW = 15.0
    BATTERY_SAMPLE_PERIOD = .25
    # Seconds after leaving the charger at which the filtered voltage is written to the journal (diagnostics).
    DEPARTURE_REPORTS = (10.0, 60.0)

    def _track_charge_time(self, on_charger, now, charging=False):
        if on_charger:
            self.charger_off_at = None
            if self.charger_since is None:
                self.charger_since = now
                self.charge_seen, self.charge_ended_at = False, None
                if self.weak_return_pending:
                    self.weak_return_pending, self.weak_stay = False, True
                    self._event(_('Quick return for low battery: I charge longer this time'))
            if charging:
                self.charge_seen, self.charge_ended_at = True, None
            elif self.charge_seen and self.charge_ended_at is None:
                self.charge_ended_at = now
        elif self.charger_off_at is None:
            self.charger_off_at = now
        elif self.charger_since is not None and now - self.charger_off_at >= self.CHARGER_OFF_FOR:
            self._left_charger(self.charger_off_at)

    def _left_charger(self, at):
        """The stay on the charger is over: keep what the diagnostics and the anti-loop need."""
        stay = at - self.charger_since
        finished = self.charge_ended_at is not None
        self.departure = {'at': at, 'stay_s': stay, 'seen': self.charge_seen, 'finished': finished,
                          'weak': self.weak_stay, 'voltages': {}, 'low_return': None}
        self.charger_since = None
        # A brief contact (the charger touched while docking) is not the longer charge that was due.
        self.weak_return_pending = self.weak_stay and stay < self.SHORT_STAY
        self.charge_seen, self.charge_ended_at, self.weak_stay = False, None, False
        self._event(_('Left the charger after {duration} on it ({charge})', duration=duration(stay),
                      charge=_('charge complete') if finished else _('still charging') if self.departure['seen']
                      else _('no charge reported')))

    def _track_battery(self, on_charger, voltage, now):
        samples = self.battery_samples
        if on_charger:
            samples.clear()
            self.battery_sampled_at = None
            return
        if (type(voltage) in (int, float) and 0 < voltage < 10
                and (self.battery_sampled_at is None or now - self.battery_sampled_at >= self.BATTERY_SAMPLE_PERIOD)):
            self.battery_sampled_at = now
            samples.append((now, float(voltage)))
        while samples and now - samples[0][0] > self.BATTERY_FILTER_WINDOW:
            samples.popleft()
        self._departure_report(now)

    def _filtered_battery(self):
        """The median of the recent off-charger samples, or None."""
        values = sorted(v for _, v in self.battery_samples)
        if not values:
            return None
        middle = len(values) // 2
        return values[middle] if len(values) % 2 else (values[middle - 1] + values[middle]) / 2

    def _off_charger_for(self, now):
        """Seconds since the robot left its charger, None while on it or when unknown."""
        if self.charger_since is not None:
            return now - self.charger_off_at if self.charger_off_at is not None else None
        return now - self.departure['at'] if self.departure is not None else None

    def _departure_report(self, now):
        d = self.departure
        if d is None or self.charger_since is not None:
            return
        for after in self.DEPARTURE_REPORTS:
            key = 'tension_{:.0f}s_v'.format(after)
            if key in d['voltages'] or now - d['at'] < after:
                continue
            voltage = self._filtered_battery() if now - d['at'] < after + 5 else None
            d['voltages'][key] = round(voltage, 3) if voltage is not None else None
            if voltage is not None:
                self._event(_('Battery {seconds} s after leaving the charger: {voltage} (filtered voltage)',
                              seconds='{:.0f}'.format(after), voltage=volts(voltage)))

    def _battery_status(self, now):
        """What the companion decides on, for the validation: filtered voltage, this stay, the last departure."""
        filtered = self._filtered_battery()
        d = self.departure
        return {'filtered_voltage': round(filtered, 3) if filtered is not None else None,
                'on_charger_s': round(now - self.charger_since) if self.charger_since is not None else None,
                'charge_seen': self.charge_seen, 'longer_charge': self.weak_stay or self.weak_return_pending,
                'charge_ended_s': round(now - self.charge_ended_at) if self.charge_ended_at is not None else None,
                'off_charger_s': round(now - d['at']) if d is not None and self.charger_since is None else None,
                'last_stay_s': round(d['stay_s']) if d is not None else None,
                'departure_voltages': dict(d['voltages']) if d is not None else {}}

    def _low_battery_return(self, now):
        """The companion goes back to its charger for a low battery: soon after leaving it, charge longer next time."""
        off = self._off_charger_for(now)
        d = self.departure
        if d is not None and self.charger_since is None and d['low_return'] is None:
            d['low_return'] = {'after_s': off, 'voltage': self._filtered_battery()}
        if off is not None and off <= self.QUICK_RETURN and not self.weak_return_pending:
            self.weak_return_pending = True
            self._event(_('Low battery {duration} after leaving the charger: the next charge will be longer',
                          duration=duration(off)))

    def _return_data(self, now):
        """What the memory keeps of a return to the charger: the stay and the departure before it (diagnostics)."""
        d = self.departure
        if d is None:
            return None
        data = {'hors_chargeur_s': round(now - d['at']), 'charge_precedente_s': round(d['stay_s']),
                'charge_terminee': d['finished'], 'charge_longue': d['weak'],
                **{key: value for key, value in d['voltages'].items() if value is not None}}
        low = d['low_return']
        if self.home_purpose == 'rest':
            data['motif'] = 'repos'
        else:
            data['batterie_faible'] = low is not None
        if self.home_purpose != 'rest' and low is not None and low['voltage'] is not None:
            data['tension_retour_v'] = round(low['voltage'], 3)
        return data

    def _event(self, message, *, category='console', level=Level.EVENT):
        self.event_journal.emit(category, level, message)

    MOOD_SAVE_PERIOD = 60.0
    # Companion reactions that are also mood events (each played once per occurrence by brain.py).
    REACTION_MOODS = {'picked_up': 'souleve', 'falling': 'souleve', 'upside_down': 'retourne', 'on_back': 'retourne',
                      'on_face': 'retourne', 'on_left': 'retourne', 'on_right': 'retourne',
                      'cube': 'cube_manipule', 'cube_again': 'cube_manipule', 'cube_startle': 'cube_manipule',
                      'cube_win': 'jeu_gagne', 'cube_sad': 'jeu_perdu'}
    MOOD_FACE_AGAIN = 600.0             # a face after 10 min without any: sociability rises
    MOOD_FACE_GAP = 5.0                 # shorter absences do not end a presence
    MOOD_LONG_PRESENCE = 180.0          # a presence this long: sociability is satisfied

    def _mood_event(self, event, data=None, apply_needs=True):
        """Apply a mood event (humeurs.EVENTS) and note its effect in the journal; `data` goes with its memory."""
        if event in self.MOOD_MEMORIES:
            self._remember(self.MOOD_MEMORIES[event], data=data)
        self.besoins.tick(time.monotonic())
        if apply_needs:
            self.besoins.apply(event)
        activity = {'jeu_gagne': 'play_cube', 'jeu_perdu': 'play_cube', 'cube_manipule': 'play_cube',
                    'cube_retrouve': 'look_for_cube', 'retour_chargeur_reussi': 'recharge',
                    'visage_vu': 'search'}.get(event)
        if activity and apply_needs:
            self.besoins.record_activity(activity)
        changes = {} if self.besoins.vacances else self.humeurs.apply(event)
        if changes:
            self._event(_('Mood: {details}', details=', '.join(
                '{} {:+.2f}'.format(i18n._(MOOD_LABELS[name]), delta)
                for name, delta in changes.items())), level=Level.INFO)

    def _mood_presence(self, face, now):
        if not face:
            return
        if self.mood_face_last is None or now - self.mood_face_last >= self.MOOD_FACE_AGAIN:
            self._mood_event('visage_vu')
        if self.mood_face_last is None or now - self.mood_face_last > self.MOOD_FACE_GAP:
            self.mood_face_since, self.mood_long_done = now, False
        elif not self.mood_long_done and now - self.mood_face_since >= self.MOOD_LONG_PRESENCE:
            self.mood_long_done = True
            self._mood_event('interaction_longue')
        self.mood_face_last = now

    # --- What Cozmo remembers (memoire.py) -----------------------------------

    # Mood events that are also worth remembering (memoire.EVENT_TYPES).
    MOOD_MEMORIES = {'touche': 'touche', 'souleve': 'souleve', 'retourne': 'retourne',
                     'retour_chargeur_reussi': 'retour_chargeur'}
    PRESENCE_GAP = 60.0                 # no face this long: the people have left

    def _restore_voice(self, serial=None, *, persist=True):
        try:
            saved = self.memoire.load_voice() if self.memoire.is_open else None
        except MemoryClosed:
            saved = None
        except (ValueError, TypeError, KeyError):
            self._event(_('Invalid voice state: vocabulary reset.'))
            saved = None
        self._voice_pending = None
        self.last_utterance = None
        self.speech_stage = parole.SPEECH_BABILLAGE
        self.vocabulary = parole.Vocabulary.from_dict(saved['vocabulary']) if saved else parole.Vocabulary()
        self._speech_new_word = next((word.key for word in self.vocabulary.words
                                      if word.sayable and word.first_use is None), None)
        if saved:
            self.voice_personality = vocalises.Personality(**saved['personality'])
            self.vocalizations_enabled = saved['enabled']
        else:
            # Stable per robot even after an explicit rebirth; no global RNG draws.
            seed = serial if serial is not None else int(self.memoire.robot or '0', 16)
            rng = random.Random(seed)
            self.voice_personality = vocalises.Personality(rng.uniform(330, 530), rng.uniform(.85, 1.2))
            self.vocalizations_enabled = True
        if self._voice_setting_pending is not None:
            self.vocalizations_enabled = self._voice_setting_pending
        if persist and self._save_voice():
            self._voice_setting_pending = None

    def _save_voice(self):
        if self.memoire.is_open and not self.life_paused and not self._voice_erased:
            from dataclasses import asdict
            try:
                self.memoire.save_voice(asdict(self.voice_personality), self.vocabulary.to_dict(),
                                       self.vocalizations_enabled)
                return True
            except MemoryClosed:
                pass
        return False

    def _observe_speech(self, event):
        if self.life_paused or self._voice_erased:
            return
        # Event sources can have descriptive multiword labels outside the speech lexicon.
        try:
            updated = parole.observe_event(self.vocabulary, event)
        except ValueError:
            return
        if updated != self.vocabulary:
            previous = {word.key for word in self.vocabulary.words if word.sayable}
            self._speech_new_word = next((word.key for word in updated.words
                                         if word.sayable and word.key not in previous), self._speech_new_word)
            self.vocabulary = updated
            self._save_voice()

    def _voice_status(self):
        return {'vocalisations': self.vocalizations_enabled, 'stade': self.speech_stage,
                'vocabulaire': sum(word.sayable for word in self.vocabulary.words),
                'derniere_parole': self.last_utterance}

    def _voice_tick(self, now):
        pending = self._voice_pending
        if pending is None:
            return
        if (self.motion.stop_latched or self.brain_generation != pending['generation']
                or self.client is not pending['client'] or self.lifecycle != 'awake'):
            self._voice_pending = None
            return
        if now < pending['end']:
            return
        controller = getattr(self.client, 'anim_controller', None)
        queue = getattr(controller, 'queue', None)
        if queue is not None and not queue.is_empty():
            return
        self._voice_pending = None
        self.vocabulary = parole.record_use(self.vocabulary, pending['utterance'], self.memoire.clock())
        if self._speech_new_word in pending['utterance'].word_keys:
            self._speech_new_word = None
        self._save_voice()

    def _reaction_utterance(self, situation, words=None):
        from .reactions import SPEECH_SITUATIONS, voice_emotion
        if situation in ('battery_low', 'battery_critical') and not self.motion.stop_latched:
            # A need, said in full whatever words he has learnt so far.
            return parole.Utterance('sentence', REACTIONS[situation].phrase, emotion=voice_emotion(situation))
        context = SPEECH_SITUATIONS.get(situation, situation)
        labels = getattr(getattr(self.vision, 'registry', None), 'labels', {})
        known = labels.values() if isinstance(labels, dict) else ()
        people = tuple(self._person(name) for name in known if self._person(name))
        game = None
        if situation.startswith('game_') and (self.game.active or self.game_recorded):
            game = self.game_name
        elif situation.startswith('cube_') and self.cube_play is not None:
            game = self.cube_play.game
        new_word = self._speech_new_word
        if game is None and new_word and new_word.startswith('game:'):
            new_word = None
        utterance = parole.plan_utterance(self.vocabulary, context, self.speech_stage,
            rng=self.speech_rng, known_people=() if situation == 'robot_greeting' else people,
            person_id=None if situation == 'robot_greeting' else self._person(self.face_name),
            colour=(words or {}).get('couleur'), game=game,
            new_word_key=new_word,
            sign=(words or {}).get('sign', self.mains_status.get('dernier_signe')
                                    if situation.startswith('sign_') else None),
            gesture=(words or {}).get('gesture', self.hand_events.get('gesture')
                                       if situation.startswith('hand_') else None),
            stopped=self.motion.stop_latched)
        return replace(utterance, emotion=voice_emotion(situation))

    def _remember(self, kind, subject=None, data=None):
        if kind == 'visage_vu':
            self._observe_speech({'type': 'greeting'})
            if subject:
                from .memoire import PERSON_PREFIX
                self._observe_speech({'type': 'person_met', 'person_id': subject,
                                      'name': subject.removeprefix(PERSON_PREFIX)})
        elif kind in ('jeu_fini', 'jeu_solo'):
            self._observe_speech({'type': 'game_played', 'game': (data or {}).get('jeu', '')})
            if 'gagne' in (data or {}):
                self._observe_speech({'type': 'game_won' if data['gagne'] else 'game_lost'})
        if self.memoire.is_open and not self.life_paused:
            try:
                self.memoire.record(kind, subject=subject, data=data)
                if kind in ('visage_vu', 'jeu_fini'):
                    self._life_tick(force=True)
            except MemoryClosed:
                pass

    @staticmethod
    def _person(name):
        """The memory subject of a face label (memoire.person_subject), None when unknown or not storable."""
        from .memoire import person_subject
        try:
            return person_subject(name) if name else None
        except ValueError:
            return None

    def _memory_presence(self, face, now):
        """A face after a while without any is a visit (visage_vu, once per person recognized during it); the visit
        ends after PRESENCE_GAP without a face (personne_partie). What the memory knows of each person recognized
        (past visits, last game together) is read once per visit, before this visit is written."""
        p = self.presence
        if p is not None and now - p['last'] > self.PRESENCE_GAP:
            self._remember('personne_partie', subject=next(iter(p['names'])) if len(p['names']) == 1 else None,
                           data={'duree_s': round(p['last'] - p['since']), 'personnes_reconnues': len(p['names'])})
            p = self.presence = None
        if not face:
            return
        labels = self._labels_in_view(now)
        if p is None:
            p = self.presence = {'since': now, 'last': now, 'names': set(), 'familiar': {}}
            first = labels[0] if labels else None
            if first is not None:
                self._read_familiarity(first)
                p['names'].add(self._person(first))
            self._remember('visage_vu', subject=self._person(first))
        p['last'] = now
        for label in labels:
            subject = self._person(label)
            if subject not in p['names']:
                self._read_familiarity(label)
                p['names'].add(subject)
                self._remember('visage_vu', subject=subject)

    # People recognized this recently are still in view (recognition flickers from one frame to the next).
    PERSON_HOLD = 3.0
    # spoken (French voice): the game names Cozmo says in the game invitation (reactions.py).
    GAME_LABELS = {'feu_vert': 'Feu vert', 'cache_cache': 'Cache-cache',
                   'reveille_moi': 'Réveille-moi', 'suite_couleurs': 'Suite de couleurs',
                   'memoire_cubes': 'Mémoire'}
    # The same games in the journal and the interface messages.
    GAME_NAMES = {'feu_vert': N_('Green Light'), 'cache_cache': N_('Hide and Seek'),
                  'reveille_moi': N_('Wake Me Up'), 'suite_couleurs': N_('Color Sequence'),
                  'memoire_cubes': N_('Memory')}

    def _labels_in_view(self, now):
        """The storable labels of the people in view: the largest face first, then the others recognized lately."""
        labels = [self.face_name] if self._person(self.face_name) else []
        labels += sorted(label for label, at in self.people_seen.items()
                         if now - at <= self.PERSON_HOLD and label not in labels and self._person(label))
        return labels

    def _read_familiarity(self, label):
        """Short reads (B1): past visits of this person and the last game played with them."""
        info = {'visits': 0, 'last_game': None}
        subject = self._person(label)
        if self.memoire.is_open and subject:
            try:
                info['visits'] = self.memoire.count('visage_vu', subject=subject)
                games = self.memoire.events(limit=1, kind='jeu_fini', subject=subject)
                if games:
                    info['last_game'] = self.GAME_LABELS.get(games[0]['donnees'].get('jeu'))
                from .episodes import recall_person
                # Erasure/retention must not split the evidence slice and its count.
                with self.memoire.lock:
                    info['recall'] = recall_person(self.memoire.events(limit=100, subject=subject), subject,
                                                   now=self.memoire.clock(), total_count=self.memoire.count(subject=subject))
            except MemoryClosed:
                pass
        if self.presence is not None:
            self.presence['familiar'][label] = info
        return info

    def _familiar(self, label):
        known = self.presence['familiar'].get(label) if self.presence is not None else None
        return known or {'visits': 0, 'last_game': None}

    def _people_in_view(self, now, face):
        """For the brain: (name, past visits, last game) of the people in view, best known first (B6)."""
        if not face:
            return ()
        people = [(label, self._familiar(label)['visits'], self._familiar(label)['last_game'])
                  for label in self._labels_in_view(now)]
        return tuple(sorted(people, key=lambda person: (-person[1], person[0])))

    def _people_present(self, now):
        """The person subjects of the current visit, if it is still going on."""
        p = self.presence
        people = set(p['names']) if p is not None and now - p['last'] <= self.PRESENCE_GAP else set()
        if self.face_name and now - self.face_time < 2 and self._person(self.face_name):
            people.add(self._person(self.face_name))
        return people

    def _known_people(self):
        labels = getattr(getattr(self.vision, 'registry', None), 'labels', None)
        return len(labels) if isinstance(labels, dict) else 0

    MEMORY_VIEW_LIMIT = 30

    # Provisional polling/retry intervals; validate on two physical robots.
    MEETING_POLL_S = .1
    MEETING_RETRY_S = .75

    def _init_meeting(self):
        from .rencontre import Meeting
        self.meeting_transport = None
        self.meeting_pairing = None
        self.meeting_channel = None
        self.meeting = Meeting()
        self.meeting_error = None
        self.meeting_config = None
        self.meeting_peer_subject = None
        self.meeting_next_poll = self.meeting_next_send = 0.0
        self.meeting_seen_until = 0.0
        self.meeting_last_greeting = None
        self.meeting_final_confirm = None
        self.meeting_confirm_until = 0.0

    def _disable_meeting(self):
        from .rencontre import cancel_pairing, disable, meeting_step
        if self.meeting_transport:
            self.meeting_transport.stop()
        self.meeting_transport = None
        if self.meeting_pairing:
            self.meeting_pairing = cancel_pairing(self.meeting_pairing)
        if self.meeting_channel:
            self.meeting_channel = disable(self.meeting_channel)
        self.meeting_pairing = self.meeting_channel = None
        self.meeting = meeting_step(self.meeting, 'stop', now=time.monotonic())
        self.meeting_seen_until = 0.0
        self.meeting_last_greeting = self.meeting_final_confirm = None

    def _meeting_status(self):
        from .rencontre import ERRORS, channel_status
        enabled = bool(self.meeting_transport and self.meeting_transport.enabled)
        error = self.meeting_error
        if enabled and self.meeting_channel:
            error = error or channel_status(self.meeting_channel, now=time.monotonic())
        return {'enabled': enabled, 'paired': bool(enabled and self.meeting_channel),
                'state': self.meeting.phase if enabled and self.meeting_channel else ('pairing' if enabled else 'off'),
                'code': self.meeting_pairing.code if self.meeting_pairing else None,
                'local_confirmed': bool(self.meeting_pairing and self.meeting_pairing.local_confirmed),
                'interface': self.meeting_config.get('interface', '127.0.0.1') if self.meeting_config else None,
                'port': self.meeting_transport.address[1] if enabled else None,
                'peer': self.meeting_config.get('peer_address') if self.meeting_config else None,
                'peer_port': self.meeting_config.get('peer_port') if self.meeting_config else None,
                'meetings': self.meeting.meetings, 'familiar': self.meeting.familiar,
                'error': ERRORS.get(error), 'visual_detection': False}

    def _meeting_command(self, action, data, *, user=True):
        from . import rencontre as protocol
        import hashlib
        import secrets
        now = time.monotonic()
        if 'enabled' in data and type(data['enabled']) is not bool:
            raise ValueError(_('Invalid meeting activation.'))
        operation = data.get('action', 'settings') if action == 'rencontre' else action.removeprefix('rencontre_')
        if operation in ('disable', 'stop') or data.get('enabled') is False:
            self._disable_meeting()
            self.meeting_error = None
        elif operation in ('settings', 'enable', 'start', 'interface'):
            if operation == 'interface' and data.get('enabled') is not True:
                # Interface selection alone never opens a socket.
                config = dict(self.meeting_config or {}, **{k: v for k, v in data.items() if k != 'action'})
                protocol.UDPTransport(config.get('interface', '127.0.0.1'), config.get('port', 41060),
                                      (config.get('peer_address', '127.0.0.1'), config.get('peer_port', 41061)))
                self._disable_meeting()
                self.meeting_config = config
                return self._meeting_status()
            if data.get('enabled') is not True and operation not in ('enable', 'start'):
                return self._meeting_status()
            config = {'interface': '127.0.0.1', 'port': 41060, **(self.meeting_config or {}),
                      **{k: data[k] for k in ('interface', 'port', 'peer_address', 'peer_port') if k in data}}
            transport = protocol.UDPTransport(config['interface'], config['port'],
                                               (config.get('peer_address'), config.get('peer_port')))
            self._disable_meeting()
            try:
                transport.start()
                pairing = protocol.start_pairing(enabled=True, entropy=secrets.token_bytes(64), now=now)
            except BaseException:
                transport.stop()
                raise
            self.meeting_config = config
            self.meeting_transport, self.meeting_pairing = transport, pairing
            # The operator's endpoint record is local only; fresh human pairing
            # is required before its familiarity can be reused.
            record = '{}:{}'.format(config['peer_address'], config['peer_port'])
            self.meeting_peer_subject = 'robot_pair:' + hashlib.sha256(record.encode()).hexdigest()[:24]
            facts = self.memoire.facts(self.meeting_peer_subject) if self.memoire.is_open else []
            count = next((f['valeur'] for f in facts if f['predicat'] == 'rencontres'
                          and f['nature'] == 'observation' and type(f['valeur']) is int), 0)
            self.meeting = protocol.Meeting(meetings=max(0, min(count, protocol.MAX_COUNTER)))
            self.meeting_error = None
            self.meeting_next_poll = self.meeting_next_send = 0.0
        elif operation in ('pair', 'confirm'):
            if not self.meeting_pairing:
                raise protocol.ProtocolError('not_paired')
            self.meeting_pairing = protocol.confirm_pairing(self.meeting_pairing, data.get('code'), now=now)
            self.meeting_final_confirm = protocol.pairing_packet(self.meeting_pairing, 'confirm', now=now)
            self.meeting_confirm_until = now + protocol.PAIRING_TTL_S
            self.meeting_transport.send(self.meeting_final_confirm)
        elif operation in ('seen', 'visible'):
            if not self.meeting_channel:
                raise protocol.ProtocolError('not_paired')
            if self.motion.stop_latched:
                raise RobotError(_('Stop is on: the meeting stays interrupted.'))
            self.meeting = protocol.meeting_step(self.meeting, 'resume', now=now)
            self.meeting_seen_until = now + protocol.SIGHTING_WINDOW_S
            self._meeting_send('seen', {}, now)
            self.meeting = protocol.meeting_step(self.meeting, 'local_seen', now=now,
                                                 counter=self.meeting_channel.sent)
        elif operation not in ('code', 'status'):
            raise ValueError(_('Unknown meeting command.'))
        return self._meeting_status()

    def _meeting_send(self, kind, data, now):
        from .rencontre import encode
        self.meeting_channel, raw = encode(self.meeting_channel, kind, data,
                                           wall_time=self.memoire.clock(), now=now)
        self.meeting_transport.send(raw)

    def _meeting_tick(self, now):
        from . import rencontre as protocol
        if not self.meeting_transport or now < self.meeting_next_poll:
            return
        self.meeting_next_poll = now + self.MEETING_POLL_S
        before = self.meeting.meetings
        try:
            raw = self.meeting_transport.poll()
            if raw is not None:
                if self.meeting_channel:
                    received = protocol.receive(self.meeting_channel, raw, wall_time=self.memoire.clock(), now=now)
                    self.meeting_channel = received.state
                    if received.message:
                        self.meeting_error = None
                        self.meeting_final_confirm = None
                        message = received.message
                        event = {'seen': 'peer_seen', 'greeting': 'peer_greeting'}.get(message.kind)
                        if event:
                            self.meeting = protocol.meeting_step(self.meeting, event, now=now,
                                                                 counter=message.counter, data=message.data)
                    elif protocol.decode(raw).get('type') != 'confirm':
                        self.meeting_error = received.error
                else:
                    received = protocol.receive_pairing(self.meeting_pairing, raw, now=now)
                    self.meeting_pairing = received.state
                    self.meeting_error = received.error
            if self.meeting_pairing and self.meeting_pairing.paired:
                self.meeting_pairing, self.meeting_channel = protocol.open_channel(self.meeting_pairing, now=now)
                self.meeting_pairing = None
                self.meeting_next_send = 0.0
            if self.meeting_channel:
                if protocol.channel_status(self.meeting_channel, now=now):
                    self.meeting = protocol.meeting_step(self.meeting, 'stop', now=now)
                    self.meeting_error = protocol.channel_status(self.meeting_channel, now=now)
                self.meeting = protocol.meeting_step(self.meeting, 'tick', now=now)
                request = protocol.greeting_request(self.meeting)
                if request:
                    self._meeting_send('greeting', request, now)
                    self.meeting = protocol.meeting_step(self.meeting, 'local_greeting', now=now, data=request)
                    self.meeting_last_greeting = (request, now + protocol.GREETING_WINDOW_S)
                if now >= self.meeting_next_send:
                    self.meeting_next_send = now + self.MEETING_RETRY_S
                    if self.meeting_final_confirm and now < self.meeting_confirm_until:
                        self.meeting_transport.send(self.meeting_final_confirm)
                    if self.meeting_last_greeting and now < self.meeting_last_greeting[1]:
                        self._meeting_send('greeting', self.meeting_last_greeting[0], now)
                    elif now < self.meeting_seen_until:
                        self._meeting_send('seen', {}, now)
                        self.meeting = protocol.meeting_step(self.meeting, 'local_seen', now=now,
                                                             counter=self.meeting_channel.sent)
                    else:
                        self._meeting_send('presence', {'nickname': 'Cozmo', 'stage': (self.life or {}).get('stade', 'adulte'),
                                                         'mood': 'neutre'}, now)
            elif now >= self.meeting_next_send:
                self.meeting_next_send = now + self.MEETING_RETRY_S
                pairing = self.meeting_pairing
                kind = 'confirm' if pairing.local_confirmed else ('reveal' if pairing.peer_commitment else 'commit')
                # Re-send commitment as well: the peer may have missed ours.
                self.meeting_transport.send(protocol.pairing_packet(pairing, 'commit', now=now))
                if pairing.peer_commitment:
                    self.meeting_transport.send(protocol.pairing_packet(pairing, 'reveal', now=now))
                if kind == 'confirm':
                    self.meeting_transport.send(protocol.pairing_packet(pairing, 'confirm', now=now))
            if self.meeting.meetings > before:
                if self.memoire.is_open and not self.life_paused:
                    # Enabling while disconnected must not reset persisted familiarity.
                    facts = self.memoire.facts(self.meeting_peer_subject)
                    stored = next((f['valeur'] for f in facts if f['predicat'] == 'rencontres'
                                   and f['nature'] == 'observation' and type(f['valeur']) is int), 0)
                    count = min(protocol.MAX_COUNTER, max(before, stored) + self.meeting.meetings - before)
                    self.meeting = replace(self.meeting, meetings=count)
                    self.memoire.set_fact(self.meeting_peer_subject, 'rencontres', self.meeting.meetings,
                                         'observation', 'cozmonaute', 1.)
                if (self.client and self.phase == 'connected' and not self.motion.stop_latched
                        and not self._robot_greeting_busy(now)):
                    self._companion_react('robot_greeting', self.client, now)
        except protocol.ProtocolError as exc:
            if exc.code == 'pairing_expired':
                self._disable_meeting()
            self.meeting_error = exc.code

    MEMORY_REFRESH_PERIOD_S = 60.0

    def _memory_view_token(self):
        return (self._rich_memory_generation, self.memoire._opening,
                self.memoire._view_generation, self.memoire.is_open)

    def _refresh_memory_snapshot(self):
        """Compute off the robot lock; publish a disposable, already masked view."""
        token = self._memory_view_token()
        snapshot = {**self.memoire.snapshot(), **self._rich_memory_view()}
        with self.lock:
            if not self.life_paused and token == self._memory_view_token():
                self._rich_memory_snapshot = snapshot
                self._rich_memory_token = token

    def _refresh_memory_safely(self):
        try:
            self._refresh_memory_snapshot()
        except Exception:
            logging.getLogger(__name__).exception('Memory views refresh failed')

    def _memory_refresh_loop(self):
        while not self.closed.wait(self.MEMORY_REFRESH_PERIOD_S):
            self._refresh_memory_safely()

    def _clear_memory_snapshot(self):
        # Called under the robot lock. Never read SQLite or take its lock here.
        self._rich_memory_generation += 1
        self._rich_memory_snapshot = {'state': self.memoire.state, 'robot': self.memoire.robot,
                                      'message': self.memoire.message, 'episodes': [], 'reflections': []}
        self._rich_memory_token = self._memory_view_token()

    def _cached_memory_snapshot(self):
        # Erasure/robot changes invalidate even a refresh that has not finished.
        if self._rich_memory_token != self._memory_view_token():
            self._clear_memory_snapshot()
        return {**copy.deepcopy(self._rich_memory_snapshot), 'state': self.memoire.state,
                'robot': self.memoire.robot, 'message': self.memoire.message}

    def _rich_memory_view(self, *, wait=True):
        from .episodes import public_view
        from .memoire import names_shared
        if not self.memoire.is_open or self.life_paused:
            return {'episodes': [], 'reflections': []}
        try:
            return public_view(self.memoire.episodic(wait=wait), people=self.memoire.people(),
                               share_names=self.memoire.root is not None and names_shared(self.memoire.root),
                               aliases=self._memory_aliases)
        except MemoryClosed:
            return {'episodes': [], 'reflections': []}

    def memory_view(self):
        """For the settings: the latest memories, the people remembered and whether their names are shared."""
        from .memoire import EVENT_LABELS, PERSON_PREFIX, is_person, names_shared
        m = self.memoire
        view = {**m.snapshot(), 'souvenirs': [], 'personnes': [], 'partage_noms': False,
                'partage_possible': m.root is not None, 'vie': None, 'jalons': []}
        if m.root is not None:
            view['partage_noms'] = names_shared(m.root)
        if not m.is_open:
            return view
        try:
            events, people = m.events(limit=self.MEMORY_VIEW_LIMIT), m.people()
            life, milestones = m.life(), m.milestones()
        except MemoryClosed:
            return view
        view['vie'] = {'naissance_a': life['naissance_a'], 'nom': life['nom']} if life else \
            {'naissance_a': None, 'nom': None}
        view['jalons'] = [{'date': j['a'], 'type': j['type'], 'texte': j['texte']}
                          for j in milestones[-self.MEMORY_VIEW_LIMIT:]][::-1]
        name = lambda subject: subject[len(PERSON_PREFIX):] if is_person(subject) else None
        view['souvenirs'] = [{'date': e['a'], 'type': e['type'], 'libelle': EVENT_LABELS.get(e['type'], e['type']),
                              'sujet': e['sujet'], 'personne': name(e['sujet']), 'donnees': e['donnees']}
                             for e in events]
        view['personnes'] = [{'sujet': subject, 'nom': name(subject)} for subject in people]
        view.update(self._rich_memory_view())
        return view

    def memory_erase(self, data):
        """Erase everything, one person or what is older than a date (settings, with confirmation)."""
        scope = data.get('portee')
        m = self.memoire
        if not m.is_open:
            raise ValueError(_('Connect Cozmo to erase his memory.'))
        subject = before = None
        if scope == 'personne':
            subject = data.get('sujet')
            if subject not in m.people():
                raise ValueError(_('Person unknown to the memory.'))
        elif scope == 'avant':
            try:
                day = datetime.date.fromisoformat(str(data.get('avant')))
            except ValueError as exc:
                raise ValueError(_('Invalid date.')) from exc
            before = datetime.datetime.combine(day, datetime.time()).timestamp()
        elif scope != 'tout':
            raise ValueError(_('Unknown scope.'))
        with self.lock:
            self.life_paused = True
            self.life_generation += 1
            self._clear_memory_snapshot()
            self._memory_aliases.clear()
            if scope in ('tout', 'avant'):
                self._disable_meeting()
                from .rencontre import Meeting
                self.meeting = Meeting()
            if scope == 'tout':
                self._voice_erased = True
                self.life = None
                self.life_info = self.stage_behavior = self.day_phase = None
                self.humeurs.reset()
                self.besoins.reset()
                self.mood_holiday_started = None
                self.mood_holiday_offset = 0.0
                self._reset_world()
                self.presence = None
                # Cancel the old birth before queuing the erase. Its worker must not write a new birth afterwards,
                # and another wake during the erase must remain ordinary until the next connection.
                self.newborn = self.first_face_pending = False
                self.birth_sequence = None
                self.pending_birth_sequences.pop(self.birth_sequence_robot, None)
                self.reunion = None
                if self.lifecycle == 'waking':
                    self._cancel_lifecycle()
        try:
            m.erase(scope, subject=subject, before=before)
        except MemoryClosed as exc:
            raise ValueError(_('Memory closed: reconnect Cozmo.')) from exc
        with self.lock:
            self.life_paused = False
            self._restore_voice(persist=scope != 'tout')
            self._restore_hand_learning()
            self._restore_motor_learning()
            if self.presence is not None:
                self.presence['familiar'] = {}        # what is left is read again at the next visit
        if scope == 'tout':
            # Nothing of the erased life may be written back from RAM.
            with self.lock:
                self.humeurs.reset()
                self.besoins.reset()
                self.mood_holiday_started = None
                self.mood_holiday_offset = 0.0
                self.life_info = self.stage_behavior = self.day_phase = None
                self._reset_world()
                self.presence = None
                # Born again at the next connection (I3), not in the middle of this one.
                self.discovered_cubes.clear()
                self.cube_discoveries.clear()
                self.cube_colors.clear()
                self.life = None
                self.newborn = self.first_face_pending = False
                self.reunion = None
            self._event(_('Memory erased: Cozmo will start again from his birth'))
        else:
            self._event(_("Memory: one person's memories erased") if scope == 'personne'
                        else _('Memory: memories from before {date} erased', date=day.strftime('%d/%m/%Y')))
        return self.memory_view()

    def memory_share(self, data):
        from .memoire import set_names_shared
        shared = data.get('noms')
        if type(shared) is not bool:
            raise ValueError(_('Invalid setting.'))
        if self.memoire.root is None:
            raise ValueError(_('This memory keeps nothing on disk.'))
        set_names_shared(shared, self.memoire.root)
        with self.lock:
            self._clear_memory_snapshot()
        self._refresh_memory_safely()
        return self.memory_view()

    def _save_moods(self, now=None, force=False):
        if self.memory_opening or self.life_paused:
            return  # Never overwrite persisted character state before this connection has restored it.
        now = time.monotonic() if now is None else now
        if not force and now - self.mood_saved_at < self.MOOD_SAVE_PERIOD:
            return
        self.mood_saved_at = now
        if self.memoire.is_open:
            try:
                states = {**self.humeurs.saved(), **self.besoins.to_states(), 'besoins': (0.0, 0.0)}
                self.memoire.save_states(states, details={'besoins': {
                    'state': self.besoins.saved(),
                    'vacances_cumul_s': (self.life or {}).get('vacances_cumul_s', 0.0)}})
            except MemoryClosed:
                pass

    # --- What Cozmo knows about its cubes (monde.py) ------------------------

    WORLD_SAVE_PERIOD = 5.0
    WORLD_NOTICE_MAX_AGE = 60.0  # PROVISIONAL: only describe recent changes as present events.
    CUBE_TAKEN_FOR = 8.0                # how long a cube taken out of view counts for the companion
    CUBE_TAKEN_WINDOW = 7 * 86400
    CUBE_TIGHT_FOR = 600.0              # cube taken again: watch it more closely for this long
    CUBE_TIGHT_PERIOD = 6.0

    def _reset_world(self):
        self.world = CubeWorld()
        self.world_taken = None             # {'at', 'name', 'count'}: the latest cube taken out of view
        self.world_saved = {}               # facts already in the memory, per cube
        self.world_saved_at = 0.0
        self.cube_tight_until = 0.0
        self.world_changes_seen = deque(maxlen=32)
        self.world_changes = deque(maxlen=32)
        self.world_change_meta = {}
        self.world_inactive_at = float('-inf')
        self.world_last_pose = None
        self.world_driven = 0.0

    def _discover_cube(self, name):
        subject = name[-5:].lower()
        if subject in self.discovered_cubes:
            return
        # Defer until the per-robot memory has finished opening.
        if self.memory_opening or not self.memoire.is_open:
            return
        if self.memoire.is_open:
            try:
                if (any(f['predicat'] == 'decouvert' for f in self.memoire.facts(subject))
                        or any(m['type'] == 'premier_cube' and m['sujet'] == subject for m in self.memoire.milestones())):
                    self.discovered_cubes.add(subject)
                    return
                # The previous cube's milestone can still be queued in the memory writer.
                if not self.discovered_cubes and not any(m['type'] == 'premier_cube' for m in self.memoire.milestones()):
                    self.memoire.add_milestone('premier_cube', _('Discovered cube {number}', number=subject[-1]))
                self.memoire.set_fact(subject, 'decouvert', True, 'observation', 'robot', 1)
            except MemoryClosed:
                return
        self.discovered_cubes.add(subject)
        self.cube_discoveries.append(name)

    def _queue_world_change(self, cube, phrase, at):
        # One current sentence per cube; a superseded observation is never spoken.
        for old in list(self.world_changes):
            previous_cube, previous_at = self.world_change_meta.get(old, (None, None))
            if previous_cube == cube:
                if previous_at > at:
                    return
                self.world_changes.remove(old)
        self.world_change_meta[phrase] = (cube, at)
        self.world_changes.append(phrase)

    def _world_changes_tick(self):
        now = time.monotonic()
        awake = self.brain.enabled and self.lifecycle == 'awake'
        if not awake:
            self.world_inactive_at = now
        self.world_changes = deque((phrase for phrase in self.world_changes
                                    if awake and now - self.world_change_meta.get(phrase, (None, 0))[1]
                                    <= self.WORLD_NOTICE_MAX_AGE), maxlen=32)
        self.world_change_meta = {phrase: self.world_change_meta[phrase] for phrase in self.world_changes}
        for event in self.world.snapshot(now)['changements']:
            key = event['cube'], event['type'], event['a']
            if key in self.world_changes_seen:
                continue
            self.world_changes_seen.append(key)
            if (not awake or event['a'] <= self.world_inactive_at
                    or now - event['a'] > self.WORLD_NOTICE_MAX_AGE):
                continue
            # E4 owns the radio movement reaction and its search.
            if event['type'] == 'mouvement':
                continue
            if event['type'] == 'retournement' and 'retourne' not in self.cube_gestures.enabled:
                continue
            discovery = event['type'] == 'apparition' and event['cube'] in self.cube_discoveries
            if not discovery and not self.game.active and self.cube_play is None:
                self._queue_world_change(event['cube'], event['phrase'], event['a'])

    @staticmethod
    def _cube_name(kind):
        """The cube of the world model for a radio object type, or None."""
        return next((name for name in CUBES if str(kind).endswith(name)), None)

    def _marker_cube(self, marker):
        prefix = 'MARKER_LIGHTCUBE'
        family = marker[len(prefix):len(prefix) + 1] if marker.startswith(prefix) else None
        return self.CUBE_FAMILY_TYPES.get(family)

    def _world_cube_moved(self, object_id, now):
        name = self._cube_name(self.cube_connections.get(object_id, {}).get('type'))
        if name is None:
            return
        own = ((self.cube_play is not None or self.fw_dock is not None or self.put_down_run is not None)
               and object_id == self._target_cube_id())
        if not self.world.moved(name, now, own=own):
            return
        count = 1
        if self.memoire.is_open:
            try:
                # Counted before the write, which the memory does later.
                count += self.memoire.count('objet_deplace_hors_vue',
                                            since=self.memoire.clock() - self.CUBE_TAKEN_WINDOW)
                self.memoire.record('objet_deplace_hors_vue', subject=name[-5:].lower())
            except MemoryClosed:
                pass
        self.world_taken = {'at': now, 'name': name, 'count': count}
        if count >= 2:
            self.cube_tight_until = now + self.CUBE_TIGHT_FOR
        self._event(_('Cube moved out of my sight: {where}', where=self.world.where(name, now)['phrase']))

    def _world_record(self, kind):
        taken = self.world_taken
        self._remember(kind, subject=taken['name'][-5:].lower() if taken else None)

    def _save_world(self, now=None, force=False):
        now = time.monotonic() if now is None else now
        if not self.memoire.is_open or not force and now - self.world_saved_at < self.WORLD_SAVE_PERIOD:
            return
        self.world_saved_at = now
        wall = self.memoire.clock()
        for name in CUBES:
            fact = self.world.remembered(name, now, wall)
            last = self.world_saved.get(name)
            if fact is None or (last and fact['deplace'] == last['deplace'] and fact['vu_a'] - last['vu_a'] < 60
                                and math.hypot(fact['x'] - last['x'], fact['y'] - last['y']) < 20):
                continue
            try:
                self.memoire.set_fact(name[-5:].lower(), 'dernier_endroit', fact, 'observation', 'robot', .8)
            except MemoryClosed:
                return
            self.world_saved[name] = fact

    def _restore_world(self, facts):
        now, wall = time.monotonic(), self.memoire.clock()
        for name, fact in facts.items():
            if self.world.restore(name, fact, now, wall):
                self.world_saved[name] = fact

    def _navigation_pose(self):
        c = self.client
        if c is None or self.state_at is None:
            return None
        try:
            return PoseSample(c.pose.position.x, c.pose.position.y,
                              c.pose.rotation.angle_z.radians, c.pose.origin_id,
                              c.pose_frame_id, self.state_at,
                              c.left_wheel_speed.mmps, c.right_wheel_speed.mmps)
        except (AttributeError, TypeError, ValueError, OverflowError):
            return None

    def _navigation_problem(self, now):
        c = self.client
        if (not c or self.phase != 'connected' or c.conn.state != c.conn.CONNECTED
                or self.state_at is None or not 0 <= now - self.state_at <= NavigationRun.MAX_POSE_AGE):
            return 'link_or_pose_stale'
        if self.navigation.active and c is not self.navigation_client:
            return 'connection_changed'
        if self.lifecycle != 'awake':
            return 'lifecycle_changed'
        if type(c.robot_status) is not int or c.robot_status & self.SEARCH_UNSAFE_FLAGS:
            return 'picked_up_cliff_or_charger'
        voltage = getattr(c, 'battery_voltage', None)
        if type(voltage) not in (int, float) or not 0 < voltage < 10:
            return 'battery_unavailable'
        # Going home to recharge must stay possible on a low battery.
        if voltage < self.low_battery_voltage and self.docking is None and self.charger_search is None:
            return 'low_battery'
        if self._navigation_pose() is None:
            return 'pose_unavailable'
        return None

    def _stop_navigation(self, reason, *, failed=False):
        if not self.navigation.finish('failed' if failed else 'cancelled', reason):
            return False
        self.navigation_generation += 1
        c = self.navigation_client
        self.navigation_client = None
        self.drive_deadline = 0
        if c and c.conn.state == c.conn.CONNECTED:
            try:
                self.motion.halt(c)
            except Exception:
                self.navigation.reason += ': stop_not_confirmed'
        self._event(reason_message(self.navigation.reason))
        return True

    def _start_navigation(self, data, keep_companion=False):
        request = NavigationRequest.parse(data)
        with self.lock:
            if self.program.active or self.game.active:
                raise RobotError(_('Stop the sequence or the game before navigating.'))
            if self.navigation_worker and self.navigation_worker.is_alive():
                raise RobotError(_('The previous planning is ending. Try again afterwards.'))
            now = time.monotonic()
            if request.session_reference != self.pose_reference:
                raise RobotError(_('Read the pose reference again before declaring this route.'))
            problem = self._navigation_problem(now)
            if problem:
                raise RobotError(reason_message(problem))
            pose = self._navigation_pose()
            if pose.origin_id != request.origin_id:
                raise RobotError(_('The map frame no longer matches the robot.'))
            if not request.floor.point_clear(pose.point):
                raise RobotError(_('The start pose meets a limit of the declared map.'))
            self._stop_navigation('new_navigation')
            self._stop_search(_('Navigation requested'))
            if not keep_companion:
                self._stop_companion(_('Navigation requested'))
            self.autonomy = False
            c = self.client
            c.cancel_anim()
            self.motion.halt(c)
            self.drive_deadline = 0
            self.navigation_generation += 1
            generation = self.navigation_generation
            self.navigation_client = c
            origin = 'compagnon' if keep_companion else 'interface'
            if keep_companion:
                owner = self.charger_search or self.docking
                if owner:
                    origin = owner.get('motion_origin', origin)
            self.navigation_motion_origin = origin
            self.navigation.prepare(request, pose, now, generation)
            worker = threading.Thread(target=self._plan_navigation,
                                      args=(request, pose, c, generation), daemon=True)
            self.navigation_worker = worker
            try:
                worker.start()
            except RuntimeError:
                self._stop_navigation('planner_start_failed', failed=True)
                raise
            self._event(_('Computing the route on the declared map.'))

    def _plan_navigation(self, request, pose, client, generation):
        try:
            plan = plan_navigation(request, pose)
        except Exception as exc:
            with self.lock:
                if self.navigation_generation == generation and self.navigation_client is client:
                    self._stop_navigation('planning_failed: ' + str(exc)[:160], failed=True)
            return
        with self.lock:
            if (self.navigation_generation != generation or self.navigation_client is not client
                    or self.navigation.state != 'planning'):
                return
            now = time.monotonic()
            problem = self._navigation_problem(now)
            if problem:
                self._stop_navigation(problem, failed=True)
                return
            if self.navigation.install(plan, self._navigation_pose(), now):
                self._event(_('Route computed on the declared map.'))
            else:
                self.navigation_generation += 1
                self.navigation_client = None
                self._event(reason_message(self.navigation.reason))

    def _navigation_tick(self, now, advance=True):
        if not self.navigation.active:
            return
        problem = self._navigation_problem(now)
        if problem:
            self._stop_navigation(problem, failed=True)
            return
        command = self.navigation.step(self._navigation_pose(), now, advance=advance)
        if command is None:
            return
        c = self.client
        if not self.navigation.active:
            self.navigation_client = None
            self.drive_deadline = 0
            try:
                self.motion.halt(c)
            except Exception:
                self.navigation.reason += ': stop_not_confirmed'
                self.navigation.state = 'failed'
            self._event(reason_message(self.navigation.reason))
            return
        try:
            self.motion.wheels(self.navigation_motion_origin, c, *command)
            self.drive_deadline = now + .35
        except Exception:
            self._stop_navigation('wheel_command_failed', failed=True)

    def _cancel_lifecycle(self, reason=None):
        self.lifecycle_generation += 1
        self.pending_wake_after_put_down = False
        self.pending_sleep_after_put_down = False
        c = self.client
        if c and self.lifecycle in ('waking', 'sleeping', 'asleep'):
            try:
                c.cancel_anim()
                c.enable_procedural_face(True)
            except Exception:
                pass
        self.lifecycle = 'awake'
        self.lifecycle_variant = None
        if reason:
            self._event(reason)

    def _start_lifecycle(self, kind, client, disconnect_after=False):
        if self.motion.stop_latched:
            return
        if kind == 'sleep' and self.camera_enabled:
            self._set_camera(client, False)
        self._clear_gaze()
        self._clear_hand_activity()
        self._restore_gift_lights()
        self._stop_navigation('lifecycle_changed')
        self._stop_program(_('Wake or sleep transition.'))
        self._stop_game(_('Wake or sleep transition.'))
        if self.lifecycle in ('waking', 'sleeping'):
            try:
                client.cancel_anim()
            except Exception:
                pass
        self.lifecycle_generation += 1
        generation = self.lifecycle_generation
        self.lifecycle = 'waking' if kind == 'wake' else 'sleeping'
        self._event(_('Cozmo is waking up') if kind == 'wake' else _('Cozmo is falling asleep'))
        worker = threading.Thread(target=self._run_lifecycle,
                                  args=(kind, client, generation, disconnect_after), daemon=True)
        self.lifecycle_worker = worker
        worker.start()

    def _run_lifecycle(self, kind, client, generation, disconnect_after):
        variant = clip_kind = kind
        try:
            start = time.monotonic()
            deadline = start + 3.0
            while True:
                with self.lock:
                    if self.client is not client or self.lifecycle_generation != generation:
                        return
                    fresh = self.state_at is not None and time.monotonic() - self.state_at < self.TELEMETRY_TIMEOUT
                    # Never substitute an ordinary wake while the first-contact decision is still unknown.
                    # Stop, link loss and disconnection can still interrupt this wait.
                    reading = self.memory_opening
                    if fresh and not reading:
                        if self.newborn and (kind != 'wake' or not self.companion_wanted):
                            # A technical connection is not the first meeting. Until companion mode is
                            # requested, do not pre-empt the birth with an ordinary wake or sleep clip.
                            self.lifecycle = 'awake'
                            self.lifecycle_variant = None
                            self._event(_('First awakening waiting to resume'))
                            return
                        if kind == 'wake':
                            variant = self._wake_variant()
                            if variant == 'birth':
                                from .sequences import BIRTH_VARIANTS
                                self._event(_('Birth: {story}', story=i18n._(BIRTH_VARIANTS[self.birth_sequence][1])))
                            elif variant == 'reunion':
                                self._event(_('Slow wake after a long absence'))
                        clip_kind = 'birth:' + self.birth_sequence if variant == 'birth' else variant
                        self.lifecycle_variant = variant
                        break
                    if not fresh and (client.conn.state != client.conn.CONNECTED or time.monotonic() >= deadline):
                        raise RobotError(_('Telemetry unavailable during the transition.'))
                if self.closed.wait(.05):
                    return
            clip = self.media.lifecycle_clip(clip_kind)
            try:
                voice = self.media.lifecycle_audio(clip_kind)
            except (ValueError, OSError):
                voice = []
            with self.lock:
                if self.client is not client or self.lifecycle_generation != generation:
                    return
                if (client.conn.state != client.conn.CONNECTED or self.state_at is None
                        or time.monotonic() - self.state_at >= self.TELEMETRY_TIMEOUT):
                    raise RobotError(_('Link lost during the transition.'))
                self.motion.halt(client)
                client.enable_animations(True)
                client.enable_procedural_face(False)
                result = self.motion.play_clip('compagnon', client, clip, lifecycle=True)
                if isinstance(result, Refusal):
                    return
                # The animation queue contains one audio slot per frame.
                # Replace its first silent slots with our synthesized signal.
                queue = client.anim_controller.queue
                with queue.lock:
                    for index, packet in enumerate(voice[:len(queue.audio_queue)]):
                        queue.audio_queue[index] = packet
            # PyCozmo queues frames at 30 Hz; allow the final frames to reach the robot.
            duration = min(self.LIFECYCLE_MAX.get(variant, self.LIFECYCLE_DEFAULT_MAX),
                           max(clip.keyframes) / 1000.0 + 1.0)
            deadline = time.monotonic() + duration
            while time.monotonic() < deadline:
                if self.closed.wait(.1):
                    break
                with self.lock:
                    if self.client is not client or self.lifecycle_generation != generation:
                        return
                    if (client.conn.state != client.conn.CONNECTED or self.state_at is None
                            or time.monotonic() - self.state_at >= self.TELEMETRY_TIMEOUT):
                        raise RobotError(_('Link lost during the transition.'))
            with self.lock:
                if self.client is not client or self.lifecycle_generation != generation:
                    return
                if kind == 'wake':
                    client.enable_procedural_face(True)
                    self.lifecycle = 'awake'
                    if variant == 'birth':
                        self._record_birth()
                    else:
                        self._event(_('Cozmo is awake'))
                    self._wake_camera(client)
                else:
                    self.lifecycle = 'asleep'
                    self._event(_('Cozmo is asleep'))
        except Exception as exc:
            with self.lock:
                if self.client is not client or self.lifecycle_generation != generation:
                    return
                self._event(_('Transition unavailable: {error}', error=str(exc) or type(exc).__name__))
                if kind == 'wake':
                    try:
                        client.enable_procedural_face(True)
                    except Exception:
                        pass
                    self.lifecycle = 'awake'
                    self._wake_camera(client)
                else:
                    self.lifecycle = 'asleep'
        finally:
            if disconnect_after:
                with self.lock:
                    still_current = self.client is client and self.lifecycle_generation == generation
                if still_current:
                    self._disconnect_now()

    def _cliff_protection_ready(self):
        return bool(self.cliff_guard_receipt is not None and self.cliff_guard_receipt.is_set()
                    and self.cliff_guard_requested_at is not None and self.state_at is not None
                    and self.state_at > self.cliff_guard_requested_at)

    def _update_charger_edge(self, c, now):
        pose = self._navigation_pose()
        point = (pose.x_mm, pose.y_mm, pose.origin_id) if pose else None
        self.charger_edge.update(now, getattr(c, 'cliff_raw', None),
                                 bool(c.robot_status & (0x1000 | 0x2000)), point)
        if not self.charger_edge.void:
            self.charger_void_noted = False
        if self._near_charger(now) and (self.charger_edge.void or not self.charger_edge.available):
            reason = _('Real drop detected (raw sensor)') if self.charger_edge.void else _('Raw edge sensor unavailable')
            self._finish_charger_exit('failed', reason)
            self._finish_docking('failed', reason)
            self._finish_charger_search('failed', reason)
            self.motion.halt(c)

    def _near_charger(self, now):
        if self.charger_exit is not None:
            return True
        pose = self._navigation_pose()
        point = (pose.x_mm, pose.y_mm, pose.origin_id) if pose else None
        if self.charger_edge.near(now, point):
            return True
        if self.docking is not None and self.docking.get('phase') == 'reverse' and pose:
            return charger_frame((pose.x_mm, pose.y_mm), self.docking['home'])[0] < self.DOCK_CLIFF_IGNORE_MM
        run = self.charger_search
        if run and run.get('phase') in ('backup', 'seat', 'seated') and pose and run.get('dock'):
            return charger_frame((pose.x_mm, pose.y_mm), run['dock'])[0] < self.DOCK_CLIFF_IGNORE_MM
        return False

    def _edge_flags(self, c, now=None):
        flags = getattr(c, 'robot_status', 0)
        flags = flags if type(flags) is int else 0
        if self._near_charger(time.monotonic() if now is None else now):
            return (flags | 0x4000) if self.charger_edge.void else (flags & ~0x4000)
        return flags

    def _request_cliff_protection(self, c):
        self.cliff_guard_requested_at = time.monotonic()
        self.cliff_guard_receipt = None
        if hasattr(c, 'request_cliff_protection'):
            self.cliff_guard_receipt = c.request_cliff_protection()
        else:
            # Custom transports must provide a receipt before charger motion is allowed.
            from pycozmo.protocol_encoder import EnableStopOnCliff
            c.conn.send(EnableStopOnCliff(enable=True))

    def _charger_motion_problem(self, c, now):
        if self.motion.stop_latched:
            return _('Stop requested.')
        if (c is not self.client or self.phase != 'connected'
                or c.conn.state != c.conn.CONNECTED):
            return _('Link lost.')
        if (self.state_at is None or not 0 <= now - self.state_at < .5):
            return _('Telemetry unavailable or too old.')
        if not self._cliff_protection_ready():
            return _('Edge protection not confirmed: wait or reconnect Cozmo.')
        raw = getattr(c, 'cliff_raw', None)
        if type(raw) not in (int, float) or not math.isfinite(raw) or not 0 <= raw <= 65535:
            return _('Raw edge sensor unavailable.')
        state = self._migration_motion_state()
        if state['picked_up'] or state['falling'] or state['upside_down']:
            return _('Robot picked up, falling or lying down: put Cozmo flat.')
        return None

    def _start_charger_exit(self, c, now, *, origin='interface'):
        if problem := self._charger_motion_problem(c, now):
            raise RobotError(problem)
        if c.battery_voltage <= 0 or c.battery_voltage < self.brain.battery_low:
            raise RobotError(_('Battery too low to leave the charger.'))
        if not c.robot_status & 0x1000:
            raise RobotError(_('Cozmo is not on his charger.'))
        if c.robot_status & (0x8 | 0x20):
            raise RobotError(_('Put Cozmo back on his charger before driving him off it.'))
        pose = self._navigation_pose()
        if pose is None:
            raise RobotError(_('Robot position unavailable.'))
        from pycozmo.protocol_encoder import EnableStopOnCliff
        self._stop_search(_('Leaving the charger'))
        self._stop_companion(_('Leaving the charger'), keep_wanted=True)
        self.autonomy = False
        self.motion.halt(c)
        c.cancel_anim()
        self.charger_exit = {'client': c, 'motion_origin': origin, 'started': now, 'x': pose.x_mm, 'y': pose.y_mm,
                             'origin': pose.origin_id, 'off_at_mm': None, 'distance_mm': 0.0}
        self.charger_exit_result = {'state': 'running', 'reason': None, 'distance_mm': 0.0}
        try:
            c.conn.send(EnableStopOnCliff(enable=False))
            self._event(_('Leaving the charger; edge protection suspended'))
            self._require_motion(self.motion.wheels(origin, c, self.CHARGER_EXIT_SPEED, self.CHARGER_EXIT_SPEED))
            self.drive_deadline = now + 0.6
        except Exception:
            self._finish_charger_exit('failed', _('Cannot leave the charger'))
            raise

    def _finish_charger_exit(self, state, reason):
        run = self.charger_exit
        if run is None:
            return
        self.charger_exit = None
        self.drive_deadline = 0
        c = run['client']
        self.charger_exit_result = {'state': state, 'reason': reason,
                                    'distance_mm': round(run['distance_mm'], 1)}
        try:
            try:
                c.cancel_anim()
            finally:
                self.motion.halt(c)
        finally:
            try:
                self._request_cliff_protection(c)
            except Exception:
                self._event(_('Edge protection not restored: reconnect the robot'), level=Level.WARN)
                return
        if state == 'completed':
            # A deliberate exit is not a wake trigger: commit the charger change now.
            self.charger_present = self.charger_candidate = False
            self.pending_wake_after_put_down = False
        self._event(_('Leaving the charger: {reason} ({distance} mm); edge protection restored',
                      reason=reason, distance='{:.0f}'.format(run['distance_mm'])))

    def _charger_exit_tick(self, now):
        run = self.charger_exit
        if run is None:
            return
        c = self.client
        if self.charger_edge.void:
            self._finish_charger_exit('failed', _('Real drop detected (raw sensor)'))
            return
        if c is not run['client'] or self.phase != 'connected' or c.conn.state != c.conn.CONNECTED:
            self._finish_charger_exit('failed', _('Link lost'))
            return
        if problem := self._charger_motion_problem(c, now):
            self._finish_charger_exit('failed', problem)
            return
        # Cliff protection is off while leaving the charger: stay strict.
        if self.state_at is None or now - self.state_at > 0.5:
            self._finish_charger_exit('failed', _('Telemetry too old'))
            return
        if c.robot_status & (0x8 | 0x20):
            self._finish_charger_exit('failed', _('Robot picked up or falling'))
            return
        pose = self._navigation_pose()
        if pose is None or pose.origin_id != run['origin']:
            self._finish_charger_exit('failed', _('Position frame changed'))
            return
        run['distance_mm'] = math.hypot(pose.x_mm - run['x'], pose.y_mm - run['y'])
        on_charger = bool(c.robot_status & 0x1000)
        if not on_charger and run['off_at_mm'] is None:
            run['off_at_mm'] = run['distance_mm']
        if run['off_at_mm'] is not None and run['distance_mm'] >= min(
                self.CHARGER_EXIT_MAX_MM, run['off_at_mm'] + self.CHARGER_EXIT_EXTRA_MM):
            self._finish_charger_exit('completed', _('Left the charger'))
        elif on_charger and run['distance_mm'] >= self.CHARGER_EXIT_CONTACT_MM:
            self._finish_charger_exit('failed', _('Still on the charger'))
        elif run['distance_mm'] >= self.CHARGER_EXIT_MAX_MM:
            self._finish_charger_exit('failed', _('Maximum distance reached'))
        elif now - run['started'] > self.CHARGER_EXIT_TIMEOUT:
            self._finish_charger_exit('failed', _('Timed out'))
        else:
            self.motion.wheels(run.get('motion_origin', 'interface'), c, self.CHARGER_EXIT_SPEED, self.CHARGER_EXIT_SPEED)
            self.drive_deadline = now + 0.6

    @staticmethod
    def _gyro(c):
        gyro = getattr(c, 'gyro', None)
        try:
            return [round(float(gyro.x), 3), round(float(gyro.y), 3), round(float(gyro.z), 3)]
        except (AttributeError, TypeError, ValueError):
            return None

    @staticmethod
    def _accel(c):
        accel = getattr(c, 'accel', None)
        try:
            return [round(float(accel.x)), round(float(accel.y)), round(float(accel.z))]
        except (AttributeError, TypeError, ValueError):
            return None

    def _self_right_diagnosis(self, now):
        """Status text only: a diagnostic must never break the status."""
        try:
            return self._self_right_blockers(now, preparing=True)
        except Exception:
            return [_('diagnosis unavailable')]

    def _self_right_blockers(self, now, *, preparing=False):
        """Why a self-righting attempt is not allowed right now (empty list: allowed)."""
        from .self_righting import finite_vector, on_back, STILL_GYRO, STILL_S
        c = self.client
        if c is None or self.phase != 'connected' or c.conn.state != c.conn.CONNECTED:
            return [_('offline')]
        blockers = []
        if not self.brain.enabled or not self.companion_wanted:
            blockers.append(_('companion stopped'))
        if not self.companion_wheels:
            blockers.append(_('wheels not allowed'))
        if self.lifecycle != 'awake':
            blockers.append(_('asleep'))
        if self.motion.stop_latched:
            blockers.append(_('Stop is on'))
        if self.state_at is None or not 0 <= now - self.state_at < .1:
            blockers.append(_('old telemetry'))
        if not self._cliff_protection_ready():
            blockers.append(_('edge protection not ready'))
        if getattr(c, 'robot_status', 0) & (0x20 | 0x1000 | 0x2000):
            blockers.append(_('falling or on the charger'))
        voltage = getattr(c, 'battery_voltage', None)
        if not isinstance(voltage, (int, float)) or not self.low_battery_voltage <= voltage < 5:
            blockers.append(_('battery'))
        if self.program.active or self.game.active or self.navigation.active:
            blockers.append(_('activity running'))
        if self.charger_exit is not None or self.docking is not None or self.charger_search is not None:
            blockers.append(_('charger trip running'))
        controller = self.self_righting
        gyro = self._gyro(c)
        accel = self._accel(c)
        if not finite_vector(accel):
            blockers.append(_('accelerometer'))
        if not controller.active and (not finite_vector(gyro) or max(map(abs, gyro)) > STILL_GYRO):
            blockers.append(_('moving'))
        if not controller.active:
            ready = (controller.phase == 'announcing' and controller.still_since is not None
                     and now - controller.still_since >= STILL_S
                     and controller.announced_at is not None and now - controller.announced_at >= .4)
            if not (preparing or ready):
                blockers.append(_('waiting'))
            elif not on_back(accel, getattr(getattr(c, 'pose_pitch', None), 'radians', None)):
                blockers.append(_('not on his back'))
        return blockers

    def _self_right_permitted(self, now, *, preparing=False):
        from .self_righting import finite_vector, on_back, STILL_GYRO, STILL_S
        c = self.client
        if (c is None or self.phase != 'connected' or c.conn.state != c.conn.CONNECTED
                or not self.brain.enabled or not self.companion_wanted or not self.companion_wheels
                or self.lifecycle != 'awake'
                or self.motion.stop_latched or self.state_at is None or not 0 <= now - self.state_at < .1
                or not self._cliff_protection_ready() or c.robot_status & (0x20 | 0x1000 | 0x2000)
                or not self.low_battery_voltage <= c.battery_voltage < 5
                or self.program.active or self.game.active or self.navigation.active
                or self.charger_exit is not None or self.docking is not None or self.charger_search is not None):
            return False
        gyro = self._gyro(c)
        if (not finite_vector(self._accel(c)) or (not self.self_righting.active
                and (not finite_vector(gyro) or max(map(abs, gyro)) > STILL_GYRO))):
            return False
        controller = self.self_righting
        ready = (controller.phase == 'announcing' and controller.still_since is not None
                 and now - controller.still_since >= STILL_S
                 and controller.announced_at is not None and now - controller.announced_at >= .4)
        return controller.active or (preparing or ready) and on_back(
            self._accel(c), getattr(getattr(c, 'pose_pitch', None), 'radians', None))

    def _self_right_help(self):
        self._event(_('Turn me over please: I need help.'), category='robot.redressement')
        self.brain.reason = _('Turn me over please!')
        self._self_right_help_at = time.monotonic()
        self._self_right_signal()

    def _self_right_signal(self):
        """A local eyes/audio request, independent of originals and motor consent."""
        c = self.client
        if (c is None or self.phase != 'connected' or c.conn.state != c.conn.CONNECTED
                or not self.brain.enabled or not self.companion_wanted
                or self.lifecycle != 'awake' or self.motion.stop_latched
                or self.self_righting.active):
            return
        if self._self_right_help_clip is None:
            from .sequences import animation
            from pycozmo.anim import PreprocessedClip
            clip = animation('rea:reponse', still=True)
            self._self_right_help_clip = PreprocessedClip({at: [p for p in packets
                if type(p).__name__ in ('DisplayImage', 'OutputAudio')]
                for at, packets in clip.keyframes.items()})
        self.motion.play_clip('compagnon', c, self._self_right_help_clip)

    def _prepare_self_righting(self, prepared):
        """Decode assets off the state callback; publish data, never motion."""
        from .self_righting import SELF_RIGHT_CLIP
        try:
            catalog = self.media.originals()
            if catalog is None or not catalog.has(SELF_RIGHT_CLIP):
                raise ValueError(_('Original resources missing.'))
            clip = catalog.clip(SELF_RIGHT_CLIP, motion=True, sound=False)
            from .sequences import animation
            from pycozmo.anim import PreprocessedClip
            signal = animation('rea:sursaut', still=True)
            signal = PreprocessedClip({at: packets for at, packets in signal.keyframes.items() if at < 350})
            prepared['assets'] = (clip, signal)
        except Exception:
            prepared['assets'] = None
        finally:
            prepared['done'].set()

    def _self_right_tick(self, now):
        from .self_righting import SELF_RIGHT_CLIP, on_back
        controller, c = self.self_righting, self.client
        back = on_back(self._accel(c), getattr(getattr(c, 'pose_pitch', None), 'radians', None))
        if not back and not controller.active:
            self.self_right_back = False
        if back and self.brain.enabled and not self.self_right_back:
            # Clear ordinary activities before measuring stillness, and invalidate
            # prepared reactions so they cannot replace the recovery animation.
            self.self_right_back = True
            self.companion_orientation = 'on_back'
            self.brain_generation += 1
            self._halt_companion_motion(_('On his back'))
            self._clear_gaze()
            self._clear_hand_activity(restore_lift=False)
            c.cancel_anim()
            self.motion.halt(c)
        if back and self.brain.enabled and not self.companion_wheels and controller.phase != 'help':
            controller.interrupt()
            if self.self_right_lease:
                self.motion.finish(self.self_right_lease)
            self._self_right_help()
        prepared = self._self_right_preparation
        if (controller.phase == 'announcing' and controller.announced_at is None
                and prepared is not None and prepared['done'].is_set()
                and self._self_right_permitted(now, preparing=True)):
            try:
                clip, signal = prepared['assets']
                self.motion.prepare_self_right_clip(SELF_RIGHT_CLIP, clip)
                self._event(_('I will try to get back on my treads.'), category='robot.redressement')
                self.brain.reason = _('I will try to turn over.')
                self.motion.play_clip('compagnon', c, signal)
                controller.announced_at = now
            except Exception:
                controller.interrupt()
                self._self_right_help()
        lease = self.self_right_lease
        if controller.active and lease and not lease.active:
            if lease.stopped_by == 'lease_expired':
                if controller.finished() == 'help':
                    self._self_right_help()
            else:
                controller.interrupt()
                self._self_right_help()
        pose = self._navigation_pose()
        action = controller.update(now, accel=self._accel(c), gyro=self._gyro(c),
            pitch=getattr(getattr(c, 'pose_pitch', None), 'radians', None),
            permitted=self._self_right_permitted(now, preparing=True),
            wheels_still=bool(pose and abs(pose.left_mmps) < 1 and abs(pose.right_mmps) < 1))
        if not back and controller.phase == 'waiting' and controller.attempts == 0:
            self._self_right_help_at = None
            # A failed decode is not a permanent cache entry. Re-arm only after
            # the controller has confirmed upright, never while awaiting help.
            if prepared is not None and prepared['done'].is_set() and prepared.get('assets') is None:
                self._self_right_preparation = None
        if action in ('cancel', 'cancel_help'):
            if lease:
                self.motion.finish(lease)
            self.self_right_lease = None
            if action == 'cancel_help':
                self._self_right_help()
        elif action == 'announce':
            # Preparation cannot block telemetry or restart the stillness window.
            controller.announced_at = None
            if self._self_right_preparation is None:
                prepared = {'done': threading.Event()}
                self._self_right_preparation = prepared
                threading.Thread(target=self._prepare_self_righting, args=(prepared,),
                                 daemon=True, name='self-right-assets').start()
        elif action == 'attempt':
            try:
                result = self.motion.play_clip('redressement', c, self.motion._self_right_clip)
            except Exception:
                result = None
            if not result:
                controller.interrupt()
                self._self_right_help()
            else:
                self.self_right_lease = result
                controller.started()
                self._event(_('Self-righting: attempt {attempt}/2', attempt=controller.attempts), category='robot.redressement')

    def _valid_home(self):
        pose = self._navigation_pose()
        home = self.charger_home
        if home is None or pose is None or pose.origin_id != home[3]:
            return None
        return home[:3]

    def _home_tick(self):
        c = self.client
        if (c is None or self.phase != 'connected' or self.docking is not None
                or type(c.robot_status) is not int
                or not c.robot_status & 0x1000 or c.robot_status & (0x8 | 0x20)):
            return
        pose = self._navigation_pose()
        if pose is not None and abs(pose.left_mmps) < 1 and abs(pose.right_mmps) < 1:
            self.charger_home = (pose.x_mm, pose.y_mm, pose.heading_rad, pose.origin_id)
            self.charger_home_source = 'odometry'

    # --- Visual charger search --------------------------------------------
    SEARCH_STEP_RAD = 0.7            # ~40° per step: the camera sees ~58° horizontally
    SEARCH_MAX_STEPS = 10            # a bit more than a full turn
    SEARCH_TURN_MMPS = 22.0
    SEARCH_SETTLE_S = 0.7
    SEARCH_FOCUS_LOOKS = 6

    def _marker_catalog_loaded(self):
        if self._marker_catalog is None:
            catalog = self.media.originals()
            path = catalog.root / 'marker-catalog-local.json' if catalog is not None else None
            if path is None or not path.is_file():
                return None
            import json
            from .markers import MarkerCatalog
            self._marker_catalog = MarkerCatalog(json.loads(path.read_text(encoding='utf-8')))
        return self._marker_catalog

    def _rest_home(self, c, now):
        """Explicit moon action; keep the companion and all common motion guards."""
        if self.motion.stop_latched:
            raise RobotError(_('He is stopped. Touch Resume before sending him home.'))
        if (self.phase != 'connected' or c is None or c.conn.state != c.conn.CONNECTED):
            raise RobotError(_('He is offline. Connect him before sending him home.'))
        if c.robot_status & 0x1000:
            return {'message': _('He is already resting.')}
        if self.pending_home is not None or self.docking is not None or self.charger_search is not None:
            return {'message': _('He is going back to rest') if self.home_purpose == 'rest' else _('He is already heading to his charger.')}
        if self.game.active or self._preparing_game() or self.cube_play is not None or self.cube_search is not None:
            raise RobotError(_('A game is running. Stop it before sending him home.'))
        if self.program.active:
            raise RobotError(_('A sequence is running. Stop it before sending him home.'))
        if (self.drive_deadline and self.explore is None) or now < self.companion_resume_after:
            raise RobotError(_('Driving is in progress. Release the controls and wait a moment.'))
        if (self.navigation.active or self.charger_exit is not None or self.learning_mode
                or self.cubes_multi_diagnostic or self.enrolling or self._hand_owns_motion()
                or self.fw_dock is not None or self.put_down_run is not None
                or self.self_righting.active or self.self_righting.phase == 'announcing'):
            raise RobotError(_('An activity is running. Finish it before sending him home.'))
        if problem := self._charger_motion_problem(c, now):
            raise RobotError(problem)
        if c.robot_status & 0x4000:
            raise RobotError(_('He is near an edge. Put him down flat, away from the drop.'))
        if self._shake_priority(now):
            raise RobotError(_('He is still dizzy. Wait until he comes round.'))
        if not self.brain.enabled or self.lifecycle != 'awake' or not self.companion_wheels:
            raise RobotError(_('Wait for the companion to resume before sending him home.'))
        if self._valid_home() is None or self.charger_home_source != 'odometry':
            if not self._turn_safe(now):
                raise RobotError(_('He cannot look for his charger here safely. Put him on his charger.'))
            if 'camera' in self.companion_disabled_controls:
                raise RobotError(_('The camera is off. Turn it on so he can look for his charger.'))
            if self._marker_catalog_loaded() is None:
                raise RobotError(_('He does not know his charger and cannot recognise it. Put him on it.'))
        if self._navigation_pose() is None:
            raise RobotError(_('His position is unknown. Put him on his charger.'))
        self.pending_wake_after_put_down = self.pending_sleep_after_put_down = False
        self._stop_explore(_('Going back to rest'))
        self.rest_requested_until = now + self.REST_REQUEST_MAX_S
        self._go_home(c, now, keep_companion=True, purpose='rest')
        return {'message': _('He is going back to rest')}

    def _set_rest_return_error(self, message, now=None):
        self.rest_return_error = message
        self.rest_return_error_until = (time.monotonic() if now is None else now) + 6.0

    def _go_home(self, c, now, keep_companion=False, visual=False, purpose=None):
        """Back to the charger: by odometry when it was left without being lifted
        (the app also trusts the remembered pose), otherwise find it by sight and mount."""
        self.rest_return_error = None
        self.home_purpose = purpose
        if keep_companion and self.brain.enabled and self.life is not None:
            self._announce_intention('aller_chargeur', c, now,
                                     phrase=_('I am going back to rest.') if purpose == 'rest' else None)
            self.pending_home = (c, now + .5, visual, self.brain_generation)
            return
        try:
            self._begin_home(c, now, keep_companion, visual)
        except (ValueError, RobotError):
            self.home_purpose = None
            raise

    def _begin_home(self, c, now, keep_companion=False, visual=False):
        if not visual and self._valid_home() is not None and self.charger_home_source == 'odometry':
            self._start_docking(c, now, keep_companion=keep_companion)
        else:
            self._start_charger_search(c, now, keep_companion=keep_companion)

    def _start_charger_search(self, c, now, keep_companion=False):
        if problem := self._charger_motion_problem(c, now):
            raise RobotError(problem)
        if c.robot_status & 0x1000:
            raise RobotError(_('Cozmo is already on his charger.'))
        if c.robot_status & (0x8 | 0x20):
            raise RobotError(_('Put Cozmo down flat before looking for the charger.'))
        if keep_companion and (not self.companion_wheels or not self._turn_safe(now)):
            raise RobotError(_('I cannot turn here to look for the charger.'))
        if self._marker_catalog_loaded() is None:
            raise RobotError(_('Marker catalog unavailable: start the console with --resources.'))
        pose = self._navigation_pose()
        if pose is None:
            raise RobotError(_('Robot position unavailable.'))
        if not keep_companion:
            self._stop_companion(_('Looking for the charger'))
        self._stop_search(_('Looking for the charger'))
        self.autonomy = False
        origin = 'compagnon' if keep_companion else 'interface'
        self.motion.halt(c)
        c.cancel_anim()
        self.motion.head(origin, c, math.radians(-5))
        # A raised lift hides the top of the image (seen 2026-11-13 after a reaction).
        self.motion.lift(origin, c, 32)
        self._set_camera(c, True)
        self.charger_search = {'client': c, 'motion_origin': origin, 'origin': pose.origin_id, 'phase': 'settle', 'step': 0,
                               'step_heading': pose.heading_rad, 'step_started': now, 'settle_until': now + 1.2,
                               'looks': 0, 'sightings': [], 'worker': None, 'keep_companion': keep_companion}
        self.charger_search_result = {'state': 'running', 'reason': None, 'sightings': 0}
        self._event(_('Looking for the charger'))

    def _finish_charger_search(self, state, reason):
        run = self.charger_search
        if run is None:
            return
        if self.home_purpose == 'rest' and state == 'failed':
            self._set_rest_return_error(reason)
        self.charger_search = None
        self.drive_deadline = 0
        self.charger_search_result = {'state': state, 'reason': reason, 'sightings': len(run['sightings'])}
        try:
            self.motion.halt(run['client'])
        except Exception:
            pass
        self._event(_('Looking for the charger: {reason}', reason=reason))
        if run.get('relocalise'):
            if state != 'completed':
                self.world.relocalisation_failed()
            self.home_purpose = None
            return
        real_failure = reason in {
            _('Turn blocked'), _('Charger contact lost'), _('Cozmo tilts while reversing'),
            _('Charger not reached while reversing'), _('Charger glimpsed but not confirmed'),
            _('Charger not found around Cozmo'), _('Charger marker lost from view'),
            _('Cannot line up with the charger'),
        } or reason == _('Route to the charger blocked') and self.navigation.reason in self.DOCK_NAV_FAILURES
        self._finish_intention('aller_chargeur', state if state != 'failed' or real_failure else 'stopped', run['client'])
        self.home_purpose = None

    def _look_for_charger(self, run, client, generation):
        """Worker: wait for a fresh frame, detect markers, keep charger sightings."""
        from .perception import detect_markers, sightings
        deadline = time.monotonic() + 2.0
        image = None
        while time.monotonic() < deadline:
            with self.lock:
                if self.charger_search is not run:
                    return
                if self.raw_image is not None and self.raw_image_at >= run['look_after']:
                    image, pose = self.raw_image, self._navigation_pose()
                    head = math.degrees(client.head_angle.radians)
                    break
            time.sleep(.05)
        found = []
        debug = os.environ.get('COZMO_SEARCH_DEBUG')
        if image is not None and debug:
            try:
                image.save(os.path.join(debug, f'search-{time.time():.2f}-h{math.degrees(pose.heading_rad):.0f}.png'))
            except (OSError, AttributeError):
                pass
        if image is not None and pose is not None:
            try:
                detection = detect_markers(self._marker_catalog, image)
                found = [s for s in sightings(detection, (pose.x_mm, pose.y_mm, pose.heading_rad), head, time.monotonic())
                         if s.kind == 'charger']
            except Exception:
                found = []
        with self.lock:
            if self.charger_search is run:
                run['sightings'].extend(found)
                run['last_found'] = len(found)
                run['worker'] = None

    def _charger_search_tick(self, now):
        from .perception import charger_dock_pose
        run = self.charger_search
        if run is None:
            return
        c = self.client
        if c is not run['client'] or self.phase != 'connected' or c.conn.state != c.conn.CONNECTED:
            self._finish_charger_search('failed', _('Link lost'))
            return
        if self._near_charger(now) and self.charger_edge.void:
            self._finish_charger_search('failed', _('Real drop detected (raw sensor)'))
            return
        if self.state_at is None or now - self.state_at > self.MOTION_TELEMETRY_MAX_AGE:
            self._finish_charger_search('failed', _('Telemetry too old'))
            return
        if c.robot_status & (0x8 | 0x20):
            self._finish_charger_search('failed', _('Robot picked up'))
            return
        if c.robot_status & 0x1000 and run['phase'] not in ('backup', 'seat', 'seated'):
            self._finish_charger_search('completed', _('Cozmo is on his charger'))
            return
        pose = self._navigation_pose()
        if pose is None or pose.origin_id != run['origin']:
            self._finish_charger_search('failed', _('Position frame changed'))
            return
        if run.get('relocalise') and (self.lifecycle != 'awake' or self.besoins.values()['repos'] < .3
                or self.day_phase and (self.day_phase.phase == 'nuit' or self.day_phase.sleepy)
                or self.brain.agitated or self.humeurs.values()['calme'] < self.brain.AGITATED_BELOW):
            self._finish_charger_search('stopped', _('I need calm; I am waiting to see my charger again'))
            return
        if run.get('relocalise') and (not self.companion_wheels or not self._turn_safe(now) or c.robot_status & 0x4000):
            self._finish_charger_search('stopped', _('I cannot turn here to find my bearings'))
            return
        self.charger_search_result['sightings'] = len(run['sightings'])
        if run['phase'] == 'turn':
            turned = abs(angle(pose.heading_rad - run['step_heading']))
            if turned >= self.SEARCH_STEP_RAD:
                self.motion.wheels(run.get('motion_origin', 'interface'), c, 0, 0)
                self.drive_deadline = 0
                run.update(phase='settle', settle_until=now + self.SEARCH_SETTLE_S, looks=0)
            elif now - run['step_started'] > 6.0:
                self._finish_charger_search('failed', _('Turn blocked'))
            else:
                self.motion.wheels(run.get('motion_origin', 'interface'), c, -self.SEARCH_TURN_MMPS, self.SEARCH_TURN_MMPS)
                self.drive_deadline = now + 0.6
        elif run['phase'] == 'settle' and now >= run['settle_until']:
            run.update(phase='look', look_after=now, last_found=0)
            run['worker'] = threading.Thread(target=self._look_for_charger, args=(run, c, self.brain_generation),
                                             daemon=True)
            run['worker'].start()
        elif run['phase'] == 'center':
            error = angle(run['target_heading'] - pose.heading_rad)
            if abs(error) <= .05 or now - run['step_started'] > 5.0:
                self.motion.wheels(run.get('motion_origin', 'interface'), c, 0, 0)
                self.drive_deadline = 0
                run.update(phase='settle', settle_until=now + self.SEARCH_SETTLE_S)
            else:
                speed = math.copysign(max(10.0, min(self.SEARCH_TURN_MMPS, 60 * abs(error))), error)
                self.motion.wheels(run.get('motion_origin', 'interface'), c, -speed, speed)
                self.drive_deadline = now + 0.6
        elif run['phase'] == 'approach':
            travelled = math.hypot(pose.x_mm - run['approach_from'][0], pose.y_mm - run['approach_from'][1])
            if travelled >= run['approach_mm'] or now - run['step_started'] > 8.0 or c.robot_status & 0x4000:
                self.motion.wheels(run.get('motion_origin', 'interface'), c, 0, 0)
                self.drive_deadline = 0
                run.update(phase='settle', settle_until=now + self.SEARCH_SETTLE_S)
            else:
                self.motion.wheels(run.get('motion_origin', 'interface'), c, 25.0, 25.0)
                self.drive_deadline = now + 0.6
        elif run['phase'] in ('mount_nav', 'turn_away'):
            if self.navigation.state == 'completed':
                if run['phase'] == 'turn_away' and run.get('after_turn') == 'look':
                    self._mount_look_again(run, now)
                elif run['phase'] == 'turn_away':
                    # The app raises the lift to 45 mm here; on this robot the treads then
                    # slipped at the charger edge, while with the lift down it climbed on
                    # (2026-11-13). Keep it down.
                    self.motion.lift(run.get('motion_origin', 'interface'), c, self.MOUNT_LIFT_MM)
                    run.update(phase='lift', settle_until=now + .8)
                else:
                    self._mount_look_again(run, now)
            elif not self.navigation.active:
                self._mount_failed(run, c, now, _('Route to the charger blocked'))
        elif run['phase'] == 'lift' and now >= run['settle_until']:
            run.update(phase='backup', backup_from=(pose.x_mm, pose.y_mm), step_started=now)
        elif run['phase'] == 'seat':
            # First contact happens at the platform edge and flickers: push on a little.
            if now - run['seat_started'] >= self.MOUNT_SEAT_S:
                self.motion.wheels(run.get('motion_origin', 'interface'), c, 0, 0)
                self.drive_deadline = 0
                run.update(phase='seated', settle_until=now + self.MOUNT_SEATED_S)
            else:
                self.motion.wheels(run.get('motion_origin', 'interface'), c, -self.MOUNT_BACKUP_MMPS, -self.MOUNT_BACKUP_MMPS)
                self.drive_deadline = now + 0.6
        elif run['phase'] == 'seated' and now >= run['settle_until']:
            if c.robot_status & 0x1000:
                self._finish_charger_search('completed', _('Cozmo is on his charger'))
            else:
                self._mount_failed(run, c, now, _('Charger contact lost'))
        elif run['phase'] == 'backup' and c.robot_status & 0x1000:
            run.update(phase='seat', seat_started=now)
        elif run['phase'] == 'backup':
            travelled = math.hypot(pose.x_mm - run['backup_from'][0], pose.y_mm - run['backup_from'][1])
            pitch = getattr(getattr(c, 'pose_pitch', None), 'radians', 0.0) or 0.0
            if pitch < self.MOUNT_PITCH_LIMIT_RAD:
                self._mount_failed(run, c, now, _('Cozmo tilts while reversing'))
            elif travelled > run['backup_mm'] or now - run['step_started'] > run['backup_mm'] / self.MOUNT_BACKUP_MMPS + 6:
                self._mount_failed(run, c, now, _('Charger not reached while reversing'))
            else:
                # Back up converging onto the charger axis (the controller of the odometry
                # return): a straight backup that arrives a few degrees off catches the ramp
                # edge and stalls there (seen by the user 2026-11-13).
                self.motion.wheels(run.get('motion_origin', 'interface'), c, *dock_reverse_command(pose, run['dock']))
                self.drive_deadline = now + 0.6
        elif run['phase'] in ('retry_drive', 'relocate'):
            travelled = math.hypot(pose.x_mm - run['drive_from'][0], pose.y_mm - run['drive_from'][1])
            if travelled >= run['drive_mm'] or now - run['step_started'] > 8.0 or c.robot_status & 0x4000:
                self.motion.wheels(run.get('motion_origin', 'interface'), c, 0, 0)
                self.drive_deadline = 0
                if run['phase'] == 'retry_drive':
                    # The backup left the robot facing away from the charger: face the
                    # marker again before looking.
                    self.motion.lift(run.get('motion_origin', 'interface'), c, 32)
                    dock = run.get('dock')
                    if dock is not None:
                        self._mount_turn(run, c, now, dock[2] + math.pi, then='look')
                    else:
                        self._mount_look_again(run, now)
                else:
                    run.update(phase='settle', settle_until=now + self.SEARCH_SETTLE_S, step=0,
                               step_heading=pose.heading_rad, step_started=now, looks=0, sightings=[], focus_looks=0,
                               approached=False)
            else:
                self.motion.wheels(run.get('motion_origin', 'interface'), c, self.MOUNT_DRIVE_MMPS, self.MOUNT_DRIVE_MMPS)
                self.drive_deadline = now + 0.6
        elif run['phase'] == 'look' and run['worker'] is None and run.get('mode') == 'mount':
            self._mount_after_look(run, c, now, pose)
        elif run['phase'] == 'look' and run['worker'] is None:
            run['looks'] += 1
            focused = run.get('focus_looks', 0)
            dock = charger_dock_pose(run['sightings'], minimum=3)
            if dock is None and focused >= self.SEARCH_FOCUS_LOOKS:
                dock = self._agreeing_pair(run['sightings'])
            if dock is not None:
                if run.get('relocalise'):
                    self.charger_home = (*dock, pose.origin_id)
                    self.charger_home_source = 'vision'
                    self.world.charger(dock, pose.origin_id)
                    self._finish_charger_search('completed', _('I see my charger again: I can find my bearings'))
                    return
                # Rough estimate, possibly from far or obliquely: go in front of it, then
                # align from closer and closer views before backing on (like the app).
                self._event(_('Charger spotted near ({x}, {y}) mm, {heading}°: approaching',
                              x='%.0f' % dock[0], y='%.0f' % dock[1], heading='%.0f' % math.degrees(dock[2])))
                run.update(mode='mount', align_steps=0, lost_looks=0)
                self._mount_approach(run, c, now, pose, dock)
                return
            if run['sightings'] and focused < self.SEARCH_FOCUS_LOOKS:
                # Seen: face it, get closer if far, then look several times.
                latest = run['sightings'][-1]
                target = math.atan2(latest.y_mm - pose.y_mm, latest.x_mm - pose.x_mm)
                distance = math.hypot(latest.x_mm - pose.x_mm, latest.y_mm - pose.y_mm)
                run['focus_looks'] = focused + 1
                if abs(angle(target - pose.heading_rad)) > .12:
                    run.update(phase='center', target_heading=target, step_started=now)
                elif distance > 300 and not run.get('approached') and not run.get('relocalise'):
                    run.update(phase='approach', approach_from=(pose.x_mm, pose.y_mm),
                               approach_mm=min(150.0, distance - 260), step_started=now, approached=True)
                else:
                    run.update(phase='settle', settle_until=now + 0.3)
            elif run['looks'] < 1:
                run.update(phase='settle', settle_until=now + 0.3)
            elif run['sightings']:
                self._finish_charger_search('failed', _('Charger glimpsed but not confirmed'))
            elif run['step'] + 1 >= self.SEARCH_MAX_STEPS:
                if run.get('relocations', 0) < self.SEARCH_MAX_RELOCATIONS and not run.get('relocalise'):
                    # Nothing in a full turn (hidden, or seen too obliquely): move and look again.
                    self._event(_('Charger not found here: moving, then another turn'))
                    run.update(phase='relocate', relocations=run.get('relocations', 0) + 1,
                               drive_from=(pose.x_mm, pose.y_mm), drive_mm=self.SEARCH_RELOCATE_MM, step_started=now)
                else:
                    self._finish_charger_search('failed', _('Charger not found around Cozmo'))
            else:
                run.update(phase='turn', step=run['step'] + 1, step_heading=pose.heading_rad, step_started=now)

    # Charger mounting, as the app sequences it: a pre-dock pose 250 mm in front of
    # the marker facing it, a visual alignment down to 120 mm, a turn that puts the
    # back toward the dock point, the lift raised to 45 mm, then a straight 30 mm/s
    # backup until the charger contacts (abort if pitched back more than 15°). A
    # failed mount drives 120 mm forward and tries again.
    MOUNT_PREDOCK_MM = 250.0
    MOUNT_ALIGN_MM = 120.0
    MOUNT_ALIGN_STEP_MM = 70.0
    MOUNT_APPROACH_STEP_MM = 110.0
    MOUNT_CLOSE_MM = 130.0          # from the marker, where its orientation becomes reliable
    MOUNT_TRUST_NORMAL_MM = 165.0
    MOUNT_ALIGN_LATERAL_MM = 25.0    # the backup aims at the dock point itself, not along the normal
    MOUNT_ALIGN_HEADING_RAD = math.radians(15)
    MOUNT_MAX_ALIGN_STEPS = 8
    MOUNT_LIFT_MM = 32.0
    MOUNT_BACKUP_MMPS = 25.0
    MOUNT_SEAT_S = 0.4
    MOUNT_SEATED_S = 0.8
    MOUNT_BACKUP_EXTRA_MM = 80.0     # the treads slip at the charger edge: odometry runs ahead
    MOUNT_PITCH_LIMIT_RAD = -math.radians(20)   # app: −15°; this robot rests at about −4°
    MOUNT_RETRY_MM = 120.0
    MOUNT_DRIVE_MMPS = 40.0
    MOUNT_MAX_RETRIES = 2
    MOUNT_FOCUS_LOOKS = 4
    SEARCH_RELOCATE_MM = 150.0
    SEARCH_MAX_RELOCATIONS = 2

    @staticmethod
    def _marker_from_dock(dock):
        from .perception import MARKER_TO_DOCK_MM, MARKER_TO_DOCK_SIDE_MM
        c, s = math.cos(dock[2]), math.sin(dock[2])
        return (dock[0] - MARKER_TO_DOCK_MM * c + MARKER_TO_DOCK_SIDE_MM * s,
                dock[1] - MARKER_TO_DOCK_MM * s - MARKER_TO_DOCK_SIDE_MM * c)

    def _mount_navigate(self, run, c, now, dock, distance):
        """Drive to ``distance`` mm in front of the estimated marker, facing it."""
        marker = self._marker_from_dock(dock)
        normal = dock[2]
        goal = (marker[0] + distance * math.cos(normal), marker[1] + distance * math.sin(normal))
        self._mount_navigate_to(run, c, now, goal, normal + math.pi, dock)

    def _mount_navigate_to(self, run, c, now, goal, heading, dock):
        pose = self._navigation_pose()
        run['dock'] = dock
        xs, ys = (pose.x_mm, goal[0]), (pose.y_mm, goal[1])
        request = {'origin_id': pose.origin_id, 'session_reference': self.pose_reference,
                   'goal': {'x_mm': goal[0], 'y_mm': goal[1], 'heading_rad': angle(heading)},
                   'map': {'bounds_mm': [min(xs) - 150, min(ys) - 150, max(xs) + 150, max(ys) + 150],
                           'obstacles_mm': [], 'clearance_mm': 40}}
        try:
            self._start_navigation(request, keep_companion=True)
        except (ValueError, RobotError) as exc:
            self._mount_failed(run, c, now, _('Approach impossible: {error}', error=str(exc)))
            return
        run.update(phase='mount_nav', step_started=now)

    def _mount_look_again(self, run, now):
        run.update(phase='settle', settle_until=now + self.SEARCH_SETTLE_S, sightings=[], looks=0, lost_looks=0)

    def _mount_after_look(self, run, c, now, pose):
        from .perception import charger_dock_pose
        run['looks'] += 1
        found = run['sightings']
        dock = charger_dock_pose(found, minimum=3) if len(found) >= 3 else None
        if dock is None and run['looks'] >= self.MOUNT_FOCUS_LOOKS and len(found) >= 2:
            dock = charger_dock_pose(found, minimum=2)
        if dock is None:
            if run['looks'] < self.MOUNT_FOCUS_LOOKS:
                run.update(phase='settle', settle_until=now + 0.3)
            else:
                self._mount_failed(run, c, now, _('Charger marker lost from view'))
            return
        marker = self._marker_from_dock(dock)
        normal = dock[2]
        dx, dy = pose.x_mm - marker[0], pose.y_mm - marker[1]
        along = dx * math.cos(normal) + dy * math.sin(normal)
        lateral = -dx * math.sin(normal) + dy * math.cos(normal)
        facing = abs(angle(pose.heading_rad - (normal + math.pi)))
        run['dock'] = dock
        if self._valid_home() is None or self.charger_home_source != 'odometry':
            # A pose remembered on the charger in this origin outranks sight (as in the app).
            self.charger_home = (dock[0], dock[1], dock[2], run['origin'])
            self.charger_home_source = 'vision'
        distance = math.hypot(dx, dy)
        aligned = (along <= self.MOUNT_ALIGN_MM + 15 and abs(lateral) <= self.MOUNT_ALIGN_LATERAL_MM
                   and facing <= self.MOUNT_ALIGN_HEADING_RAD)
        if aligned:
            self._event(_('Charger located at ({x}, {y}) mm, {heading}°: reversing',
                          x='%.0f' % dock[0], y='%.0f' % dock[1], heading='%.0f' % math.degrees(dock[2])))
            away = math.atan2(pose.y_mm - dock[1], pose.x_mm - dock[0])
            run.update(backup_heading=away,
                       backup_mm=math.hypot(pose.x_mm - dock[0], pose.y_mm - dock[1]) + self.MOUNT_BACKUP_EXTRA_MM)
            self._mount_turn(run, c, now, away)
            return
        run['align_steps'] = run.get('align_steps', 0) + 1
        if run['align_steps'] > self.MOUNT_MAX_ALIGN_STEPS:
            self._mount_failed(run, c, now, _('Cannot line up with the charger'))
            return
        if distance > self.MOUNT_TRUST_NORMAL_MM:
            self._mount_approach(run, c, now, pose, dock)
        else:
            # Close enough for the orientation: line up in front of the marker.
            self._mount_navigate(run, c, now, dock, self.MOUNT_ALIGN_MM)

    def _mount_approach(self, run, c, now, pose, dock):
        """Far away the marker's orientation is unreliable (its mirror pose wins ~40 %
        of the time beyond 200 mm): close in along the line of sight only."""
        marker = self._marker_from_dock(dock)
        dx, dy = pose.x_mm - marker[0], pose.y_mm - marker[1]
        distance = math.hypot(dx, dy)
        target = max(self.MOUNT_CLOSE_MM, distance - self.MOUNT_APPROACH_STEP_MM)
        goal = (marker[0] + dx / distance * target, marker[1] + dy / distance * target)
        self._mount_navigate_to(run, c, now, goal, math.atan2(-dy, -dx), dock)

    def _mount_turn(self, run, c, now, heading, then='backup'):
        pose = self._navigation_pose()
        request = {'origin_id': pose.origin_id, 'session_reference': self.pose_reference,
                   'goal': {'x_mm': pose.x_mm, 'y_mm': pose.y_mm, 'heading_rad': angle(heading)},
                   'map': {'bounds_mm': [pose.x_mm - 150, pose.y_mm - 150, pose.x_mm + 150, pose.y_mm + 150],
                           'obstacles_mm': [], 'clearance_mm': 40}}
        try:
            self._start_navigation(request, keep_companion=True)
        except (ValueError, RobotError) as exc:
            self._mount_failed(run, c, now, _('U-turn impossible: {error}', error=str(exc)))
            return
        run.update(phase='turn_away', step_started=now, after_turn=then)

    def _mount_failed(self, run, c, now, reason):
        self.motion.wheels('compagnon', c, 0, 0)
        self.drive_deadline = 0
        retries = run.get('mount_retries', 0)
        if retries >= self.MOUNT_MAX_RETRIES:
            self._finish_charger_search('failed', reason)
            return
        self._event(_('{reason}: trying again', reason=reason))
        pose = self._navigation_pose()
        if run['phase'] in ('backup', 'lift', 'seat', 'seated'):
            # Off the charger axis: drive forward, away from it, then align again.
            run.update(phase='retry_drive', mount_retries=retries + 1, drive_from=(pose.x_mm, pose.y_mm),
                       drive_mm=self.MOUNT_RETRY_MM, step_started=now, align_steps=0)
        else:
            run.update(mount_retries=retries + 1, align_steps=0)
            self._mount_look_again(run, now)

    @staticmethod
    def _agreeing_pair(found):
        """Accept two sightings when their marker directions agree (within ~11°)."""
        from .perception import charger_dock_pose
        if len(found) < 2:
            return None
        dock = charger_dock_pose(found, minimum=2)
        if dock is None:
            return None
        spread = [min(abs(angle(a - dock[2])) for a in s.normals) for s in found if s.normals]
        return dock if spread and max(spread) < .2 else None

    def _start_docking(self, c, now, keep_companion=False):
        if problem := self._charger_motion_problem(c, now):
            raise RobotError(problem)
        if c.robot_status & 0x1000:
            raise RobotError(_('Cozmo is already on his charger.'))
        if c.robot_status & (0x8 | 0x20 | 0x4000):
            raise RobotError(_('Put Cozmo down flat, away from edges.'))
        home = self._valid_home()
        if home is None:
            raise RobotError(_('Charger position unknown: Cozmo must have left the charger without being picked up.'))
        pose = self._navigation_pose()
        along, lateral = charger_frame((pose.x_mm, pose.y_mm), home)
        if along < 40:
            raise RobotError(_('Cozmo must be in front of his charger.'))
        goal = predock_goal(home)
        if not keep_companion:
            self._stop_companion(_('Return to charger'))
        self._stop_search(_('Return to charger'))
        self.autonomy = False
        c.cancel_anim()
        self.motion.halt(c)
        self.docking = {'client': c, 'motion_origin': 'compagnon' if keep_companion else 'interface', 'home': home, 'origin': pose.origin_id, 'phase': 'approach',
                        'started': now, 'reverse_started': None}
        self.docking_result = {'state': 'running', 'phase': 'approach', 'reason': None}
        self._event(_('Return to charger requested'))
        if abs(lateral) < 8 and abs(angle(pose.heading_rad - goal[2])) < .1:
            # Already on the charger axis and facing away: back up directly.
            self._begin_dock_reverse(now)
            return
        xs, ys = (pose.x_mm, goal[0], home[0]), (pose.y_mm, goal[1], home[1])
        request = {'origin_id': pose.origin_id, 'session_reference': self.pose_reference,
                   'goal': {'x_mm': goal[0], 'y_mm': goal[1], 'heading_rad': goal[2]},
                   'map': {'bounds_mm': [min(xs) - 150, min(ys) - 150, max(xs) + 150, max(ys) + 150],
                           'obstacles_mm': [], 'clearance_mm': 40}}
        try:
            self._start_navigation(request, keep_companion=keep_companion)
        except Exception:
            self.docking = None
            self.docking_result = {'state': 'failed', 'phase': 'approach', 'reason': _('Approach route impossible')}
            raise

    def _begin_dock_reverse(self, now):
        self.docking['phase'], self.docking['reverse_started'] = 'reverse', now
        self.docking_result = {'state': 'running', 'phase': 'reverse', 'reason': None}
        self._event(_('Reversing towards the charger'))

    DOCK_NAV_FAILURES = frozenset({'timeout', 'no_observed_progress', 'segment_blocked_from_current_pose',
                                   'outside_declared_free_space'})

    def _finish_docking(self, state, reason):
        run = self.docking
        if run is None:
            return
        if self.home_purpose == 'rest' and state == 'failed':
            self._set_rest_return_error(reason)
        real_failure = (reason in (_('Charger not detected at the expected position'), _('Timed out'))
                        or reason.startswith(_('Approach interrupted: {reason}', reason=''))
                        and self.navigation.reason in self.DOCK_NAV_FAILURES)
        outcome_state = state if state != 'failed' or real_failure else 'stopped'
        self.docking = None
        self.docking_result = {'state': state, 'phase': run['phase'], 'reason': reason}
        if run['phase'] == 'approach':
            self._stop_navigation('requested_stop' if state == 'stopped' else 'new_navigation')
        self.drive_deadline = 0
        try:
            self.motion.halt(run['client'])
        except Exception:
            pass
        self._event(_('Return to charger: {reason}', reason=reason))
        if 'aller_chargeur' not in self.intentions and outcome_state in ('completed', 'failed'):
            self._mood_event('retour_chargeur_reussi' if outcome_state == 'completed' else 'retour_chargeur_rate',
                             data=self._return_data(time.monotonic()) if outcome_state == 'completed' else None)
        self._finish_intention('aller_chargeur', outcome_state, run['client'])
        self.home_purpose = None

    def _docking_tick(self, now):
        run = self.docking
        if run is None:
            return
        c = self.client
        if self._near_charger(now) and self.charger_edge.void:
            self._finish_docking('failed', _('Real drop detected (raw sensor)'))
            return
        if c is not run['client'] or self.phase != 'connected' or c.conn.state != c.conn.CONNECTED:
            self._finish_docking('failed', _('Link lost'))
            return
        if run['phase'] == 'approach':
            if self.navigation.state == 'completed':
                self._begin_dock_reverse(now)
            elif not self.navigation.active:
                self._finish_docking('failed', _('Approach interrupted: {reason}', reason=reason_message(self.navigation.reason) or ''))
            return
        if c.robot_status & 0x1000:
            self._finish_docking('completed', _('Cozmo is on his charger'))
            return
        if self.state_at is None or now - self.state_at > self.MOTION_TELEMETRY_MAX_AGE:
            self._finish_docking('failed', _('Telemetry too old'))
            return
        pose = self._navigation_pose()
        if pose is None or pose.origin_id != run['origin']:
            self._finish_docking('failed', _('Position frame changed'))
            return
        along, _across = charger_frame((pose.x_mm, pose.y_mm), run['home'])
        # The front cliff sensor crosses the platform edge while climbing on
        # (hardware 2026-11-12: bit at 10 mm). Near the platform the raw rule
        # distinguishes a brief dip from a sustained void; elsewhere the bit wins.
        unsafe = 0x8 | 0x20 | (0x4000 if along >= self.DOCK_CLIFF_IGNORE_MM else 0)
        if self._edge_flags(c, now) & unsafe:
            self._finish_docking('failed', _('Robot picked up or edge detected'))
            return
        if along < -self.DOCK_EXTRA_MM:
            self._finish_docking('failed', _('Charger not detected at the expected position'))
        elif now - run['reverse_started'] > self.DOCK_TIMEOUT:
            self._finish_docking('failed', _('Timed out'))
        else:
            self.motion.wheels(run.get('motion_origin', 'interface'), c, *dock_reverse_command(pose, run['home']))
            self.drive_deadline = now + 0.6

    def _charge_tick(self, now):
        if self.motion.stop_latched:
            return
        if self.charger_exit is not None or self.docking is not None or self.charger_search is not None:
            return
        if (self.phase != 'connected' or self.charger_present is None
                or self.charger_candidate is None or self.charger_candidate == self.charger_present
                or self.state_at is None or now - self.state_at >= self.TELEMETRY_TIMEOUT
                or now - self.charger_changed_at < 1.0):
            return
        self.charger_present = self.charger_candidate
        if self.brain.enabled or self.companion_wanted:
            # Companion mode handles the charger itself: reacts (PlacedOnCharger), sleeps
            # while charging and wakes up (_companion_sleep_tick). A paused companion
            # must resume first, otherwise charger contact strands it asleep.
            if self.charger_present:
                self._stop_search(_('Cozmo is heading to his charger'))
            return
        if self.charger_present:
            self._stop_search(_('Cozmo is heading to his charger'))
            self._stop_companion(_('Cozmo is heading to his charger'))
            self.autonomy = False
            self.motion.halt(self.client)
            if self.client.robot_status & (0x8 | 0x20):
                self.pending_sleep_after_put_down = True
            else:
                self._start_lifecycle('sleep', self.client)
        else:
            if self.client.robot_status & (0x8 | 0x20):
                self.pending_wake_after_put_down = True
            elif self.lifecycle != 'waking':
                self._start_lifecycle('wake', self.client)

    def _owns_packet_source(self, source):
        # PyCozmo dispatches protocol packets from Connection, while higher
        # level RobotState and camera events use Client as their source.
        return self.client is not None and (source is self.client or source is self.client.conn)

    def _on_object_available(self, client, packet):
        with self.lock:
            if not self._owns_packet_source(client):
                return
            ident = int(packet.factory_id)
            try:
                object_type = str(packet.object_type.name)
            except AttributeError:
                object_type = str(packet.object_type)
            if ident not in self.objects:
                self._event(_('Bluetooth object detected: {kind}', kind=object_type))
            type_value = getattr(packet.object_type, 'value', None)
            self.objects[ident] = {'type': object_type, 'type_value': type_value,
                                   'rssi': int(packet.rssi), 'seen_at': time.monotonic()}

    def _on_cube_connection(self, client, packet):
        with self.lock:
            if not self._owns_packet_source(client):
                return
            factory_id = int(packet.factory_id)
            if getattr(packet.object_type, 'value', None) not in (1, 2, 3):
                return
            self.cube_diagnostics.append({'object_id': int(packet.object_id),
                                          'factory_id': factory_id,
                                          'type': int(packet.object_type.value),
                                          'connected': bool(packet.connected),
                                          'at': time.time()})
            ident = int(packet.object_id)
            if ident in (0, 1, 2):
                self.cube_slots.observe(ident, factory_id, bool(packet.connected), int(packet.object_type.value))
            previous = self.cube_reported_slots.get(ident)
            replacement = bool(packet.connected and previous is not None and previous != factory_id)
            report = {'object_id': ident, 'factory_id': factory_id,
                      'type': int(packet.object_type.value), 'connected': bool(packet.connected),
                      'replacement': replacement, 'previous_factory_id': previous if replacement else None,
                      'at': time.time()}
            self.cubes_multi_reports.append(report)
            current = self.cube_connections.get(ident, {})
            changed = (not current or current.get('factory_id') != factory_id
                       or current.get('type') != str(packet.object_type.name)) if packet.connected else (
                           bool(current) and current.get('factory_id') == factory_id)
            if self.cubes_multi_diagnostic or (replacement and bool(current)) or changed:
                state = _('connected') if packet.connected else _('disconnected')
                self._event(_('Cube replacement: object_id={object_id}, factory_id={factory_id}, {state}, '
                              'previous factory_id={previous}', object_id=ident, factory_id=factory_id, state=state,
                              previous=previous) if replacement else
                            _('Cube report: object_id={object_id}, factory_id={factory_id}, {state}',
                              object_id=ident, factory_id=factory_id, state=state), category='cubes.multi')
            if (packet.connected and self.program.active and self.program.preparation
                    and self.program.preparation.get('blink_until') is not None
                    and (ident, factory_id) in self.program.cubes.values()
                    and current.get('factory_id') == factory_id
                    and current.get('type') == str(packet.object_type.name)):
                return
            if (packet.connected and self._preparing_game()
                    and self.game_preparation['state'] == 'blinking'
                    and self.game_preparation['cubes'].get(ident) == factory_id
                    and current.get('factory_id') == factory_id):
                return
            if (packet.connected and self.game.active and isinstance(self.game, MemoireCubesGame)
                    and current.get('factory_id') == factory_id
                    and current.get('type') == str(packet.object_type.name)):
                # Repeated connection reports must not replace a Memory cue with the chosen colour.
                return
            if packet.connected:
                self.cube_reported_slots[ident] = factory_id
                if replacement:
                    self.cubes_multi_confirmed = False
                    self.cubes_multi_result = _('Cube replaced: run the three-cube check again.')
                if (self._game_owns_cube(ident) and self.game.active
                        and self.cube_connections.get(int(packet.object_id), {}).get('factory_id') != factory_id):
                    # The physical slot already changed: never restore its old colour to the newcomer.
                    if isinstance(self.game, MemoireCubesGame):
                        self.game_saved_lights = [saved for saved in self.game_saved_lights if saved[0] != ident]
                    self._stop_game(_('The cube changed.'))
                if self.cube_connections.get(int(packet.object_id), {}).get('factory_id') != factory_id:
                    if self.program.active and (any(slot == int(packet.object_id) for slot, _ in self.program.cubes.values())
                            or self.program.cube and self.program.cube[0] == int(packet.object_id)):
                        self._stop_program(_("The sequence's cube changed."))
                    self.cube_tap_timestamps.pop(int(packet.object_id), None)
                    self.cube_moved_at.pop(int(packet.object_id), None)
                    self.cube_gestures.forget(int(packet.object_id))
                name = self._cube_name(packet.object_type.name)
                color = self.cube_colors.get(name, self.cube_slot_colors.get(int(packet.object_id), 'off'))
                self.cube_connections[int(packet.object_id)] = {'factory_id': factory_id,
                                                                'type': str(packet.object_type.name),
                                                                'battery_raw': None, 'color': color}
                self._cube_gesture_stream_tick()
                try:
                    self._cube_light(int(packet.object_id), color)
                except Exception:
                    pass
                if (name := self._cube_name(packet.object_type.name)) is not None:
                    self.world.connection(name, True)
                    self._discover_cube(name)
                self._event(_('Cube connected'))
            else:
                current = self.cube_connections.get(int(packet.object_id))
                if current and current['factory_id'] != factory_id:
                    return
                if self.program.active and (any(slot == int(packet.object_id) for slot, _ in self.program.cubes.values())
                            or self.program.cube and self.program.cube[0] == int(packet.object_id)):
                    self._stop_program(_("The sequence's cube disconnected."))
                if self.game.active and self._game_owns_cube(ident):
                    self._stop_game(_('Cube disconnected: game interrupted.')
                                    if isinstance(self.game, MemoireCubesGame) else _('Cube disconnected.'))
                if current and (name := self._cube_name(current['type'])) is not None:
                    self.world.connection(name, False)
                self.cube_connections.pop(int(packet.object_id), None)
                self.cube_moved_at.pop(int(packet.object_id), None)
                self.cube_blinks.pop(int(packet.object_id), None)
                self.cube_tap_timestamps.pop(int(packet.object_id), None)
                self.cube_accel_streams.discard(int(packet.object_id))
                self.cube_pending_moves.pop(int(packet.object_id), None)
                self.cube_shake_until.pop(int(packet.object_id), None)
                self.cube_gestures.forget(int(packet.object_id))
                self._event(_('Cube disconnected'))
            if not self._three_distinct_cubes():
                if self.cubes_multi_confirmed:
                    self.cubes_multi_result = _('Simultaneous connection lost: run the three-cube check again.')
                self.cubes_multi_confirmed = False
            diagnostic = self.cubes_multi_diagnostic
            if diagnostic and packet.connected and factory_id == diagnostic['pending']:
                diagnostic['pending'] = None
            self._cube_connection_tick(time.monotonic())
            if not packet.connected and not self.cube_connections and self.cube_connect_pending:
                factory, kind, _slot = self.cube_connect_pending
                self.cube_connect_pending = None
                try:
                    self._request_cube_connection(self.client, factory, kind, preferred_slot=1)
                except Exception:
                    self._event(_('Cannot change cube: connection request not sent.'),
                                category='cubes.multi')

    def _game_owns_cube(self, ident):
        if isinstance(self.game, MemoireCubesGame):
            return type(ident) is int and ident in self.game_cubes
        return ident == self.game.object_id

    CUBE_SHAKE_GRACE_S = .8  # PROVISIONAL: allow accel reversals after ObjectMoved.

    def _game_input(self, method, ident, now, *args):
        """Route supported inputs for the selected cube; isolate packet callbacks."""
        ready_tap = (self.game_preparation and isinstance(self.game, CacheCacheGame)
                     and method == 'tap' and self.game.state in ('counting', 'waiting_ready'))
        if (not self.game.active or not self._game_owns_cube(ident)
                or not ready_tap and not callable(getattr(self.game, method, None))):
            return False
        try:
            self._game_tick(now, advance=False)
            if not self.game.active:
                return False
            before = self.game.state
            if ready_tap:
                self.game.ready(now)
            elif isinstance(self.game, MemoireCubesGame):
                if self.cube_connections.get(ident, {}).get('factory_id') != self.game_cubes.get(ident):
                    self._stop_game(_('The cube changed.'))
                    return False
                getattr(self.game, method)(self.game_cubes[ident], *args, now)
            else:
                getattr(self.game, method)(ident, *args, now)
            meaningful = (ready_tap or method == 'cube_moved' and self.game_name == 'cache_cache'
                          and before in ('counting', 'waiting_ready', 'searching')
                          or method == 'gesture' and self.game_name == 'reveille_moi'
                          and before == 'sleeping' and self.game.state == 'waking'
                          or method == 'tap' and self.game_name in ('suite_couleurs', 'memoire_cubes') and before == 'input'
                          or method == 'tap' and self.game_name == 'feu_vert' and before in ('waiting', 'ready'))
            if meaningful:
                self.game_had_input = True
                self.game_shared |= bool(self._people_present(now) or self._face_in_view(now))
            if self.game_name == 'feu_vert':
                if self.game.state != before:
                    self._apply_game_light()
            else:
                self._dispatch_game_actions(now)
            return True
        except Exception:
            self._stop_game(_('Error receiving a game input: game stopped.'))
            return False

    def _on_cube_signal(self, client, packet):
        with self.lock:
            if not self._owns_packet_source(client) or int(packet.object_id) not in self.cube_connections:
                return
            now = time.monotonic()
            ident = int(packet.object_id)
            self._feed_cube_gestures(packet, now)
            from pycozmo.protocol_encoder import ObjectTapped, ObjectMoved
            game_input = self.game.active and self._game_owns_cube(ident)
            if isinstance(packet, (ObjectTapped, ObjectMoved)) and not game_input:
                if now - self.cube_signal_at > 2:
                    self._event(_('Cube handled'))
                if isinstance(packet, ObjectMoved):
                    # Repeated moves cannot postpone E4 forever.
                    if now >= self.cube_shake_until.get(ident, 0):
                        self.cube_pending_moves.setdefault(ident, now + self.CUBE_SHAKE_GRACE_S)
                else:
                    self.cube_signal_at = now
                    self._accept_game_invitation(now)
            if isinstance(packet, ObjectMoved):
                self.cube_moved_at[int(packet.object_id)] = now
                self._world_cube_moved(int(packet.object_id), now)
                if (int(packet.object_id) == self._target_cube_id() and self.cube_play is None
                        and self.fw_dock is None and self.put_down_run is None):
                    self.cube_seen = None
                if game_input:
                    self._game_input('cube_moved', ident, now)
                    # Wake Me Up (`reveille_moi`) uses the recognizer, not the unmeasured fallback.
            if isinstance(packet, ObjectTapped):
                ident, timestamp = int(packet.object_id), int(packet.timestamp)
                previous = self.cube_tap_timestamps.get(ident)
                # uint32 serial arithmetic: reject duplicates, older messages
                # and the ambiguous half-range; accept normal counter wrap.
                if previous is None or 0 < (timestamp - previous) % 2**32 < 2**31:
                    self.cube_tap_timestamps[ident] = timestamp
                    self._game_input('tap', ident, now)
                    if self.program.active:
                        self._program_tick(now, advance=False)
                        if (self.program.active and self.program.current
                                and self.program.current['op'] == 'wait_tap'
                                and ident == self.program.cube[0]):
                            self._complete_program_step('tap_received')
            if self.brain.enabled and self.searching and not game_input and isinstance(packet, (ObjectTapped, ObjectMoved)):
                self._stop_search(_('Cube handled'))

    GAME_INVITATION_TAP_S = 30.0   # a tap on a cube this soon after "shall we play?" means yes

    def _accept_game_invitation(self, now):
        invitation, self.game_invitation = self.game_invitation, None
        if not invitation or now > invitation[1] or not self.client or self.lifecycle != 'awake':
            return
        try:
            self._prepare_game(invitation[0], now)
            self._event(_('Game started by a tap on the cube'))
        except (ValueError, RobotError):
            pass

    def _make_cube_gestures(self):
        try:
            return CubeGestureRecognizer(thresholds_file=self.gesture_thresholds)
        except (OSError, ValueError) as error:
            recognizer = CubeGestureRecognizer()
            recognizer.validation['fichier'] = str(error)
            self._event(_('Cube thresholds unreadable: provisional default values. {error}', error=str(error)))
            return recognizer

    def _feed_cube_gestures(self, packet, now):
        fields = {key: getattr(packet, key) for key in ('object_id', 'axis', 'axis_of_accel',
                  'accel_x', 'accel_y', 'accel_z') if hasattr(packet, key)}
        for event in self.cube_gestures.feed(type(packet).__name__, fields, now):
            ident, gesture = event['cube'], event['geste']
            if self.game.active and self._game_owns_cube(ident):
                self._game_input('gesture', ident, now, gesture)
                continue
            if self.cube_play is not None and ident == self._target_cube_id():
                continue
            if gesture == 'secoue':
                self.cube_shake_until[ident] = now + self.brain.CUBE_COOLDOWN
                self.cube_pending_moves.pop(ident, None)
                if self.cube_search is not None and not self.cube_search.get('game'):
                    self._stop_cube_search(_('The cube was shaken'))
                self.cube_shaken_at = now
            elif gesture not in ('tape',):
                # Additional labels are emitted only by a validated thresholds report.
                from .banc_analyse import GESTURE_LABELS
                name = self._cube_name(self.cube_connections.get(ident, {}).get('type'))
                if name:
                    if self.brain.enabled and self.lifecycle == 'awake':
                        self._queue_world_change(name, _('Cube {number} was {gesture}.',
                                                 number=name[-1], gesture=i18n._(GESTURE_LABELS[gesture])), now)

    def _on_cube_radio_fact(self, client, packet):
        """Keep radio facts independently from the gated physical gesture labels."""
        with self.lock:
            if not self._owns_packet_source(client):
                return
            if int(packet.object_id) not in self.cube_connections:
                return
            now = time.monotonic()
            self._feed_cube_gestures(packet, now)
            name = self._cube_name(self.cube_connections.get(int(packet.object_id), {}).get('type'))
            if name is None:
                return
            if hasattr(packet, 'axis'):
                self.world.up_axis(name, getattr(packet.axis, 'name', None), now)
            else:
                self.world.stopped(name, now)
                self._game_input('cube_at_rest', int(packet.object_id), now)
            if not self.brain.enabled or self.lifecycle != 'awake':
                self._world_changes_tick()

    def _cube_light(self, object_id, color, *, temporary=False):
        from .cube_lights import cube_light_state
        self.client.set_cube_lights(object_id, (cube_light_state(color),) * 4)
        self.cube_blinks.pop(object_id, None)
        if not temporary:
            self.cube_slot_colors[object_id] = color
        if object_id in self.cube_connections:
            self.cube_connections[object_id]['color'] = color

    CUBE_BLINK_S = 2.0

    def _cube_blink(self, object_id, now):
        """Blink the cube in its colour for a moment, then give it its colour back."""
        from .cube_lights import cube_blink_state
        light = cube_blink_state(self.cube_connections[object_id].get('color', 'off'))
        self.client.set_cube_lights(object_id, (light,) * 4)
        self.cube_blinks[object_id] = now + self.CUBE_BLINK_S

    def _cube_blink_tick(self, now):
        for object_id, until in list(self.cube_blinks.items()):
            if now < until:
                continue
            self.cube_blinks.pop(object_id, None)
            if object_id in self.cube_connections and self.client:
                try:
                    self._cube_light(object_id, self.cube_connections[object_id].get('color', 'off'))
                except Exception:
                    pass

    def _apply_game_light(self):
        if self.game_name != 'feu_vert':
            self._dispatch_game_actions(time.monotonic())
            return
        try:
            self._cube_light(self.game.object_id, self.game.color, temporary=True)
        except Exception:
            if self.game.active:
                self._stop_game(_('Cannot send the lights.'))
            else:
                self.game_light_error = _('Cube switch-off not sent.')
                self.game.reason += ' ' + self.game_light_error

    def _stop_game(self, reason):
        self._cancel_game_preparation(reason)
        if not self.game.active:
            return
        self.game.cancel(reason)
        self.game_generation += 1
        self.brain_generation += 1
        if self.game_name != 'feu_vert':
            self._stop_cube_search()
            if self.client:
                try:
                    self.client.cancel_anim()
                    self.motion.halt(self.client)
                except Exception:
                    pass
            self.drive_deadline = 0
            # Cancel cues are cleanup only: never launch a reaction worker.
            actions = self.game.drain_actions()
            if any(a['type'] in ('open_eyes', 'reset_expression') for a in actions):
                self._reset_game_eyes()
        self._event(_('{game}: {reason}', game=i18n._(self.GAME_NAMES[self.game_name]), reason=reason))
        if (self.client and self.client.conn.state == self.client.conn.CONNECTED
                and (self.game_saved_lights or self.game.object_id in self.cube_connections)):
            try:
                self._restore_game_light()
            except Exception:
                self.game_light_error = _('Cube switch-off not sent.')
                if self.game_name == 'feu_vert':
                    self.game.reason += ' ' + self.game_light_error

    GAME_TYPES = {'cache_cache': CacheCacheGame,
                  'suite_couleurs': SuiteCouleursGame, 'memoire_cubes': MemoireCubesGame}
    # The simplified UI uses game_play; historical game_start stays compatible.
    PLAYABLE_GAMES = ('feu_vert', 'memoire_cubes')
    # Invitations only; explicit commands remain available at every stage.
    SOCIAL_GAMES_BY_STAGE = {'bebe': (), 'enfant': (), 'adulte': ('memoire_cubes',)}

    def _set_cube_accel(self, c, ident, enable):
        if (ident in self.cube_accel_streams) == enable:
            return
        from pycozmo.protocol_encoder import StreamObjectAccel
        try:
            c.conn.send(StreamObjectAccel(object_id=ident, enable=enable))
        except Exception:
            return
        if enable:
            self.cube_accel_streams.add(ident)
        else:
            self.cube_accel_streams.discard(ident)

    def _cube_gesture_stream_tick(self):
        if (not self.client or self.phase != 'connected'
                or self.client.conn.state != self.client.conn.CONNECTED):
            return
        needed = (self.lifecycle == 'awake' and 'secoue' in self.cube_gestures.enabled
                  and (self.brain.enabled or self.game.active and self.game_name == 'reveille_moi'))
        for ident in self.cube_connections:
            self._set_cube_accel(self.client, ident, needed and (
                self.brain.enabled or ident == self.game.object_id))

    def _save_game_light(self, ident):
        self.game_saved_light = (ident, self.cube_connections[ident].get(
            'color', self.cube_slot_colors.get(ident, 'off')))

    def _restore_game_light(self):
        saved_multi, self.game_saved_lights = self.game_saved_lights, []
        for ident, factory, color in saved_multi:
            if self.client and self.cube_connections.get(ident, {}).get('factory_id') == factory:
                name = self._cube_name(self.cube_connections[ident]['type'])
                try:
                    self._cube_light(ident, self.cube_colors.get(name, color), temporary=True)
                except Exception:
                    self.game_light_error = _('A cube colour was not restored.')
        saved, self.game_saved_light = self.game_saved_light, None
        if saved and self.client and saved[0] in self.cube_connections:
            ident, color = saved
            name = self._cube_name(self.cube_connections[ident]['type'])
            self._cube_light(ident, self.cube_colors.get(name, color), temporary=True)

    def _reset_game_eyes(self):
        """One silent frame, no animation worker, before a lifecycle transition."""
        if not self.client or self.phase != 'connected' or self.lifecycle != 'awake':
            return
        try:
            from pycozmo.protocol_encoder import DisplayImage
            from pycozmo.image_encoder import ImageEncoder
            from .sequences import procedural_image
            self.client.conn.send(DisplayImage(image=bytes(ImageEncoder(procedural_image()).encode())))
        except Exception:
            pass

    GAME_PREPARATION_S = 20.0

    def _preparing_game(self):
        return self.game_preparation is not None and self.game_preparation['state'] in (
            'searching', 'connecting', 'blinking')

    def _restore_preparation_lights(self):
        preparation = self.game_preparation
        saved, preparation['lights'] = preparation.get('lights', []), []
        restored = True
        for ident, factory, color in saved:
            self.cube_blinks.pop(ident, None)
            if self.cube_connections.get(ident, {}).get('factory_id') == factory and self.client:
                try:
                    self._cube_light(ident, color, temporary=True)
                except Exception:
                    restored = False
        return restored

    def _cancel_game_preparation(self, message, *, failed=False):
        if not self._preparing_game():
            return
        self.game_preparation.update(state='failed' if failed else 'cancelled', message=message)
        self._restore_preparation_lights()
        self.cube_connect_pending = None
        self._release_cube_reservations()
        if not failed:
            self.game_preparation = None

    def _prepare_game(self, name, now, level='auto'):
        if not isinstance(name, str) or name not in self.PLAYABLE_GAMES:
            raise ValueError(_('Unknown game.'))
        if name == 'feu_vert' and level != 'auto' and (type(level) is not int or not 0 <= level <= 3):
            raise ValueError(_('Choose a difficulty from 0 to 3, or automatic.'))
        if self.game.active or self._preparing_game() or self.cube_play is not None or self.cube_search is not None:
            raise RobotError(_('A game is already running: stop it before playing again.'))
        self._stop_search(_('Preparing the game'))
        self._stop_companion(_('Preparing the game'))
        self.autonomy, self.drive_deadline = False, 0
        self.client.cancel_anim()
        self.motion.halt(self.client)
        self._restore_gift_lights()
        self.cube_connect_pending = None
        self._release_cube_reservations()
        self.game_light_error = None
        self.game_preparation = {'name': name, 'state': 'searching',
                                 'message': _('Looking for the cubes…'), 'deadline': now + self.GAME_PREPARATION_S,
                                 'lights': [], 'cubes': {}, 'level': level}
        self._game_preparation_tick(now)

    def _game_preparation_tick(self, now):
        if not self._preparing_game():
            return
        preparation = self.game_preparation
        c = self.client
        if (self.motion.stop_latched or not c or self.phase != 'connected'
                or c.conn.state != c.conn.CONNECTED or self.state_at is None
                or now - self.state_at >= self.TELEMETRY_TIMEOUT):
            self._cancel_game_preparation(_("Preparation stopped: check Cozmo's connection."))
            return
        if self.lifecycle != 'awake' or c.robot_status & (0x8 | 0x20 | 0x4000):
            self._cancel_game_preparation(_('Put Cozmo down flat, awake and away from edges.'))
            return
        if preparation['state'] == 'blinking':
            if any(self.cube_connections.get(radio_slot, {}).get('factory_id') != factory
                   for radio_slot, factory in preparation['cubes'].items()):
                self._restore_preparation_lights()
                preparation.update(state='searching', cubes={})
            elif now >= preparation['blink_until']:
                if not self._restore_preparation_lights():
                    self._cancel_game_preparation(_('Lights unavailable. Try playing again.'), failed=True)
                    return
                preparation.update(state='ready', message=_('Your turn!'))
                try:
                    # Internal dispatch keeps Stop latched and preserves legacy starts.
                    if self.motion.stop_latched:
                        self.game_preparation = None
                        return
                    self._command('game_start', {'game': preparation['name'],
                                  'object_id': next(iter(preparation['cubes'])),
                                  'level': preparation['level']}, _user=False)
                except Exception as exc:
                    message = str(exc) if isinstance(exc, (RobotError, ValueError)) else (
                        _('Cannot start. Check the cubes, then try again.'))
                    self._stop_game(message)
                    preparation.update(state='failed', message=message)
                return
            else:
                return
        memory = preparation['name'] == 'memoire_cubes'
        multi = self._cubes_multi_snapshot(now)
        if now >= preparation['deadline']:
            missing = next((cube['number'] for cube in multi['cubes'] if not cube['connected']), 1)
            self._cancel_game_preparation(_('Cube {number} is asleep. Shake it, then touch Try again.', number=missing), failed=True)
            return
        enough = self._three_distinct_cubes() if memory else bool(self.cube_connections)
        if enough:
            self._release_cube_reservations()
            if memory:
                self.cubes_multi_confirmed = True
            chosen = sorted(self.cube_connections) if memory else [min(self.cube_connections)]
            preparation['cubes'] = {radio_slot: self.cube_connections[radio_slot]['factory_id'] for radio_slot in chosen}
            preparation['lights'] = [(radio_slot, self.cube_connections[radio_slot]['factory_id'],
                                      self.cube_connections[radio_slot].get('color', 'off')) for radio_slot in chosen]
            preparation.update(state='blinking', message=_('Use the blinking cubes.') if memory
                               else _('Use the blinking cube.'), blink_until=now + self.CUBE_BLINK_S)
            try:
                for radio_slot in chosen:
                    self._cube_blink(radio_slot, now)
            except Exception:
                self._cancel_game_preparation(_('Cannot blink. Try playing again.'), failed=True)
            return
        missing = [cube['number'] for cube in multi['cubes'] if not cube['connected']]
        # Prefer a detected identity; absent cubes can advertise after being shaken.
        candidates = [(factory, obj) for factory, obj in self.objects.items()
                      if obj.get('type_value') in missing and now - obj['seen_at'] < 30]
        candidates.sort(key=lambda item: (self.cube_attempts.get(item[0], -1e9),
                                          item[0] not in self.saved_cubes, item[1]['type_value'], item[0]))
        number = missing[0] if memory or not candidates else candidates[0][1]['type_value']
        message = _('Shake cube {number} to wake it up.', number=number)
        preparation.update(state='searching', message=message)
        if any(radio_slot not in self.cube_slots.connected for radio_slot in self.cube_slots.reserved):
            preparation['state'] = 'connecting'
            return
        # Retry after the normal connection timeout; one request at a time avoids replacement.
        for factory, obj in candidates:
            if now - self.cube_attempts.get(factory, -1e9) < self.CUBE_CONNECT_TIMEOUT_S:
                continue
            try:
                self._request_cube_connection(c, factory, obj['type_value'], now=now)
                preparation.update(state='connecting', message=_('Connecting cube {number}… {hint}',
                                                                  number=obj['type_value'], hint=message))
            except Exception:
                self._cancel_game_preparation(_('Cannot connect the cube. Try playing again.'), failed=True)
            break

    def _start_game(self, name, ident, now):
        if self.game.active:
            raise RobotError(_('A game is already running: stop it before starting another.'))
        if not isinstance(name, str) or name not in self.GAME_TYPES:
            raise ValueError(_('Unknown game.'))
        if name == 'memoire_cubes':
            multi = self._cubes_multi_snapshot(now)
            missing = [str(cube['number']) for cube in multi['cubes'] if not cube['connected']]
            if missing:
                raise RobotError(_('Memory needs three connected cubes. Missing cubes: {cubes}.', cubes=', '.join(missing)))
            if not multi['confirmed']:
                raise RobotError(_('The three cubes must be confirmed: run the three-cube check.'))
            ident = multi['cubes'][0]['object_id']
        if type(ident) is not int:
            raise ValueError(_('Choose a connected cube.'))
        if problem := self._game_problem(now, object_id=ident):
            raise RobotError(problem)
        if name == 'cache_cache' and self._marker_catalog_loaded() is None:
            raise RobotError(_('Marker catalog unavailable to look for the cube.'))
        self.game_people = self._people_present(now)
        self.game_shared = bool(self.game_people or self._face_in_view(now))
        self.game_had_input = False
        self._restore_gift_lights()
        self.game_cubes = {}
        self.game_saved_lights = []
        if name == 'memoire_cubes':
            self.game_saved_light = None
            self.game_cubes = {cube['object_id']: cube['factory_id'] for cube in multi['cubes']}
            self.game_saved_lights = [(radio_id, factory, self.cube_connections[radio_id].get('color', 'off'))
                                      for radio_id, factory in self.game_cubes.items()]
        else:
            self._save_game_light(ident)
        self._stop_search(_('{game} game', game=i18n._(self.GAME_NAMES[name])))
        self._stop_companion(_('{game} game', game=i18n._(self.GAME_NAMES[name])))
        self.autonomy, self.drive_deadline = False, 0
        self.client.cancel_anim()
        self.motion.halt(self.client)
        self.game_name, self.game = name, self.GAME_TYPES[name]()
        self.game_recorded, self.game_light_error = False, None
        self.game_generation += 1
        stage = self.stage_behavior.stage if self.stage_behavior else 'bebe'
        if name == 'memoire_cubes':
            self.game.start(list(self.game_cubes.values()), now, stage=stage,
                            colors={factory: color for _, factory, color in self.game_saved_lights})
        else:
            self.game.start(ident, now, stage=stage)
        self.cube_signal_at = 0.0
        self.cube_shaken_at = None
        self.cube_pending_moves.clear()
        if name == 'cache_cache':
            self._set_camera(self.client, True)
        self._dispatch_game_actions(now)
        self._event(_('{game}: game started', game=i18n._(self.GAME_NAMES[name])))

    def _dispatch_game_actions(self, now, *, body_shake=False):
        if self.game_name == 'feu_vert':
            return
        reactions = {'close_eyes': 'game_sleep', 'open_eyes': 'game_reset', 'sleep': 'game_sleep',
                     'wake': 'game_wake', 'reset_expression': 'game_reset', 'celebrate': 'game_win',
                     'encourage': 'game_encourage', 'give_up_kindly': 'game_encourage',
                     'playful_grumble': 'game_grumble', 'hint_request': 'game_look'}
        for action in self.game.drain_actions():
            kind = action['type']
            if kind == 'light':
                try:
                    ident = self.game.object_id
                    if isinstance(self.game, MemoireCubesGame):
                        ident = next((radio_id for radio_id, factory in self.game_cubes.items()
                                      if factory == action['cube_id']
                                      and self.cube_connections.get(radio_id, {}).get('factory_id') == factory), None)
                        if ident is None:
                            self._stop_game(_('Memory cube disconnected: game interrupted.'))
                            return
                    self._cube_light(ident, action['color'], temporary=True)
                except Exception:
                    self._stop_game(_('Cannot send the lights.'))
                    return
            elif kind in ('stop', 'stop_search'):
                self._stop_cube_search()
                self.drive_deadline = 0
                if self.client:
                    self.motion.halt(self.client)
            elif kind == 'search':
                # The session owns the protected plan after the initial request.
                if self.cube_search is None:
                    self._start_cube_search(self.client, now, game=True)
            elif kind in reactions and self.client:
                self._companion_react('game_body_wake' if body_shake and kind == 'wake'
                                      else reactions[kind], self.client, now)
            # count/snore/input_accepted are represented by the current phase;
            # simulated sleep never changes the lifecycle or disables Stop.

    def _record_game(self, now):
        if self.game_recorded:
            return
        self.game_recorded = True
        snapshot = self.game.snapshot()
        score = snapshot['score']
        people = self.game_people | self._people_present(now)
        data = {'jeu': self.game_name, 'score': score, 'manches': len(self.game.results),
                'niveau': snapshot['level'], 'gagne': score > 0}
        if people:
            data['personnes_reconnues'] = len(people)
        if score > 0:
            self._camera_reward('win', now)
        self._mood_event('jeu_gagne' if score > 0 else 'jeu_perdu')
        self._remember('jeu_fini' if self.game_shared and self.game_had_input else 'jeu_solo',
                       subject=next(iter(people)) if len(people) == 1 else None, data=data)
        if self.game_shared and self.game_had_input:
            self._positive_social(now)
        self._event(_('{game} finished: {score}', game=i18n._(self.GAME_NAMES[self.game_name]), score=score))
        self._stop_cube_search()
        self._restore_game_light()

    GAME_FALL_SECONDS = .5          # provisional

    def _game_problem(self, now, object_id=None):
        c = self.client
        if (not c or self.phase != 'connected' or c.conn.state != c.conn.CONNECTED
                or self.state_at is None or now - self.state_at >= self.TELEMETRY_TIMEOUT):
            return _('Link or telemetry lost.')
        if object_id is None and isinstance(self.game, MemoireCubesGame):
            if (not self.cubes_multi_confirmed or len(self.game_cubes) != 3
                    or any(self.cube_connections.get(radio_id, {}).get('factory_id') != factory
                           for radio_id, factory in self.game_cubes.items())):
                return _('Memory cube disconnected or replaced: game interrupted.')
        elif (self.game.object_id if object_id is None else object_id) not in self.cube_connections:
            return _('Cube disconnected.')
        if self.lifecycle != 'awake':
            return _('Game interrupted: Cozmo only plays when awake.')
        # Holding or moving Cozmo is part of playing: these games command no wheels
        # and clips still go through the common motion protection. Only a lasting
        # fall stops them (the flag also flickers when he is moved briskly).
        # Cache-cache, no longer offered, searches on its wheels and stays strict.
        falling = bool(c.robot_status & 0x20)
        if isinstance(self.game, CacheCacheGame) and object_id is None:
            if c.robot_status & (0x8 | 0x20 | 0x4000):
                return _('Game interrupted: robot picked up or edge detected.')
        elif falling and object_id is not None:
            return _('Put Cozmo down to play.')
        if not falling:
            self.game_falling_since = None
        elif self.game_falling_since is None:
            self.game_falling_since = now
        elif now - self.game_falling_since >= self.GAME_FALL_SECONDS:
            return _('Game interrupted: Cozmo is falling.')
        if 0 < c.battery_voltage < self.low_battery_voltage:
            return _('Low battery: game stopped.')
        return None

    def _game_snapshot(self):
        snapshot = self.game.snapshot()
        if isinstance(self.game, SuiteCouleursGame):
            snapshot['max_length'] = snapshot['total_rounds']
        if isinstance(self.game, MemoireCubesGame):
            for number, cube in enumerate(snapshot['cubes'], 1):
                ident = next((radio_id for radio_id, factory in self.game_cubes.items()
                              if factory == cube['factory_id']), None)
                current = self.cube_connections.get(ident, {})
                cube['object_id'] = ident
                cube['connected'] = current.get('factory_id') == cube['factory_id']
                cube['number'] = number
        return snapshot

    def _positive_social(self, now):
        """Only attribute praise/play to recognized people actually in view."""
        if self._face_in_view(now):
            for label in self._labels_in_view(now):
                self.positive_social[label] = now

    def _gift_show(self, c, now, person):
        self.gift_person = person
        self._companion_react('gift_show', c, now, {'nom': person})

    def _restore_gift_lights(self):
        saved, self.gift_lights = self.gift_lights, None
        if saved is None or self.client is None:
            return
        for ident, factory, color in saved['cubes']:
            if self.cube_connections.get(ident, {}).get('factory_id') == factory:
                name = self._cube_name(self.cube_connections[ident]['type'])
                try:
                    self._cube_light(ident, self.cube_colors.get(name, color), temporary=True)
                except Exception:
                    self._event(_('Cube colour unavailable after the show'))

    def _answer_name(self, c, now):
        if not self._gaze_motor_safe(c, now):
            return False
        faces = [t for t, at in self.gaze_faces if now - at <= self.GAZE_FACE_MAX_AGE_S]
        point = max(faces, key=lambda t: (t.familiarity, bool(t.name))).point if faces else (.3, .5)
        if self.reactive_face is not None:
            self.reactive_face.set_gaze({'parameters': regard.face_parameters(point)}, now)
        if self._turn_safe(now):
            current = math.degrees(c.head_angle.radians)
            offset = max(-regard.MAX_HEAD_DEG, min(regard.MAX_HEAD_DEG,
                         (1 - 2 * point[1]) * regard.MAX_HEAD_DEG)) if faces else self.NAME_HEAD_NUDGE_DEG
            self.motion.head('compagnon', c, math.radians(max(self.GAZE_HEAD_MIN_DEG, min(self.GAZE_HEAD_MAX_DEG, current + offset))))
            self._note_gaze_follower('head', now)
            self.last_auto_move = now
        if not faces:
            self.name_focus_until = 0.0
            self.name_look_until, self.name_look_step = now + self.NAME_LOOK_S, None
        else:
            self.name_look_until, self.name_look_step = 0.0, None
            self.name_focus_until = now + self.NAME_LOOK_S
            self.gaze_state = regard.GazeState()
        self._companion_react('called_by_name', c, now)
        return True

    def _game_tick(self, now, advance=True):
        self._cube_connection_tick(now)
        self._cubes_diagnostic_tick(now)
        self._game_preparation_tick(now)
        self._cube_gesture_stream_tick()
        self._world_changes_tick()
        if not self.game.active:
            return
        self.game_people |= self._people_present(now)
        self.game_shared |= bool(self.game_people or self._face_in_view(now))
        problem = self._game_problem(now)
        if problem:
            self._stop_game(problem)
            return
        before = self.game.state
        if advance:
            self.game.tick(now)
        if self.game_name != 'feu_vert':
            self._dispatch_game_actions(now)
            if self.game.state == 'finished':
                self._record_game(now)
            return
        if self.game.state != before:
            self._apply_game_light()
            if self.game.state == 'finished':
                self._event(_('Green Light finished: {score}/6', score=self.game.snapshot()['score']))
                if len(self.game.results) == self.game.ROUNDS:
                    self.progress.record(self.game.level, self.game.results, self.game.automatic)
                    score = self.game.snapshot()['score']
                    if score >= 4:
                        self._camera_reward('win', now)
                    self._mood_event('jeu_gagne' if score >= 4 else 'jeu_perdu')
                    # Who played (B1): the person as subject when one was recognized, their number, never names.
                    people = self.game_people | self._people_present(now)
                    data = {'jeu': 'feu_vert', 'score': score, 'manches': self.game.ROUNDS,
                            'niveau': self.game.level, 'gagne': score >= 4}
                    if people:
                        data['personnes_reconnues'] = len(people)
                    self._remember('jeu_fini', subject=next(iter(people)) if len(people) == 1 else None, data=data)
                    if self.game_shared and self.game_had_input:
                        self._positive_social(now)
                    self._restore_game_light()
                    # The game is over: say it, so nobody has to look at the screen.
                    self._companion_react('game_finish_win' if score >= 4 else 'game_finish_lose', self.client, now)

    def _program_problem(self, now, plan, cube, camera_start=False, check_cube=True, *, starting=False):
        c = self.client
        if (not c or self.phase != 'connected' or c.conn.state != c.conn.CONNECTED
                or self.state_at is None or now - self.state_at >= self.TELEMETRY_TIMEOUT):
            return (_('Connect Cozmo and wait for fresh telemetry before running this sequence.') if starting
                    else _('Sequence interrupted: link or telemetry lost.'))
        # Head, lift, lights, sounds and cube steps are safe on the charger (the
        # desk robot lives there); only wheel steps need it off the charger.
        if self.lifecycle != 'awake':
            return (_('Wait for Cozmo to wake up before running this sequence.') if starting
                    else _('Sequence stopped: Cozmo is no longer awake.'))
        if c.robot_status & (0x8 | 0x20):
            return (_('Put Cozmo down before running this sequence.') if starting
                    else _('Sequence stopped: Cozmo was picked up or is falling.'))
        if plan.drives and c.robot_status & (0x1000 | 0x2000):
            return (_('This sequence moves the wheels. Put Cozmo on the floor, away from edges, then run it again.') if starting
                    else _('Sequence stopped: Cozmo is on his charger. Put him on the floor, then run it again.'))
        if c.robot_status & 0x4000:
            return (_('Move Cozmo away from the edge before running this sequence.') if starting
                    else _('Sequence stopped: an edge was detected. Move Cozmo away from it before trying again.'))
        if 0 < c.battery_voltage < self.low_battery_voltage:
            return (_('Charge Cozmo before running this sequence.') if starting
                    else _('Sequence interrupted: low battery.'))
        if check_cube and plan.cube_required and (not cube or self.cube_connections.get(cube[0], {}).get('factory_id') != cube[1]):
            return _("The sequence's cube is unavailable.")
        if plan.face_required and not camera_start and (not self.vision or not self.camera_enabled
                                   or not self.face_time or now - self.face_time >= 2):
            return _('Turn on detection and wait for a recent image before this sequence.')
        return None

    def _cancel_program_animation(self, c):
        """Release cancelled sequence media even when AnimationEnded never arrives.

        PyCozmo clears the queues on cancel, but leaves playing_animation set until
        a firmware event. No new activity can own the controller under this lock.
        Only release the local busy flags after cancellation succeeds.
        """
        c.cancel_anim()
        controller = getattr(c, 'anim_controller', None)
        for key in ('playing_animation', 'streaming_animation', 'playing_audio'):
            if controller is not None and hasattr(controller, key):
                setattr(controller, key, False)

    def _restore_program_eyes(self, c):
        try:
            clear = getattr(c, 'clear_screen', None)
            if clear is not None:
                clear()
        finally:
            c.enable_procedural_face(True)

    def _cleanup_program(self):
        c = self.client
        self.drive_deadline = 0
        if not c:
            self.program.cleanup_errors.append(_('Robot unavailable for the final commands.'))
            return
        from pycozmo import lights
        actions = [(_('motors'), lambda: self.motion.halt(c)),
                   (_('animation'), lambda: self._cancel_program_animation(c)),
                   (_('eyes'), lambda: self._restore_program_eyes(c)),
                   (_('backpack lights'), lambda: c.set_all_backpack_lights(lights.off_light))]
        if self.program.preparation:
            from .studio_cubes import restore
            actions.append((_('cube preparation'), lambda: restore(self)))
            self.cube_connect_pending = None
            self._release_cube_reservations()
        cubes = set(self.program.cubes.values())
        if self.program.cube:
            cubes.add(self.program.cube)
        for slot, factory in cubes:
            self.cube_blinks.pop(slot, None)
            if self.cube_connections.get(slot, {}).get('factory_id') == factory:
                actions.append((_('cube'), lambda slot=slot: self._cube_light(slot, 'off')))
        for label, action in actions:
            try:
                action()
            except Exception as exc:
                self.program.cleanup_errors.append(_('{action}: {error}', action=label, error=str(exc)[:160]))

    def _stop_program(self, reason, failed=False):
        if self.program.active:
            self.program.stop(reason, failed)
            self._cleanup_program()
            self._event(reason)

    def _complete_program_step(self, evidence):
        self.program.complete_step(evidence)
        if not self.program.active:
            self._cleanup_program()
            self._event(_('Sequence finished: {name}', name=self.program.plan.name))

    def _program_speech(self, step, voice):
        # Synthesis must never block the watchdog or the emergency stop lock.
        try:
            audio = self.media.synthesize(step['text'], voice)
            if not audio or len(audio) > 450:
                raise ValueError(_('Sentence too long to say: shorten the text.'))
            with self.lock:
                if self.program.active and self.program.current is step:
                    self._program_tick(time.monotonic(), advance=False)
                    if not self.program.active:
                        return
                    self.client.enable_animations(True)
                    self.client.anim_controller.play_audio(audio)
                    self.program.current_detail['synthesizing'] = False
                    self.program.deadline = time.monotonic() + len(audio) / 30 + .1
        except Exception as exc:
            with self.lock:
                if self.program.active and self.program.current is step:
                    self._stop_program(_('Cannot speak: {error}', error=str(exc)[:160]), failed=True)

    def _program_tick(self, now, advance=True):
        if not self.program.active:
            return
        if self.motion.stop_latched:
            self._stop_program(_('Stop requested.'))
            return
        if self.program.preparation:
            from .studio_cubes import tick
            tick(self, now)
            return
        if any(self.cube_connections.get(slot, {}).get('factory_id') != factory
               for slot, factory in self.program.cubes.values()):
            self._stop_program(_("The sequence's cube is unavailable. Shake it, then run the sequence again."))
            return
        camera_start = (self.program.plan.uses('search_face')
                        and now - self.program.started_at < 2)
        problem = self._program_problem(now, self.program.plan, self.program.cube, camera_start)
        if problem:
            self._stop_program(problem)
            return
        if now - self.program.started_at >= MAX_SECONDS:
            self._stop_program(_('Maximum sequence length reached.'), failed=True)
            return
        try:
            current = self.program.current
            if current and (current['op'] in ('wait_tap', 'wait_face', 'search_face', 'head', 'lift')
                            or self.program.current_detail.get('synthesizing')) and now >= self.program.deadline:
                self._stop_program(_('Timed out on {step}.', step=current['op']), failed=True)
                return
            if not advance:
                return
            c = self.client
            if current:
                op = current['op']
                if op in ('head', 'lift'):
                    actual = math.degrees(c.head_angle.radians) if op == 'head' else c.lift_position.height.mm
                    target = current['degrees'] if op == 'head' else current['mm']
                    if self.state_at > self.program.step_at and math.isfinite(actual) and abs(actual - target) <= 2:
                        self._complete_program_step('position_observed')
                elif op in ('wait_face', 'search_face'):
                    if self.face_time >= self.program.step_at and self.faces and now - self.face_time < 1.2:
                        if op == 'search_face':
                            self.motion.wheels('sequence', c, 0, 0)
                            self.drive_deadline = 0
                        self._complete_program_step('face_observed')
                    elif op == 'search_face':
                        elapsed = now - self.program.step_at
                        # Alternate slow rotations and head positions, with a short wheel lease.
                        direction = 1 if int(elapsed / 2) % 2 == 0 else -1
                        if self._turn_safe(now):          # near a known edge: head only
                            self._require_motion(self.motion.wheels('sequence', c, -20 * direction, 20 * direction))
                            self.drive_deadline = now + .35
                        head = 30 if int(elapsed) % 2 == 0 else -10
                        if self.program.current_detail.get('search_head') != head:
                            self._require_motion(self.motion.head('sequence', c, math.radians(head)))
                            self.program.current_detail['search_head'] = head
                elif op == 'speech' and self.program.current_detail.get('synthesizing'):
                    pass
                elif op != 'wait_tap' and now >= self.program.deadline:
                    if op == 'drive':
                        self.motion.wheels('sequence', c, 0, 0)
                        self.drive_deadline = 0
                    if op == 'face':
                        c.enable_procedural_face(True)
                    self._complete_program_step('elapsed')
                return
            step = self.program.begin_step(now)
            op = step['op']
            if op in ('cube', 'wait_tap') and self.program.cubes:
                self.program.cube = self.program.cubes[step.get('cube')]
            self.program.deadline = now + step.get('ms', 3000) / 1000
            if op in ('if', 'set', 'change'):
                observations = {}
                if op == 'if':
                    getters = {'battery_voltage': lambda: c.battery_voltage if c.battery_voltage > 0 else None,
                               'head_deg': lambda: math.degrees(c.head_angle.radians),
                               'lift_mm': lambda: c.lift_position.height.mm,
                               'face_visible': lambda: int(bool(self.faces)) if (self.vision and self.camera_enabled
                                                        and self.face_time and now - self.face_time < 2) else None}
                    for operand in (step['condition']['left'], step['condition']['right']):
                        if isinstance(operand, dict) and 'sensor' in operand:
                            name = operand['sensor']
                            observations[name] = getters[name]()
                self._complete_program_step(self.program.execute_control(observations))
            elif op == 'drive':
                self._require_motion(self.motion.wheels('sequence', c, step['left'], step['right'],
                    deadline=self.motion.clock() + step['ms'] / 1000))
                self.drive_deadline = self.program.deadline
            elif op == 'head':
                self._require_motion(self.motion.head('sequence', c, math.radians(step['degrees'])))
            elif op == 'lift':
                self._require_motion(self.motion.lift('sequence', c, step['mm']))
            elif op == 'face':
                c.enable_animations(True)
                c.enable_procedural_face(False)
                self._require_motion(self.media.play_animation(c, step['name'], gate=self.motion, origin='sequence'))
                self.program.deadline = now + 2.5
            elif op == 'sound':
                c.enable_animations(True)
                c.anim_controller.play_audio(self.media.decode_voice(step['name']))
                self.program.deadline = now + 1
            elif op == 'speech':
                self.program.current_detail['synthesizing'] = True
                self.program.deadline = now + 15
                threading.Thread(target=self._program_speech, args=(step, self.voice_variant), daemon=True).start()
            elif op in ('backpack', 'cube'):
                if op == 'cube':
                    self._cube_light(self.program.cube[0], step['color'])
                else:
                    from pycozmo import lights
                    c.set_all_backpack_lights(getattr(lights, step['color'] + '_light'))
                self._complete_program_step('command_queued')
        except Exception as exc:
            self._stop_program(_('Sequence failed: {error}', error=(str(exc) or type(exc).__name__)[:160]), failed=True)

    def _on_cube_power(self, client, packet):
        with self.lock:
            if self._owns_packet_source(client) and int(packet.object_id) in self.cube_connections:
                self.cube_connections[int(packet.object_id)]['battery_raw'] = int(packet.battery_level)

    def _on_poked(self, client, _packet):
        with self.lock:
            if self._owns_packet_source(client):
                now = time.monotonic()
                self.bumped_at = now
                c = self.client
                moving = bool(self.drive_deadline) or bool(c and type(c.robot_status) is int and c.robot_status & 0x8000)
                if moving:
                    # Reported while driving: a collision, handled as an obstacle, not a touch.
                    self._event(_('Bump while driving'))
                else:
                    self._note_touch(now)

    def _shake_priority(self, now):
        return self.shake_detector.still_shaking or now < self.brain.memory.shake_until

    def _note_touch(self, now, *, gentle=False):
        if self._shake_priority(now):
            return
        # RobotPoked and accelerometer detection can describe the same tap.
        if self.touch_times and 0 <= now - self.touch_times[-1] < self.TOUCH_DEBOUNCE_S:
            return
        self.caress_praise.touch(now, gentle=gentle)
        self.poked_at = now
        self.touch_times.append(now)
        while self.touch_times and now - self.touch_times[0] > self.brain.TOUCH_WINDOW_S:
            self.touch_times.popleft()
        self._event(_('Contact detected'))
        self._mood_event('touche')

    # Provisional: validate observation age, tracking association and settling on hardware.
    GAZE_FACE_MAX_AGE_S = 1.2
    GAZE_FRAME_MAX_AGE_S = .5
    GAZE_MATCH_DISTANCE = .25
    GAZE_SETTLE_S = .35
    # Eyes kept while the battery is low or very low: heavy lids, outer corners drooping.
    TIRED_FACES = {1: {'lid': .42, 'height': .9, 'droop': 12}, 2: {'lid': .56, 'height': .85, 'droop': 15}}
    TIRED_GAZE = (.5, .62)
    # Camera frames arrive late: after a pivot, wait longer before comparing them, or the
    # scenery sliding into view reads as motion and Cozmo chases it round and round.
    GAZE_BODY_SETTLE_S = 1.0
    # Backstop: at most this many pivots the same way in a row, until a quiet spell.
    GAZE_BODY_MAX_REPEATS = 3
    GAZE_BODY_REPEAT_RESET_S = 5.0
    GAZE_STILL_GYRO = .1
    GAZE_WARY_BELOW = -.3
    GAZE_CURIOUS_ABOVE = .5
    GAZE_HEAD_MIN_DEG, GAZE_HEAD_MAX_DEG = -20., 35.
    GAZE_BODY_LEASE_S = .5
    GAZE_BODY_DEG_PER_S = 48.
    GAZE_TURN_MMPS = 40.0  # At 22 mm/s the short pulse barely moved the robot (3-4 degrees).
    # Ramped moves: at the default rates the head snaps and the wheels jolt.
    GAZE_TURN_ACC_MMPS2 = 150.0
    GAZE_HEAD_SPEED_RADPS = 1.5
    GAZE_HEAD_ACC_RADPS2 = 5.0
    TOUCH_DEBOUNCE_S = .15
    GAZE_FOLLOWER_HOLD_S = 1.0  # UI persistence after an actual motor command.
    # Following an object: this many motion sightings within the window start it. It ends
    # after the hold time without any, or after the longest session, followed by a rest so
    # that a busy room does not keep Cozmo following for ever.
    OBJECT_FOLLOW_SIGHTINGS = 3
    OBJECT_FOLLOW_WINDOW_S = 2.0
    OBJECT_FOLLOW_HOLD_S = 3.0
    OBJECT_FOLLOW_MAX_S = 30.0
    OBJECT_FOLLOW_REST_S = 15.0
    OBJECT_FOLLOW_MIN_PIXELS = 150      # of a 320x240 frame; smaller changes only move the eyes
    # Brain actions that still run while following (physical reactions and energy).
    OBJECT_FOLLOW_ACTIONS = frozenset({'halt', 'hand_stop', 'consume_whim', 'stop_search', 'stop_relocalise',
                                       'recharge', 'find_charger'})
    NAME_VALID_S = 10.0
    NAME_LOOK_S = 1.5
    NAME_GLANCE_S = .5
    NAME_HEAD_NUDGE_DEG = 5.

    def _clear_gaze(self, close=False):
        self._stop_following()
        self.follow_samples.clear()
        self.follow_target = None
        self.follow_distance = 0.
        self.gaze_state = regard.GazeState()
        self.gaze_previous = None
        self.gaze_motion = self.gaze_cube = None
        self.gaze_faces = []
        self.gaze_frame_at = 0.0
        self.object_sightings, self.object_follow_until = [], 0.0
        self.gaze_follower, self.gaze_follower_at = None, 0.0
        self.regard_status = {'target_kind': None, 'point': [.5, .5], 'follower': None}
        if self.reactive_face is not None:
            self.reactive_face.close() if close else self.reactive_face.clear()
            if close:
                self.reactive_face = None

    def _note_gaze_follower(self, follower, now):
        """Record only head/wheel commands that were actually issued."""
        self.gaze_follower, self.gaze_follower_at = follower, now
        self.regard_status['follower'] = follower

    def _current_gaze_follower(self, now, eyes=False):
        if self.gaze_follower is not None and 0 <= now - self.gaze_follower_at < self.GAZE_FOLLOWER_HOLD_S:
            return self.gaze_follower
        return 'eyes' if eyes else None

    def _gaze_available(self, c, now, camera=True):
        return bool(c is self.client and c and self.phase == 'connected' and self.brain.enabled
                    and self.lifecycle == 'awake' and (self.camera_enabled or not camera)
                    and c.conn.state == c.conn.CONNECTED and self.state_at is not None
                    and 0 <= now - self.state_at < self.TELEMETRY_TIMEOUT)

    def _note_object_motion(self, now):
        """Sustained motion in view makes Cozmo attend to it and drop spontaneous behaviour."""
        if (self.game.active or self.program.active or self.navigation.active or self.cube_play is not None
                or self.learning_mode is not None or self.companion_orientation != 'upright'
                # Roaming and cube hunting are not interrupted by whatever moves.
                or self.explore is not None or self.cube_search is not None
                or now < self.object_follow_rest_until):
            return
        following = now < self.object_follow_until
        if following and now - self.object_follow_since >= self.OBJECT_FOLLOW_MAX_S:
            self.object_sightings, self.object_follow_until = [], 0.0
            self.object_follow_rest_until = now + self.OBJECT_FOLLOW_REST_S
            return
        self.object_sightings = [at for at in self.object_sightings
                                 if now - at <= self.OBJECT_FOLLOW_WINDOW_S] + [now]
        if not following and len(self.object_sightings) < self.OBJECT_FOLLOW_SIGHTINGS:
            return
        if not following:
            self.object_follow_since = now
            self._event(_("I'm following what moves"))
        self.object_follow_until = now + self.OBJECT_FOLLOW_HOLD_S

    def _gaze_image(self, client, image, captured_at):
        """Diff at camera cadence outside the session lock; drop concurrent work."""
        if not self.gaze_motion_lock.acquire(blocking=False):
            return
        try:
            with self.lock:
                if not self._gaze_available(client, captured_at) or captured_at < self.gaze_frame_at:
                    return
                generation = self.connection_generation, self.brain_generation
                previous = self.gaze_previous
                flags = client.robot_status if type(client.robot_status) is int else 0
                gyro = self._gyro(client)
                still = (not self.drive_deadline and flags & 0x300 == 0x300
                         and not flags & (0x1 | 0x8 | 0x20 | 0x40 | 0x8000)
                         and (gyro is None or max(abs(v) for v in gyro) < self.GAZE_STILL_GYRO))
                if not still:
                    self.gaze_nonstill_at = captured_at
                    self.gaze_previous = self.gaze_motion = None
                if captured_at - self.gaze_frame_at < .8 / 15:
                    return
                settled = (still and captured_at - max(self.last_auto_move, self.gaze_nonstill_at)
                           >= self.GAZE_SETTLE_S
                           and (self.gaze_body_at is None
                                or captured_at - self.gaze_body_at >= self.GAZE_BODY_SETTLE_S))
            import numpy as np
            gray = np.asarray(image.convert('L'))
            blob = regard.detect_motion(previous if settled and previous is not None
                                        and previous.shape == gray.shape else None, gray)
            with self.lock:
                now = time.monotonic()
                if (generation != (self.connection_generation, self.brain_generation)
                        or not self._gaze_available(client, now)
                        or now - captured_at >= self.GAZE_FRAME_MAX_AGE_S):
                    return
                self.gaze_previous = gray if settled else None
                self.gaze_frame_at = captured_at
                self.gaze_motion = (regard.Target('motion', 'motion', blob.point), captured_at) if blob else None
                if blob and blob.area >= self.OBJECT_FOLLOW_MIN_PIXELS:
                    self._note_object_motion(now)
                self._update_gaze(client, now, captured_at)
        finally:
            self.gaze_motion_lock.release()

    def _gaze_face_candidates(self, faces, names, width, height, at):
        """Keep anonymous IDs across reordered detector results by nearest centre."""
        previous = [t for t, seen in self.gaze_faces if at - seen <= self.GAZE_FACE_MAX_AGE_S]
        tracked = []
        for (x, y, w, h), name in zip(faces, names):
            point = ((x + w / 2) / max(1, width), (y + h / 2) / max(1, height))
            matches = [t for t in previous if not (name and t.name and name != t.name)
                       and math.dist(t.point, point) <= self.GAZE_MATCH_DISTANCE]
            old = min(matches, key=lambda t: (t.name != name, math.dist(t.point, point))) if matches else None
            if old:
                previous.remove(old)
                ident = old.id
            else:
                self.gaze_face_serial += 1
                ident = 'face:' + str(self.gaze_face_serial)
            tracked.append((regard.Target(ident, 'face', point, name,
                                          self._familiar(name)['visits'] if name else 0), at))
        self.gaze_faces = tracked

    def _gaze_motor_safe(self, c, now):
        if c is None or self._shake_priority(now):
            return False
        flags = self._edge_flags(c)
        controller = getattr(c, 'anim_controller', None)
        return (self._gaze_available(c, now, camera=False)
                and not flags & (0x8 | 0x20 | 0x40 | 0x4000)
                and self.companion_orientation == 'upright'
                and not any(bool(getattr(controller, key, False)) for key in
                            ('playing_audio', 'playing_animation', 'streaming_animation'))
                and now >= self.companion_busy_until and not self.enrolling and not self._hand_owns_motion()
                and self.learning_mode is None
                and not self.program.active and not self.game.active and not self.navigation.active
                and not self.searching and self.explore is None and self.cube_play is None
                and self.cube_search is None and self.fw_dock is None and self.put_down_run is None
                and self.cliff_retreat is None and self.charger_exit is None and self.docking is None
                and self.charger_search is None and now >= self.edge_quiet_until
                and now >= self.cube_glance_until)

    def _show_tired_face(self, c, captured_at, tiredness):
        """Hold tired eyes between animations; clips and sounds keep priority over them."""
        if self.reactive_face is None:
            if getattr(c, 'anim_controller', None) is None:
                return
            from .visage_reactif import ReactiveFace
            self.reactive_face = ReactiveFace(c)
        from .sequences import face_params
        parameters = regard.face_parameters(self.TIRED_GAZE, face_params(**self.TIRED_FACES[tiredness]))
        self.reactive_face.set_gaze({'parameters': parameters}, captured_at)

    def _update_gaze(self, c, now, captured_at):
        tiredness = self.brain.tiredness(now)
        if not self._gaze_motor_safe(c, now):
            # Reset dwell while another activity owns the head/body.
            self.gaze_state = regard.GazeState()
            self.regard_status = {'target_kind': None, 'point': [.5, .5],
                                  'follower': self._current_gaze_follower(now)}
            if tiredness:
                self._show_tired_face(c, captured_at, tiredness)
            elif self.reactive_face is not None:
                self.reactive_face.clear()
            self._gaze_body_movement(c, now)
            return
        if now < self.name_look_until:
            self._name_search_gaze(c, now)
            return
        candidates = [regard.Target(t.id, t.kind, t.point, t.name,
                                   self._familiar(t.name)['visits'] if t.name else 0)
                      for t, at in self.gaze_faces if now - at <= self.GAZE_FACE_MAX_AGE_S]
        candidates += [entry[0] for entry in (self.gaze_motion, self.gaze_cube)
                       if entry is not None and now - entry[1] < self.GAZE_FRAME_MAX_AGE_S]
        moods = self.humeurs.values()
        mood = ('wary' if moods['confiance'] < self.GAZE_WARY_BELOW or moods['calme'] < self.GAZE_WARY_BELOW else
                'curious' if moods['envie_de_jouer'] > self.GAZE_CURIOUS_ABOVE else 'neutral')
        if now < self.object_follow_until:
            mood = 'curious'                # motion wins over faces, and no wary glances away
        if now < self.name_focus_until and any(t.kind == 'face' for t in candidates):
            candidates = [t for t in candidates if t.kind == 'face']
            mood = 'neutral'
        decision, self.gaze_state = regard.step(candidates, now, self.gaze_state, mood)
        if self.reactive_face is None and getattr(c, 'anim_controller', None) is not None:
            from .visage_reactif import ReactiveFace
            self.reactive_face = ReactiveFace(c)
        if self.reactive_face is not None:
            if decision.target is None and decision.movement.search_point is None:
                if tiredness:
                    self._show_tired_face(c, captured_at, tiredness)
                else:
                    self.reactive_face.clear()
            else:
                from .sequences import face_params
                sleepy = bool(self.day_phase and self.day_phase.sleepy)
                base = (face_params(**self.TIRED_FACES[tiredness]) if tiredness else
                        face_params(lid=.3 if sleepy else 0., height=.9 if sleepy else 1.))
                self.reactive_face.set_gaze({'parameters': regard.face_parameters(decision.point, base)}, captured_at)
        self.regard_status = {'target_kind': decision.target.kind if decision.target else None,
                              'point': list(decision.point),
                              'follower': self._current_gaze_follower(now, self.reactive_face is not None
                                  and (decision.target is not None or decision.movement.search_point is not None))}
        if self.brain.state == 'resting':
            return
        if self.follow_lease is not None or self._follow_driving(decision, now):
            return
        move = decision.movement
        moved_at = self.last_auto_move
        if move.head_deg and now - self.last_auto_move >= .35 and self._turn_safe(now):
            current = math.degrees(c.head_angle.radians)
            self.motion.head('compagnon', c, math.radians(max(self.GAZE_HEAD_MIN_DEG, min(self.GAZE_HEAD_MAX_DEG, current + move.head_deg))),
                             max_speed=self.GAZE_HEAD_SPEED_RADPS, accel=self.GAZE_HEAD_ACC_RADPS2)
            self._note_gaze_follower('head', now)
            self.last_auto_move = now
        self._gaze_body_movement(c, now, move.body_deg, decision.target, moved_at)

    def _gaze_body_movement(self, c, now, body_deg=0., target=None, moved_at=None):
        """Arbitrate edge handoffs and requested face following under one wheel lease.

        ``moved_at`` is the last move before this tick, so that a head move issued
        just now does not delay the wheels: both move together.
        """
        moved_at = self.last_auto_move if moved_at is None else moved_at
        if (self._shake_priority(now) or self.drive_deadline or self.gaze_body_at == now or not self._gaze_available(c, now, camera=False)
                or self.brain.state == 'resting' or self.companion_orientation != 'upright'
                or self.enrolling or self._hand_owns_motion() or self.program.active or self.game.active
                or self.gift_lights is not None or self.brain.gift_wait_until is not None
                or now < self.name_look_until or now < self.name_focus_until
                or self.cube_play is not None or self.cube_search is not None or self.fw_dock is not None
                or self.put_down_run is not None or now < self.edge_quiet_until or now < self.cube_glance_until
                or now - moved_at < self.GAZE_SETTLE_S):
            return
        face_target = target or self.gaze_state.handoff.target
        following = now < self.face_follow_until
        if following or (face_target is not None and face_target.kind == 'face') or not body_deg:
            # A camera frame cannot reuse a pre-move face observation for another pulse.
            if (not self._face_in_view(now) or not self.faces
                    or not 0 <= now - self.face_capture_at <= self.GAZE_FACE_MAX_AGE_S
                    or self.face_capture_at <= moved_at):
                return
            x, _y, w, _h = self._focus_face(self.faces, self.face_names)
            error = (x + w / 2) / self.face_width - .5
            # Eyes may alternate people; the body keeps the best-known face.
            if following:
                body_deg = 0.
            elif body_deg:
                body_deg = -math.copysign(abs(body_deg), error) if abs(error) >= .5 - regard.EDGE_MARGIN else 0.
        flags = self._edge_flags(c)
        if (body_deg and self.companion_wheels and not flags & (0x1000 | 0x2000)
                and self._gaze_motor_safe(c, now) and self._turn_safe(now)):
            sign = 1 if body_deg > 0 else -1
            repeated = (sign == self.gaze_turn_sign and now - self.gaze_turn_at < self.GAZE_BODY_REPEAT_RESET_S)
            if repeated and self.gaze_turn_count >= self.GAZE_BODY_MAX_REPEATS:
                return
            self.gaze_turn_count = self.gaze_turn_count + 1 if repeated else 1
            self.gaze_turn_sign, self.gaze_turn_at = sign, now
            self.motion.wheels('compagnon', c, -self.GAZE_TURN_MMPS * sign, self.GAZE_TURN_MMPS * sign,
                               lwheel_acc=self.GAZE_TURN_ACC_MMPS2, rwheel_acc=self.GAZE_TURN_ACC_MMPS2)
            self.search_wheels_active = True
            # Provisional angular calibration; always bounded by the existing lease.
            self.drive_deadline = now + min(self.GAZE_BODY_LEASE_S, abs(body_deg) / self.GAZE_BODY_DEG_PER_S)
        elif not body_deg and self._face_in_view(now) and self.faces:
            self._follow_face_with_body(c, error, now)
        if self.drive_deadline:
            self._note_gaze_follower('body', now)
            self.gaze_body_at = now
            self.last_auto_move = now

    def _name_search_gaze(self, c, now):
        """Refresh the sideways search independently of camera candidates."""
        if self._shake_priority(now):
            return
        if self.reactive_face is None and getattr(c, 'anim_controller', None) is not None:
            from .visage_reactif import ReactiveFace
            self.reactive_face = ReactiveFace(c)
        step = int((self.name_look_until - now) / self.NAME_GLANCE_S)
        point = (.3 if step % 2 == 0 else .7, .5)
        if self.reactive_face is not None:
            self.reactive_face.set_gaze({'parameters': regard.face_parameters(point)}, now)
        self.regard_status = {'target_kind': None, 'point': list(point),
                              'follower': self._current_gaze_follower(now, self.reactive_face is not None)}

    def _gaze_maintenance(self, now):
        self.regard_status['follower'] = self._current_gaze_follower(
            now, self.reactive_face is not None and self.regard_status['follower'] is not None
            and (self.regard_status['target_kind'] is not None or now < self.name_look_until))
        if self.gift_lights is not None and now >= self.gift_lights['until']:
            self._restore_gift_lights()
        if self.gaze_frame_at and ((now - self.gaze_frame_at >= self.GAZE_FRAME_MAX_AGE_S
                                    and now >= self.name_look_until)
                                   or not self._gaze_available(self.client, now)):
            self._clear_gaze()
        if self.name_look_until > now and self._gaze_motor_safe(self.client, now):
            self._name_search_gaze(self.client, now)
            step = int((self.name_look_until - now) / self.NAME_GLANCE_S)
            if step != self.name_look_step and self._turn_safe(now):
                current = math.degrees(self.client.head_angle.radians)
                offset = self.NAME_HEAD_NUDGE_DEG * (1 if step % 2 else -1)
                self.motion.head('compagnon', self.client, math.radians(max(self.GAZE_HEAD_MIN_DEG, min(self.GAZE_HEAD_MAX_DEG, current + offset))))
                self._note_gaze_follower('head', now)
                self.last_auto_move, self.name_look_step = now, step

    def _init_hands(self):
        self.stop_callback = None
        self.planner_stop_thread = None
        self.hand_detector = None
        self.hand_detector_factory = None  # Detector seam for synthetic/offline tests.
        self.hand_worker_lock = threading.Lock()
        self.hand_worker = None
        self.hand_next_at = 0.0
        self.hand_active_until = 0.0
        self.hand_generation = 0
        self.hand_templates = {}
        self.colour_books = {}
        self.hand_seen = ()
        self.hand_seen_at = 0.0
        self.hand_events = {}
        self.hand_stop_hold = gestes_mains.StillPalmStop()
        self.hand_tracker = gestes_mains.GestureTracker()
        self.hand_debounce = gestes_mains.HoldDebouncer(gestes_mains.PROVISIONAL_GESTURE_HOLD_S)
        self.sign_segmenter = signes.SigningSegmenter()
        self.hand_enrollment = None
        self.sign_pending = None
        self.sign_question = None
        self.hand_last_reaction = None
        self.hand_last_owner = None
        self.hand_last_event = {}
        self.hand_habituation = {}
        self.hand_move_until = 0.0
        self.hand_lift_until = 0.0
        self.hand_rest_pending = False
        self.sign_pause_until = 0.0
        self.high_five = None
        self.colour_pending = None
        self.colour_taught = {}
        self.colour_present = set()
        self.hand_shaken_until = 0.0
        self.colour_scan_at = 0.0
        self.camera_colour = False
        self.camera_colour_since = 0.0
        self.camera_colour_failed = False
        self.camera_frames = deque(maxlen=120)
        self.mains_status = {'disponible': False, 'raison': _('Detector not loaded yet.'),
                             'mains_vues': 0, 'geste': None, 'dernier_signe': None,
                             'confirmation': None,
                             'attention': False, 'apprentissage': None}

    def _clear_hand_activity(self, *, restore_lift=True):
        if self.client is not None and self.camera_enabled and self.camera_colour:
            self._set_camera(self.client, True)
        if self.client is not None:
            self._cancel_hand_move(self.client)
            self._cancel_hand_lift(self.client, restore=False)
        self.hand_rest_pending = restore_lift and (self.hand_rest_pending or self.high_five is not None)
        self.sign_pause_until = 0.0
        self.sign_question = None
        self.hand_generation += 1
        self.hand_seen, self.hand_seen_at = (), 0.0
        self.hand_events.clear()
        self.hand_enrollment = self.sign_pending = self.colour_pending = None
        self.hand_stop_hold = gestes_mains.StillPalmStop()
        self.hand_tracker = gestes_mains.GestureTracker()
        self.hand_debounce = gestes_mains.HoldDebouncer(gestes_mains.PROVISIONAL_GESTURE_HOLD_S)
        self.sign_segmenter = signes.SigningSegmenter()
        self.high_five = None
        self.hand_move_until = self.hand_lift_until = 0.0
        self.mains_status.update(mains_vues=0, geste=None, confirmation=None, attention=False,
                                 apprentissage=None)
        if restore_lift and self.client is not None:
            self._rest_hand_lift(self.client, time.monotonic())

    def _forget_hand_people(self):
        self._clear_hand_activity()
        self.hand_templates.clear()
        self.mains_status['dernier_signe'] = None
        self.colour_books.clear()
        self.hand_habituation.clear()
        self.colour_taught.clear()
        self.colour_present.clear()

    def _restore_hand_learning(self):
        self._forget_hand_people()
        if not self.memoire.is_open:
            return
        try:
            self.hand_templates = {(r['owner'], r['kind'], r['label']): r
                                   for r in self.memoire.hand_templates() if r['kind'] in ('gesture', 'sign')}
            self.colour_books = {r['owner']: couleurs.ColourVocabulary.from_dict(r['statistiques'])
                                 for r in self.memoire.colour_vocabularies()}
        except (MemoryClosed, ValueError):
            self.hand_templates.clear()
            self.colour_books.clear()

    @staticmethod
    def _measured_fps(frames):
        return (len(frames) - 1) / (frames[-1] - frames[0]) if len(frames) > 1 and frames[-1] > frames[0] else 0.0

    def _hands_status(self, now):
        result = {key: value for key, value in self.mains_status.items()
                  if key != 'attention'}
        if now - self.hand_seen_at > PROVISIONAL_HAND_FRESH_S:
            result.update(mains_vues=0, geste=None)
        result.update(gestes=[{'nom': r['label'], 'action': r['action'], 'personne': r['owner'], 'type': r['kind']}
                              for r in self.hand_templates.values() if r['kind'] == 'gesture'],
                      signes=[{'nom': r['label'], 'action': r['action'], 'personne': r['owner'], 'type': r['kind']}
                              for r in self.hand_templates.values() if r['kind'] == 'sign'],
                      couleurs=[{'personne': owner, 'nom': name, 'confiance': book.confidence(name)}
                                for owner, book in sorted(self.colour_books.items()) for name in book.names])
        return result

    def _hands_available(self, c, now):
        return (self._gaze_available(c, now) and not self.life_paused
                and not self.camera_colour_failed
                and self.docking is None and self.fw_dock is None and self.charger_search is None
                and self.charger_exit is None)

    def _make_hand_detector(self):
        if self.hand_detector_factory:
            return self.hand_detector_factory()
        from .mains import HandDetector
        import cv2
        cv2.setNumThreads(1)
        return HandDetector(tracking=True, min_interval=0.0)

    def _wake_camera(self, client):
        if (self.companion_wanted and not self.motion.stop_latched
                and 'camera' not in self.companion_disabled_controls):
            try:
                self._set_camera(client, True)
            except Exception:
                self._event(_('Camera unavailable after waking'), level=Level.WARN)

    def _set_camera(self, c, enabled, *, color=False):
        """Keep the requested wire mode and its measurement window in one place."""
        enabled = bool(enabled and self.lifecycle != 'asleep')
        colour = bool(enabled and color)
        changed = self.camera_enabled != enabled or self.camera_colour != colour
        if colour:
            c.enable_camera(enabled, color=True)
        else:
            c.enable_camera(enabled)
        self.camera_enabled, self.camera_colour = enabled, colour
        if changed:
            self.camera_colour_since = time.monotonic()
            self.camera_frames.clear()

    def _hand_lease_active(self):
        return bool(self.hand_move_until or self.hand_lift_until or self.high_five)

    def _hand_owns_motion(self):
        return bool(self.hand_enrollment or self.colour_pending or self._hand_lease_active()
                    or self.hand_rest_pending or self.sign_pause_until)

    def _hands_image(self, c, image, at):
        # Only a single detached frame can be in flight; no queue grows behind inference.
        with self.lock:
            if c is not self.client or not self.camera_enabled:
                return
            if self.camera_frames and at - self.camera_frames[-1] > PROVISIONAL_CAMERA_GAP_S:
                self.camera_frames.clear()
            self.camera_frames.append(at)
            while self.camera_frames and at - self.camera_frames[0] > PROVISIONAL_COLOUR_CAMERA_WINDOW_S:
                self.camera_frames.popleft()
            if (self.camera_colour and len(self.camera_frames) > 1
                    and self.camera_frames[-1] - self.camera_frames[0] >= PROVISIONAL_COLOUR_RATE_MIN_SPAN_S
                    and at - self.camera_colour_since >= PROVISIONAL_COLOUR_CAMERA_WINDOW_S
                    and self._measured_fps(self.camera_frames) < PROVISIONAL_COLOUR_MIN_CAMERA_FPS):
                self._set_camera(c, True, color=False)
                self.camera_colour_failed = True
                self._clear_hand_activity()
                self.mains_status.update(disponible=False,
                    raison=_('Colour frame rate too low: camera in grey, hands and colours paused.'))
            # Gaze motion flickers frame to frame: keep hands active for a while after
            # any evidence, so the camera does not toggle colour/gray on every frame.
            if (self._face_in_view(at) or at - self.motion_at < PROVISIONAL_HAND_ACTIVITY_S
                    or self.gaze_motion is not None or self.hand_seen):
                self.hand_active_until = at + PROVISIONAL_HAND_ACTIVITY_S
            active = (at < self.hand_active_until
                      or self.hand_enrollment or self.colour_pending)
            available = self._hands_available(c, at)
            viewed = at - self.camera_viewed_at < self.CAMERA_VIEW_COLOUR_S
            if not available or not active or (self.hand_detector is not None and not self.hand_detector.available):
                # Someone watching the image sees colour, not a grey picture that flips back and forth.
                if viewed and not self.camera_colour and not self.camera_colour_failed and self.lifecycle == 'awake':
                    self._set_camera(c, True, color=True)
                elif not viewed and self.camera_colour:
                    self._set_camera(c, True)
                return
            if at < self.hand_next_at or not self.hand_worker_lock.acquire(blocking=False):
                return
            self.hand_next_at = at + 1 / (PROVISIONAL_HAND_ENROLL_FPS if self.enrolling else PROVISIONAL_HAND_FPS)
            token = (self.connection_generation, self.brain_generation, self.hand_generation)
            self.hand_worker = threading.Thread(target=self._run_hand_frame, args=(c, image, at, token),
                                                name='mains', daemon=True)
            self.hand_worker.start()

    def _hand_token(self):
        return self.connection_generation, self.brain_generation, self.hand_generation

    def _run_hand_frame(self, c, image, at, token):
        inference_lock = None
        try:
            # Faces get first refusal on every camera frame and share the inference budget.
            vision = self.vision
            if vision is not None:
                queue = getattr(vision, 'queue', None)
                inference_lock = getattr(vision, 'inference_lock', None)
                if inference_lock is not None and not inference_lock.acquire(timeout=PROVISIONAL_HAND_FRAME_WAIT_S):
                    inference_lock = None
                    return
                if queue is not None and not queue.empty():
                    return
            if self.hand_detector is None:
                detector = self._make_hand_detector()
                with self.lock:
                    self.hand_detector = detector
            detector = self.hand_detector
            with self.lock:
                if token != self._hand_token() or not self._hands_available(c, time.monotonic()):
                    return
                self.mains_status.update(disponible=detector.available, raison=detector.reason)
                if not detector.available:
                    self._clear_hand_activity()
                    return
                if not self.camera_colour:
                    self._set_camera(c, True, color=True)
                    # The first gray frame may initialize tracking; colour teaching waits for RGB.
            import numpy as np
            rgb = np.asarray(image.convert('RGB'))
            hands = detector.detect(rgb[:, :, ::-1].copy(), at)
            if inference_lock is not None:
                inference_lock.release()
                inference_lock = None
            if getattr(detector, 'skipped', False):
                return
            with self.lock:
                colour_ready = self.camera_colour and at - self.camera_colour_since >= PROVISIONAL_COLOUR_CAMERA_SETTLE_S
            self._process_hand_frame(c, hands, at, token, rgb if image.mode == 'RGB' and colour_ready else None)
            with self.lock:
                if token == self._hand_token():
                    self.mains_status.update(raison=detector.reason)
        except Exception as exc:
            with self.lock:
                if token == self._hand_token():
                    self._clear_hand_activity()
                    self.mains_status.update(disponible=False, raison=_('Hand processing unavailable: {error}', error=str(exc)))
        finally:
            if inference_lock is not None:
                inference_lock.release()
            self.hand_worker_lock.release()

    def _current_hand_owner(self, now):
        return self._person(self.face_name) if self.face_name and self._face_in_view(now) else None

    def _process_hand_frame(self, c, hands, at, token, rgb=None):
        # Pure geometry, DTW and colour statistics all run outside the robot lock.
        with self.lock:
            if token != self._hand_token() or not self._hands_available(c, time.monotonic()):
                return
            owner = self._current_hand_owner(at)
            rows = [dict(r) for r in self.hand_templates.values() if r['owner'] == owner]
            books = {person: couleurs.ColourVocabulary.from_dict(book.to_dict())
                     for person, book in self.colour_books.items()}
            tracker, debounce, segmenter = self.hand_tracker, self.hand_debounce, self.sign_segmenter
            stop_hold = self.hand_stop_hold
            moving = (bool(self.drive_deadline) or bool(c.robot_status & (0x1 | 0x8000))
                      or at - self.last_auto_move < PROVISIONAL_HAND_CAMERA_SETTLE_S)
            wheels_moving = (bool(self.drive_deadline) or bool(c.robot_status & 0x8000)
                             or any(abs(getattr(getattr(c, wheel, None), 'mmps', 0.)) >= 1
                                    for wheel in ('left_wheel_speed', 'right_wheel_speed')))
            moving = moving or wheels_moving
            # A frontal cascade provides frontal evidence; one face must be fresh.
            box = None
            frontal = self.face_count == 1 and self._face_in_view(at)
            if frontal and self.faces:
                x, y, w, h = self.faces[0]
                width = self.face_width
                height = getattr(self, 'hand_image_height', 240)
                box = (x / width, y / height, (x + w) / width, (y + h) / height)
            frame = signes.SignFrame(tuple(hands), box, frontal, at, people_count=self.face_count)
            previous_hands, previous_at = self.hand_seen, self.hand_seen_at
            enrollment = self.hand_enrollment
            pending_colour = self.colour_pending
            scan = rgb is not None and at >= self.colour_scan_at
            if scan:
                self.colour_scan_at = at + PROVISIONAL_COLOUR_SCAN_S
        hand = max(hands, key=lambda h: h.score) if hands else None
        if owner != self.hand_last_owner:
            tracker.reset()
            debounce.reset()
            segmenter.reset()
        elif hand and previous_hands and hand.handedness != max(previous_hands, key=lambda h: h.score).handedness:
            tracker.reset()
            debounce.reset()
        state = tracker.update(hand, at, camera_moving=moving)
        raw_stop = stop_hold.update(hands, at, suppressed=bool(enrollment or self.enrolling or pending_colour))
        previous_hand = next((h for h in previous_hands if hand and h.handedness == hand.handedness), None)
        fast = state.moving_fast
        if previous_hand is not None and at > previous_at:
            import numpy as np
            speed = float(np.mean(np.linalg.norm(np.asarray(hand.points) - previous_hand.points, axis=1))) / (at - previous_at)
            fast = fast or speed > PROVISIONAL_HAND_ABORT_SPEED
        label, mapped = None, None
        sign_result = None
        gesture_model = {'version': 1, 'kind': 'gestures', 'templates': {}}
        for row in rows:
            if row['kind'] == 'gesture':
                gesture_model['templates'].update(row['landmarks']['templates'])
        if hand:
            classifier = gestes_mains.GestureClassifier.from_dict(gesture_model)
            label, _score, _extra = classifier.recognize([hand])
            mapped = next((r['action'] for r in rows if r['kind'] == 'gesture' and r['label'] == label), None)
            # A secondary hand can stop a primary hand's approach or turn.
            for other in hands:
                found, _score, _extra = classifier.recognize([other])
                if any(r['kind'] == 'gesture' and r['label'] == found and r['action'] == 'stop' for r in rows):
                    label, mapped = found, 'stop'
                    break
        learned = debounce.update(label, at)
        burst = segmenter.update(frame, camera_moving=moving)
        if burst:
            combined = {'version': 1, 'kind': 'signs', 'templates': {}}
            for row in rows:
                if row['kind'] == 'sign':
                    combined['templates'].update(row['landmarks']['templates'])
            sign_result = signes.SignClassifier.from_dict(combined).recognize(burst)
        region = None
        if hand and rgb is not None:
            # Prefer the larger free side beside the hand, avoiding skin pixels.
            left, top, right, bottom = hand.box
            width = PROVISIONAL_COLOUR_HAND_REGION
            x = right if 1 - right >= left else max(0., left - width)
            y = max(0., min(1 - width, (top + bottom) / 2 - width / 2))
            region = (max(0., x), y, min(1., x + width), y + width)
            height, width = rgb.shape[:2]
            region = tuple(int(v * scale) for v, scale in zip(region, (width, height, width, height)))
            if (region[2] - region[0]) * (region[3] - region[1]) < couleurs.PROVISIONAL_MIN_PIXELS:
                region = None
        sample = couleurs.sample_region(rgb, region) if rgb is not None and (pending_colour or (scan and books)) else None
        candidates = [(person, book.recognize(sample)) for person, book in books.items()
                      if sample is not None and not pending_colour]
        accepted = [(person, result) for person, result in candidates if result.accepted]
        # Contradictory personal colour names stay uncertain rather than picking an owner.
        colour_owner, found_colour = (max(accepted, key=lambda item: item[1].confidence)
            if accepted and len({r.name for _, r in accepted}) == 1 else (None, None))
        with self.lock:
            now = time.monotonic()
            if token != self._hand_token() or not self._hands_available(c, now) or now - at > PROVISIONAL_HAND_FRESH_S:
                return
            if owner != self.hand_last_owner:
                self.sign_pending = None
                self.mains_status['confirmation'] = None
            self.hand_last_owner = owner
            self.hand_seen, self.hand_seen_at = tuple(hands), at
            self.hand_image_height = rgb.shape[0] if rgb is not None else getattr(self, 'hand_image_height', 240)
            current = 'main_tendue' if state.static == 'open_palm' and not raw_stop else state.gesture
            self.mains_status.update(mains_vues=len(hands), geste=label or current)
            if hands and self.mains_status['attention']:
                self.companion_busy_until = max(self.companion_busy_until, at + PROVISIONAL_HAND_FRESH_S)
            if not hand or fast or previous_hands and previous_hand is None:
                self._cancel_hand_move(c)
                self._cancel_hand_lift(c)
                for key in ('gesture', 'hand_approach', 'high_five_ready', 'signing_noticed'):
                    self.hand_events.pop(key, None)
            # Only the deliberate held palm is built in; learned Stop remains explicit.
            if raw_stop or mapped == 'stop':
                self.command('stop', {})
                self.brain.reason = _('Stop requested by a gesture')
                return
            if (sign_result and sign_result.actionable and any(
                    row['kind'] == 'sign' and row['label'] == sign_result.candidate
                    and row['action'] in ('STOP', 'FINI') for row in rows)):
                self._receive_sign(sign_result, rows, at)
                return
            if enrollment is not None and enrollment is self.hand_enrollment:
                if hand and not moving:
                    buffer = enrollment['buffer']
                    if buffer and at - buffer[-1].captured_at > signes.PROVISIONAL_MAX_FRAME_GAP_S:
                        buffer.clear()
                    buffer.append(frame if enrollment['kind'] == 'sign' else hand)
                    # UI latency must not retain an overlong first burst forever.
                    while buffer and (len(buffer) > PROVISIONAL_ENROLL_MAX_FRAMES
                            or at - buffer[0].captured_at > signes.PROVISIONAL_MAX_BURST_S):
                        buffer.pop(0)
                return
            if pending_colour and sample is not None and pending_colour is self.colour_pending:
                target = self.colour_books.get(pending_colour['owner'], couleurs.ColourVocabulary())
                result = target.learn(pending_colour['name'], sample, session_id=str(self.connection_generation))
                if not result.accepted:
                    self.mains_status['raison'] = result.reason
                else:
                    self.colour_books[pending_colour['owner']] = target
                    self.colour_taught[(pending_colour['owner'], result.name)] = at
                    self.colour_present.add((pending_colour['owner'], result.name))
                    self.memoire.save_colour_vocabulary(pending_colour['owner'], target.to_dict(), consent=True)
                    self._observe_speech({'type': 'colour_learned', 'colour': result.name})
                    self._event(_('Colour learned: {colour}', colour=result.name))
                self.colour_pending = None
            if self._hand_lease_active():
                self.hand_events.clear()
                return
            self.hand_events.clear()
            if learned and mapped in ('viens', 'tourne') and not moving and not fast:
                self.hand_events['gesture'] = mapped
                self._observe_speech({'type': 'gesture_learned', 'gesture': mapped})
            if state.approaching and not fast and self._hand_cooldown('offer', at):
                known = owner is not None and hand.score >= PROVISIONAL_HAND_CONFIDENCE
                shaken = self.cube_shaken_at is not None and at - self.cube_shaken_at < PROVISIONAL_HAND_SHAKEN_S
                shaken = shaken or at < self.hand_shaken_until
                curious = known and not shaken and self.humeurs.values().get('confiance', 0) >= PROVISIONAL_HAND_CURIOSITY
                count = self._hand_encounters(owner)
                if owner and not shaken:
                    self.hand_habituation[owner] = count + 1
                    if self.memoire.is_open:
                        self.memoire.set_fact(owner, 'rencontres_main', count + 1, 'observation', 'robot', hand.score)
                self.hand_events['hand_approach'] = 'curious' if curious or known and count >= PROVISIONAL_HAND_HABITUATION and not shaken else 'wary'
            if state.high_five_event and not fast and not self.high_five and self._hand_cooldown('five', at):
                self.hand_events['high_five_ready'] = True
            addressed = signes.addressed_to_cozmo(frame)
            offer = state.approaching or state.high_five_ready or (
                hand and (state.static or gestes_mains.static_gesture(hand)) in ('open_palm', 'fist')
                and gestes_mains.PROVISIONAL_LIFT_REGION[1] <= (hand.box[1] + hand.box[3]) / 2
                    <= gestes_mains.PROVISIONAL_LIFT_REGION[3])
            if (addressed and segmenter.signing_active and not moving and not offer
                    and self._hand_cooldown('sign_attention', at)):
                self.hand_events['signing_noticed'] = True
            elif (addressed and wheels_moving and not offer and not fast
                    and not self.sign_pause_until and not self.colour_pending
                    and self._hand_cooldown('sign_pause', at)):
                # Wheel motion cannot establish signing: pause, then gather still-camera evidence.
                self.hand_events['signing_candidate'] = True
            if sign_result:
                self._receive_sign(sign_result, rows, at)
            if scan and sample is not None and not pending_colour and books:
                previous = set(self.colour_present)
                self.colour_present.clear()
                if found_colour and found_colour.accepted:
                    name = found_colour.name
                    self.colour_present.add((colour_owner, name))
                    taught_at = self.colour_taught.get((colour_owner, name), -1e9)
                    # Colour alone cannot prove an object's identity. A removal and a
                    # new presentation are required, without claiming object recognition.
                    if ((colour_owner, name) not in previous and at - taught_at >= PROVISIONAL_COLOUR_COOLDOWN_S
                            and self._hand_cooldown('colour:' + name, at, PROVISIONAL_COLOUR_COOLDOWN_S)):
                        self.hand_events['colour_found'] = name
            # One frame may suggest several interpretations; keep exactly one.
            for key in ('sign', 'gesture', 'high_five_ready', 'hand_approach', 'signing_noticed', 'signing_candidate', 'colour_found'):
                if key in self.hand_events:
                    self.hand_events = {key: self.hand_events[key]}
                    break

    def _hand_cooldown(self, key, now, seconds=PROVISIONAL_HAND_COOLDOWN_S):
        previous = self.hand_last_event.get(key, -1e9)
        if now - previous < seconds:
            return False
        self.hand_last_event[key] = now
        return True

    def _hand_encounters(self, owner):
        if not owner:
            return 0
        if owner not in self.hand_habituation:
            facts = self.memoire.facts(owner) if self.memoire.is_open else ()
            self.hand_habituation[owner] = next((int(f['valeur']) for f in facts if f['predicat'] == 'rencontres_main'), 0)
        return self.hand_habituation[owner]

    def _hand_brain_inputs(self, now):
        if not self.mains_status['disponible'] or now - self.hand_seen_at > PROVISIONAL_HAND_FRESH_S or self.hand_enrollment or self._hand_lease_active():
            return {}
        return dict(self.hand_events)

    def _cancel_hand_move(self, c):
        if self.hand_move_until:
            self.motion.wheels('compagnon', c, 0, 0)
            self.drive_deadline = self.hand_move_until = 0.0
            self.search_wheels_active = False

    def _cancel_hand_lift(self, c, *, restore=True):
        if self.hand_lift_until:
            if hasattr(c, 'move_lift'):
                self.motion.lift_speed('compagnon', c, 0.)
            self.hand_lift_until = 0.0
            self.hand_rest_pending = True
            if restore:
                self._rest_hand_lift(c, time.monotonic())

    def _rest_hand_lift(self, c, now):
        # Cleanup needs safe posture and actuator ownership, not a working camera/detector.
        flags = self._edge_flags(c)
        if (self.hand_rest_pending and not self._hand_lease_active() and not self.colour_pending
                and self._gaze_available(c, now, camera=False) and not self.life_paused
                and 0 <= now - self.state_at < self.MOTION_TELEMETRY_MAX_AGE
                and self.companion_orientation == 'upright' and not flags & (0x8 | 0x20 | 0x4000)
                and not self.enrolling and not self.hand_enrollment
                and not self.program.active and not self.game.active and not self.navigation.active
                and self.docking is None and self.fw_dock is None and self.charger_search is None
                and self.charger_exit is None and self.cliff_retreat is None and not self.edge_stuck
                and now >= max(self.edge_quiet_until, self.edge_grace_until) and self._turn_safe(now)):
            self._hand_lift(c, PROVISIONAL_HAND_REST_MM)
            self.hand_rest_pending = False

    def _hands_maintenance(self, now):
        c = self.client
        if c is None:
            return
        fresh = now - self.hand_seen_at <= PROVISIONAL_HAND_FRESH_S
        if self.hand_move_until and (now >= self.hand_move_until or not fresh or not self._hand_motor_safe(c, now, owned=True)):
            self._cancel_hand_move(c)
        if self.hand_lift_until and (now >= self.hand_lift_until or not fresh
                or not self._hand_motor_safe(c, now, wheels=False, owned=True)):
            self._cancel_hand_lift(c)
        if self.high_five and (not fresh or now >= self.high_five['until'] or not self._hand_motor_safe(c, now, wheels=False, owned=True)):
            self._finish_high_five(c, now, happy=False)
        if self.colour_pending and now >= self.colour_pending['until']:
            self.colour_pending = None
            self.mains_status['raison'] = _('Colour learning interrupted: timed out.')
        if self.hand_enrollment and now >= self.hand_enrollment['until']:
            self._clear_hand_activity()
            self.mains_status['raison'] = _('Learning interrupted: timed out.')
        if self.sign_pending and now >= self.sign_pending['until']:
            self.sign_pending = None
            self.mains_status['confirmation'] = None
        if self.sign_pause_until and now >= self.sign_pause_until:
            self.sign_pause_until = 0.0
        self._rest_hand_lift(c, now)
        if not fresh:
            self.hand_events.clear()
            self.mains_status['attention'] = False

    def _hand_motor_safe(self, c, now, *, wheels=True, owned=False, interrupt=False):
        flags = self._edge_flags(c)
        return (self._hands_available(c, now) and self.mains_status['disponible']
                and self.state_at is not None and 0 <= now - self.state_at < self.MOTION_TELEMETRY_MAX_AGE
                and self.companion_orientation == 'upright'
                and not flags & (0x8 | 0x20 | 0x4000 | (0 if owned or interrupt else 0x40))
                and not self.enrolling and not self.hand_enrollment and not self.colour_pending
                and not self.program.active and not self.game.active
                and not self.navigation.active and self.cliff_retreat is None and not self.edge_stuck
                and now >= self.edge_quiet_until and now >= self.edge_grace_until
                and self._turn_safe(now)
                and (not wheels or self.companion_wheels and not flags & (0x1000 | 0x2000)))

    def _hand_move(self, c, now, action, *, interrupt=False):
        if not self._hand_motor_safe(c, now, interrupt=interrupt) or not self.hand_seen or now - self.hand_seen_at > PROVISIONAL_HAND_FRESH_S:
            return False
        speed, seconds = PROVISIONAL_HAND_MOVE_MMPS, PROVISIONAL_HAND_MOVE_S
        if action == 'recule':
            room = self._backup_room(speed * seconds)
            if room < speed * seconds:
                return False
            speeds = (-speed, -speed)
        elif action == 'tourne':
            seconds, speeds = PROVISIONAL_HAND_TURN_S, (-speed, speed)
        else:
            speeds = (speed, speed)
        self._halt_companion_motion(_('I am answering your hand'))
        c.cancel_anim()
        self.brain_generation += 1
        if not self.motion.wheels('compagnon', c, *speeds, deadline=self.motion.clock() + seconds):
            return False
        self.search_wheels_active = True
        self.drive_deadline = self.hand_move_until = now + seconds
        self.last_auto_move = now
        return True

    def _hand_lift(self, c, height):
        self.motion.lift('compagnon', c, height, max_speed=PROVISIONAL_HAND_LIFT_SPEED)

    def _hand_offer(self, c, now, disposition):
        if self.game.active or not self.hand_seen or now - self.hand_seen_at > PROVISIONAL_HAND_FRESH_S:
            return
        curious = disposition == 'curious'
        moved = self._hand_move(c, now, 'viens' if curious else 'recule')
        if curious and self._hand_motor_safe(c, now, wheels=False):
            self.hand_rest_pending = False
            self._hand_lift(c, PROVISIONAL_HAND_LIFT_MM)
            self.hand_lift_until = now + PROVISIONAL_HAND_LIFT_LEASE_S
        if not moved:
            self._event(_('Hand held out: I stay still to be careful'))
        self._companion_react('hand_curious' if curious else 'hand_wary', c, now)

    def _start_high_five(self, c, now):
        if (self.high_five or not self.hand_seen or now - self.hand_seen_at > PROVISIONAL_HAND_FRESH_S
                or not self._hand_motor_safe(c, now, wheels=False, interrupt=True)):
            return
        self._stop_game(_('High five'))
        self._halt_companion_motion(_('High five'))
        c.cancel_anim()
        self.brain_generation += 1
        self.hand_rest_pending = False
        self._hand_lift(c, PROVISIONAL_HAND_LIFT_MM)
        accel = self._accel(c)
        self.high_five = {'until': now + PROVISIONAL_HIGH_FIVE_TIMEOUT_S, 'started': now,
                          'baseline': math.sqrt(sum(v * v for v in accel)) if accel else None}

    def _high_five_contact(self, c, now, flags, wheels):
        if not self.high_five:
            return False
        if not self._hand_motor_safe(c, now, wheels=False) or now >= self.high_five['until']:
            self._finish_high_five(c, now, happy=False)
            return False
        accel, gyro = self._accel(c), self._gyro(c)
        baseline = self.high_five['baseline']
        settled = now - self.high_five['started'] >= PROVISIONAL_HIGH_FIVE_SETTLE_S and flags & 0x300 == 0x300 and wheels < 1
        if settled and accel and gyro and baseline is not None:
            jolt = abs(math.sqrt(sum(v * v for v in accel)) - baseline)
            spin = math.sqrt(sum(v * v for v in gyro))
            if jolt > PROVISIONAL_HIGH_FIVE_ACCEL and spin > PROVISIONAL_HIGH_FIVE_GYRO:
                self.tap_detector.last_tap = now
                self._finish_high_five(c, now, happy=True)
                return True
        return False

    def _finish_high_five(self, c, now, happy):
        self.high_five = None
        self.hand_rest_pending = True
        self._rest_hand_lift(c, now)
        if self._hand_motor_safe(c, now, wheels=False):
            self._companion_react('high_five_happy' if happy else 'high_five_timeout', c, now)

    def _sign_pause(self, c, now):
        if self._hand_owns_motion() or not self._hand_motor_safe(c, now, wheels=False, interrupt=True):
            return
        c.cancel_anim()
        self.brain_generation += 1
        self._halt_companion_motion(_('Hand near the face: I stop to look'))
        self.sign_segmenter.reset()
        self.sign_pause_until = now + PROVISIONAL_SIGN_PAUSE_S
        self.last_auto_move = now
        self.mains_status['raison'] = _('Hand near the face: I am checking whether you are signing.')

    def _sign_attention(self, c, now):
        if self._hand_lease_active() or not self._hand_motor_safe(c, now, wheels=False, interrupt=True):
            return
        self._stop_game(_('You are signing: I am looking at you'))
        self._halt_companion_motion(_('You are signing: I am looking at you'))
        c.cancel_anim()
        self.brain_generation += 1
        self.sign_pause_until = 0.0
        head = math.degrees(getattr(getattr(c, 'head_angle', None), 'radians', 0.0))
        self.motion.head('compagnon', c, math.radians(max(self.GAZE_HEAD_MIN_DEG,
            min(self.GAZE_HEAD_MAX_DEG, head + PROVISIONAL_SIGN_HEAD_NUDGE_DEG))))
        self.last_auto_move = now
        self.mains_status['attention'] = True
        self.companion_busy_until = max(self.companion_busy_until, now + PROVISIONAL_HAND_FRESH_S)
        if self.reactive_face is None and getattr(c, 'anim_controller', None) is not None:
            from .visage_reactif import ReactiveFace
            self.reactive_face = ReactiveFace(c)
        if self.reactive_face is not None:
            self.reactive_face.set_gaze({'parameters': regard.face_parameters((.5, .35))}, now)
        self._event(_('You are signing: I am looking at you'))

    def _receive_sign(self, result, rows, now):
        row = next((r for r in rows if r['kind'] == 'sign' and r['label'] == result.candidate), None)
        if not row:
            return
        if result.actionable:
            self.sign_pending = None
            self.mains_status['confirmation'] = None
            self.mains_status['dernier_signe'] = result.label
            self._observe_speech({'type': 'sign_learned', 'sign': result.label})
            if row['action'] in ('STOP', 'FINI'):
                self.command('stop', {})
                self.brain.reason = _('Stop requested by a sign')
            elif self._hand_cooldown('sign:' + result.label, now):
                self.hand_events['sign'] = row['action']
        elif result.status == 'uncertain':
            self.sign_pending = {'label': result.candidate, 'action': row['action'],
                                 'owner': self._current_hand_owner(now), 'until': now + PROVISIONAL_SIGN_CONFIRM_S}
            self.mains_status['confirmation'] = result.confirmation

    def _sign_action(self, c, now, action):
        if action in ('STOP', 'FINI'):
            self.command('stop', {})
            return
        if (action == 'recognize' or action in ('OUI', 'NON') and self.sign_question is None
                or action == 'ENCORE' and self.hand_last_reaction is None):
            self._event(_('Sign recognised: {sign}', sign=action))
            return
        if self._hand_lease_active() or not self._hand_motor_safe(c, now, wheels=False, interrupt=True):
            return
        self._stop_game(_('Sign recognised'))
        self._halt_companion_motion(_('Sign recognised'))
        c.cancel_anim()
        self.brain_generation += 1
        if action == 'VIENS':
            self._hand_move(c, now, 'viens', interrupt=True)
        elif action == 'DORMIR':
            self._halt_companion_motion(_('You suggest I sleep'))
            self.companion_slept_at = now
            self._start_lifecycle('sleep', c)
        elif action == 'ENCORE':
            if self.hand_last_reaction:
                self._companion_react(self.hand_last_reaction, c, now)
        elif action in ('OUI', 'NON'):
            if self.sign_question is not None:
                self.sign_question = None
                self._companion_react('sign_yes' if action == 'OUI' else 'sign_no', c, now)
        else:
            reaction = {'BONJOUR': 'sign_greet', 'JOUER': 'sign_play', 'BRAVO': 'sign_praise'}.get(action)
            if reaction:
                self.hand_last_reaction = reaction
                self._companion_react(reaction, c, now)
                if action == 'JOUER':
                    self.sign_question = 'jouer'
            else:
                self._event(_('Sign recognised'))

    def _enrollment_owner(self, data):
        name = data.get('person') or data.get('owner') or self.face_name
        if not isinstance(name, str) or not name.strip():
            raise ValueError(_('Name the person giving consent.'))
        from .memoire import person_subject
        return person_subject(name[len('personne:'):] if name.startswith('personne:') else name)

    def _hands_command(self, action, data):
        now, c = time.monotonic(), self.client
        if action == 'sign_confirm':
            if type(data.get('yes')) is not bool:
                raise ValueError(_('Answer yes or no with yes.'))
            pending = self.sign_pending
            self.sign_pending = None
            self.mains_status['confirmation'] = None
            if (pending and not self.motion.stop_latched and now < pending['until']
                    and data['yes'] and self._hands_available(c, now)
                    and pending.get('owner') == self._current_hand_owner(now)):
                self.brain.reason = _('Sign confirmed: {sign}', sign=pending['label'])
                self._sign_action(c, now, pending['action'])
            return
        deleting = action in ('gesture_delete', 'sign_delete', 'colour_delete')
        if not deleting and data.get('consent') is not True:
            raise ValueError(_('Your explicit consent is needed for this learning.'))
        owner = self._enrollment_owner(data)
        label = data.get('label', data.get('name'))
        if not isinstance(label, str) or not label.strip() or len(label) > 60 or not label.isprintable():
            raise ValueError(_('Give a name of 1 to 60 characters.'))
        label = label.strip()
        if action in ('colour_learn', 'colour_delete'):
            label = couleurs._name(label)
        if deleting:
            if not self.memoire.is_open:
                raise ValueError(_('Connect Cozmo to open his memory before erasing.'))
            if action == 'colour_delete':
                book = self.colour_books.get(owner)
                if not book or label not in book.names:
                    raise ValueError(_('No matching colour to erase.'))
                if book:
                    book.forget(label)
                    if self.memoire.is_open:
                        self.memoire.save_colour_vocabulary(owner, book.to_dict(), consent=True, compact=True)
            else:
                kind = 'gesture' if action == 'gesture_delete' else 'sign'
                if (owner, kind, label) not in self.hand_templates:
                    raise ValueError(_('No matching model to erase.'))
                self.hand_templates.pop((owner, kind, label))
                if self.mains_status['dernier_signe'] == label:
                    self.mains_status['dernier_signe'] = None
                if self.memoire.is_open:
                    self.memoire.delete_hand_template(kind, label, owner)
            self._clear_hand_activity()
            return
        if not self.memoire.is_open:
            raise ValueError(_('Connect Cozmo to open his memory before learning.'))
        if not self._hands_available(c, now):
            raise RobotError(_('Wait for the companion and his camera to wake up before learning.'))
        if not self.hand_detector or not self.hand_detector.available or not self.mains_status['disponible']:
            raise RobotError(self.mains_status['raison'] or _('Hand detection unavailable.'))
        if (action == 'colour_learn' or action.endswith('_enroll_start')) and (
                self.program.active or self.game.active or self.navigation.active or self.enrolling):
            raise RobotError(_('Stop the current activity before this learning.'))
        if action == 'colour_learn':
            if self.camera_colour_failed:
                raise RobotError(_('Colour frame rate too low to learn a colour.'))
            self._set_camera(c, True, color=True)
            self._halt_companion_motion(_('Learning a colour'))
            self.colour_pending = {'owner': owner, 'name': label, 'until': now + PROVISIONAL_ENROLL_TIMEOUT_S}
            return
        kind = 'gesture' if action.startswith('gesture_') else 'sign'
        if action.endswith('_enroll_start'):
            if (owner, kind, label) not in self.hand_templates and sum(
                    key[0] == owner and key[1] == kind for key in self.hand_templates) >= 24:
                raise ValueError(_('The vocabulary is limited to 24 models per person and per type.'))
            chosen = data.get('action', 'recognize')
            allowed = ('stop', 'viens', 'tourne', 'recognize') if kind == 'gesture' else (
                'BONJOUR', 'JOUER', 'ENCORE', 'FINI', 'STOP', 'OUI', 'NON', 'VIENS', 'DORMIR', 'BRAVO', 'recognize')
            if chosen not in allowed:
                raise ValueError(_('Unknown action for the gesture or the sign.'))
            self._halt_companion_motion(_('Learning a hand'))
            c.cancel_anim()
            self.brain_generation += 1
            self.hand_enrollment = {'kind': kind, 'owner': owner, 'label': label, 'action': chosen,
                                    'samples': [], 'buffer': [], 'candidate': None, 'checked': False,
                                    'until': now + PROVISIONAL_ENROLL_TIMEOUT_S}
        elif action.endswith(('_enroll_sample', '_enroll_finish')):
            enrollment = self.hand_enrollment
            if not enrollment or (owner, kind, label) != (enrollment['owner'], enrollment['kind'], enrollment['label']):
                raise ValueError(_('No matching learning in progress.'))
            if action.endswith('_enroll_sample'):
                burst = tuple(enrollment['buffer'])
                enrollment['buffer'] = []
                if not burst:
                    raise ValueError(_('Show your hand in front of the camera for this demonstration.'))
                try:
                    if kind == 'sign':
                        signes.validate_demonstration(burst)
                    else:
                        gestes_mains.gesture_features(burst)
                except ValueError as exc:
                    raise ValueError(_('Demonstration unusable: do the gesture or the sign again on its own.')) from exc
                if data.get('self_check') is True:
                    candidate = enrollment['candidate']
                    if kind != 'sign' or candidate is None or not candidate.recognize_once(label, burst):
                        raise ValueError(_('Self-check inconclusive: do the sign again on its own.'))
                    enrollment['checked'] = True
                else:
                    if len(enrollment['samples']) >= 5:
                        raise ValueError(_('Five demonstrations at most.'))
                    enrollment['samples'].append(burst)
                enrollment['buffer'] = []
                if kind == 'sign' and len(enrollment['samples']) >= 3:
                    candidate = signes.SignClassifier()
                    try:
                        candidate.enroll(label, enrollment['samples'], consent=True)
                    except ValueError as exc:
                        raise ValueError(_('Sign demonstrations unusable: keep only one person facing the camera and do the learning again.')) from exc
                    combined = candidate.to_dict()
                    for row in self.hand_templates.values():
                        if row['kind'] == 'sign' and row['owner'] == owner and row['label'] != label:
                            combined['templates'].update(row['landmarks']['templates'])
                    enrollment['candidate'] = signes.SignClassifier.from_dict(combined)
            else:
                model = {'gesture': gestes_mains.GestureClassifier, 'sign': signes.SignClassifier}[kind]()
                try:
                    model.enroll(label, enrollment['samples'], consent=True)
                except ValueError as exc:
                    raise ValueError(_('It takes 3 to 5 reliable, distinct demonstrations; sign facing Cozmo.')) from exc
                if kind == 'sign' and not enrollment['checked']:
                    raise ValueError(_('Do the sign again for the self-check with self_check before finishing.'))
                payload = model.to_dict()
                self.memoire.save_hand_template(kind, label, owner, enrollment['action'], payload, consent=True)
                if kind in ('gesture', 'sign'):
                    self._observe_speech({'type': kind + '_learned', kind: label})
                self.hand_templates[(owner, kind, label)] = dict(kind=kind, label=label, owner=owner,
                    action=enrollment['action'], landmarks=payload)
                self._clear_hand_activity()
        else:
            raise ValueError(_('Unknown hand command.'))
        enrollment = self.hand_enrollment
        self.mains_status['apprentissage'] = ({'type': enrollment['kind'], 'nom': enrollment['label'],
            'demonstrations': len(enrollment['samples']), 'autoverifie': enrollment['checked']} if enrollment else None)

    def _on_image(self, client, image):
        captured_at = time.monotonic()
        captured_pose = self._navigation_pose() if client is self.client else None
        captured_head = getattr(getattr(client, 'head_angle', None), 'radians', None)
        captured_reference = self.pose_reference
        with self.lock:
            # Docking needs every image quickly: no face detection meanwhile.
            detector = self.vision if client is self.client and self.fw_dock is None else None
        if detector:
            detector.submit(image)
        self._gaze_image(client, image, captured_at)
        self._hands_image(client, image, captured_at)
        out = io.BytesIO()
        image.save(out, format='JPEG', quality=75)
        with self.lock:
            # Frames still in flight when the camera is switched off must not
            # resurrect a stale image (hardware 2026-11-12: 2 of 3 off cycles).
            if client is self.client and self.camera_enabled:
                self.image = out.getvalue()
                self.raw_image, self.raw_image_at = image, captured_at
                self.raw_image_pose = captured_pose
                self.raw_image_head = captured_head
                self.raw_image_reference = captured_reference
                # The image chunks carry no usable timestamp on this firmware: robot clock at arrival.
                self.raw_image_ts = getattr(client, 'last_image_timestamp', None) or getattr(self, 'robot_ts', None)

    def _firmware_details(self):
        from pycozmo.protocol_declaration import FIRMWARE_VERSION
        return describe_firmware(getattr(self.client, 'robot_fw_sig', None), FIRMWARE_VERSION)

    def diagnostics(self):
        """Small allowlisted report for sharing; never copy status or device IDs."""
        from datetime import datetime, timezone
        from .software import runtime_software
        software = runtime_software()
        with self.lock:
            now, c = time.monotonic(), self.client
            age = max(0, now - self.state_at) if self.state_at is not None else None
            flags = getattr(c, 'robot_status', None)
            linked = bool(c and c.conn.state == c.conn.CONNECTED)
            phase = self.phase
            if phase == 'connected' and (not linked or age is not None and age >= self.TELEMETRY_TIMEOUT):
                phase = 'lost'
            return {'format': 'cozmo-rea.diagnostics', 'version': 1,
                    'generated_at': datetime.now(timezone.utc).isoformat(),
                    'software': software,
                    'connection': {'phase': phase, 'lifecycle': self.lifecycle,
                                   'link_connected': linked,
                                   'telemetry_age_s': round(age, 2) if age is not None else None,
                                   'telemetry_fresh': bool(phase == 'connected' and linked and age is not None and age < self.TELEMETRY_TIMEOUT),
                                   'robot_flags': flags if type(flags) is int and 0 <= flags <= 0xffffffff else None},
                    'firmware': self._firmware_details(),
                    'features': {'companion': self.brain.state, 'game': self.game.state,
                                 'program': self.program.state, 'navigation': self.navigation.state,
                                 'camera_enabled': self.camera_enabled,
                                 'external_resources_enabled': self.media.external_enabled},
                    'limitations': [_('Declared metadata, with no proof of authenticity or hardware compatibility.'),
                                    _('The package version and the fingerprints of six sources prove neither the full revision nor the code actually running.')]}

    def _camera_reward(self, kind, now):
        """Ephemeral UI event, never written to memory or sent to image processing."""
        self.camera_reward_serial += 1
        self.camera_reward = {'kind': kind, 'id': self.camera_reward_serial, 'until': now + 4}

    def _camera_effects_status(self, now):
        reward = self.camera_reward
        return {'shaken': bool(self._shake_priority(now) or now < self._shake_motion_until),
                'reward': ({'kind': reward['kind'], 'id': reward['id'],
                            'remaining_s': max(0, reward['until'] - now)}
                           if reward and now < reward['until'] and not self.motion.stop_latched else None)}

    def _face_boxes_status(self, now):
        """Reuse recognised detections, clipped to the image; freshness is capture age."""
        age = now - self.face_capture_at
        if not self.vision or not self.camera_enabled or not 0 <= age < 2:
            return []
        width, height = self.face_width, self.hand_image_height
        names = self.face_names or ([self.face_name] if len(self.faces) == 1 else [])
        boxes = []
        for (x, y, w, h), name in zip(self.faces, names):
            if not name:
                continue
            left, top = max(0., min(1., x / width)), max(0., min(1., y / height))
            right, bottom = max(left, min(1., (x + w) / width)), max(top, min(1., (y + h) / height))
            if right > left and bottom > top:
                boxes.append({'name': name, 'x': left, 'y': top, 'width': right - left,
                              'height': bottom - top, 'remaining_s': 2 - age})
        return boxes

    def status(self):
        with self.lock:
            c = self.client
            now = time.monotonic()
            if self.rest_return_error and (now >= self.rest_return_error_until
                                          or c is not None and c.robot_status & 0x1000):
                self.rest_return_error = None
            result = {'phase': self.phase, 'error': self.error, 'telemetry': None,
                      'navigation': self.navigation.snapshot(),
                      'lifecycle': self.lifecycle,
                      'lifecycle_variant': self.lifecycle_variant if self.lifecycle == 'waking' else None,
                      'life': self._life_status(),
                      'vie': dict(self.life_info) if self.life_info else None,
                      'besoins': self._needs_status(),
                      'voice_variant': self.voice_variant,
                      'voix': self._voice_status(),
                      'regard': dict(self.regard_status),
                      'mains': self._hands_status(now),
                      'volume_percent': self.volume_percent,
                      'game': {**self._game_snapshot(), 'name': (self.game_preparation['name'] if self.game_preparation else self.game_name),
                               'preparation': ({key: value for key, value in self.game_preparation.items()
                                                if key in ('name', 'state', 'message')} if self.game_preparation else None),
                               'light_error': self.game_light_error},
                      'apprentissage': self._learning_status(now),
                      'progress': self.progress.snapshot(),
                      'memory': self._cached_memory_snapshot(),
                      'rencontre': self._meeting_status(),
                      'program': self.program.snapshot(),
                      'firmware_details': self._firmware_details(),
                      'camera_effects': self._camera_effects_status(now),
                      'companion': {'enabled': self.brain.enabled, 'stopped': self.motion.stop_latched,
                                    'resume_blockers': self._companion_resume_blockers(now),
                                    'rest_return': {'active': self.home_purpose == 'rest' and bool(
                                        self.pending_home or self.docking or self.charger_search),
                                                    'error': self.rest_return_error},
                                    'pause_reason': self._companion_pause_reason(now),
                                    'paused': bool(not self.brain.enabled or self.enrolling or self.hand_enrollment
                                                   or self.colour_pending), 'state': self.brain.state,
                                    'mood': {name: round(value, 3) for name, value in self.humeurs.values().items()},
                                    'mood_cause': {name: self.humeurs.cause(name) for name in MOODS},
                                    'reason': self.brain.reason, 'low_battery_voltage': self.low_battery_voltage,
                                    'wheels': self.companion_wheels, 'orientation': self.companion_orientation,
                                    'redressement': {'phase': self.self_righting.phase,
                                                     'attempts': self.self_righting.attempts,
                                                     'active': self.self_righting.active,
                                                     'debug': self.self_righting.debug,
                                                     'still_for': (round(now - self.self_righting.still_since, 1)
                                                                   if self.self_righting.still_since is not None else None),
                                                     'blockers': (self._self_right_diagnosis(now)
                                                                  if self.self_right_back else [])},
                                    'reacting': now < self.companion_busy_until,
                                    'exploring': self.explore is not None, 'explore': self.companion_explore,
                                    'cube_game': self.cube_play.game if self.cube_play else None,
                                    'cube_watch': {'looks': self.cube_looks, 'error': self.cube_look_error,
                                                   'seen_age_s': round(now - self.cube_seen['at'], 1) if self.cube_seen else None,
                                                   'distance_mm': round(self.cube_seen['distance']) if self.cube_seen else None},
                                    'charger_known': self._valid_home() is not None,
                                    'battery_low_voltage': self.brain.battery_low,
                                    'battery_critical_voltage': self.brain.battery_critical,
                                    'battery': self._battery_status(now)},
                      'fw_dock': {'active': self.fw_dock is not None, 'log': self.fw_dock_log[-25:]},
                      'link_gaps': self.link_gaps[-10:],
                      'events': self.event_journal.records(),
                      'motion': bool(self.motion_at and now - self.motion_at < 1.5),
                      'objects': [{'factory_id': ident, 'type': o['type'], 'type_value': o['type_value'],
                                   'rssi': o['rssi'], 'age_s': round(now-o['seen_at'], 1),
                                   'saved': ident in self.saved_cubes,
                                   'connected': any(cube['factory_id'] == ident for cube in self.cube_connections.values())}
                                  for ident, o in self.objects.items() if now-o['seen_at'] < 30],
                      'saved_cubes': {'state': self.saved_cubes_state, 'count': len(self.saved_cubes)},
                      'world': {name[-5:].lower(): self.world.where(name, now) for name in CUBES},
                      'cubes_multi': self._cubes_multi_snapshot(now),
                      'cubes': [{'object_id': object_id, **cube} for object_id, cube in self.cube_connections.items()]}
            result['cube_diagnostics'] = list(self.cube_diagnostics)
            result['charger_exit'] = dict(self.charger_exit_result, active=self.charger_exit is not None)
            result['charger_search'] = dict(self.charger_search_result, active=self.charger_search is not None)
            result['docking'] = dict(self.docking_result, active=self.docking is not None,
                                     home_known=self._valid_home() is not None)
            if self.phase == 'connected' and c:
                if c.conn.state != c.conn.CONNECTED or (self.state_at is not None and time.monotonic() - self.state_at > self.TELEMETRY_TIMEOUT):
                    result['phase'] = 'lost'
                    return result
                if self.state_at is not None:
                    pose = self._navigation_pose()
                    result['telemetry'] = {
                        'battery_voltage': c.battery_voltage,
                        'head_deg': math.degrees(c.head_angle.radians),
                        'lift_mm': c.lift_position.height.mm,
                        'left_mmps': c.left_wheel_speed.mmps,
                        'right_mmps': c.right_wheel_speed.mmps,
                        'x_mm': c.pose.position.x, 'y_mm': c.pose.position.y,
                        'heading_rad': pose.heading_rad if pose else None,
                        'origin_id': pose.origin_id if pose else None,
                        'pose_frame_id': pose.frame_id if pose else None,
                        'pose_reference': self.pose_reference if pose else None,
                        'status': c.robot_status,
                        'age_s': round(time.monotonic() - self.state_at, 1),
                        'accel_mmps2': self._accel(c),
                        'gyro': self._gyro(c),
                        # On the charger the voltage reflects the charger, not the battery.
                        'battery_percent': None if c.robot_status & 0x1000 else battery_percent(c.battery_voltage),
                        'charging': bool(c.robot_status & 0x2000),
                        'touch_raw': getattr(c, 'backpack_touch', None),
                        'cliff_raw': getattr(c, 'cliff_raw', None),
                        'pitch_rad': getattr(getattr(c, 'pose_pitch', None), 'radians', None),
                    }
                result['firmware'] = result['firmware_details']['version']
                result['camera'] = self.camera_enabled
                result['vision'] = {'enabled': self.vision is not None,
                                    'boxes': self._face_boxes_status(now),
                                    'faces': len(self.faces) if time.monotonic() - self.face_time < 2 else 0,
                                    'name': self.face_name if time.monotonic() - self.face_time < 2 else None,
                                    'autonomy': self.autonomy,
                                    'searching': self.searching,
                                    'search_reason': self.search_reason}
            return result

    def _on_detection(self, faces, width, height, detected_at, identity=None, motion=0.0, names=None):
        with self.lock:
            if not self.vision or self.phase != 'connected' or detected_at < self.face_capture_at:
                return
            captured_at = self.face_capture_at = detected_at
            # Recognition can be slow: presence/greetings keep their arrival-time
            # semantics, while gaze alone uses capture age to reject stale points.
            detected_at = time.monotonic()
            previously_visible = bool(self.faces) and detected_at - self.face_time < 2
            self.faces, self.face_time, self.face_name = faces, detected_at, identity
            self.face_count = len(faces)
            self.hand_image_height = max(1, height)
            names = list(names) if names and len(names) == len(faces) else None
            self.face_names, self.face_width = names, max(1, width)
            if detected_at - captured_at <= self.GAZE_FACE_MAX_AGE_S:
                self._gaze_face_candidates(faces, names or [identity] * len(faces), width, height, captured_at)
            for name in (names or [identity]) if faces else ():
                if name:
                    self.people_seen[name] = detected_at
            if faces:
                self.last_face_seen_at = detected_at
                self._note_face_size(max(face[2] for face in faces) / max(width, 1), detected_at)
            if faces and not previously_visible and (not self.last_face_event_at or detected_at - self.last_face_event_at >= 5):
                self._event(_('Face detected'))
                self.last_face_event_at = detected_at
            c = self.client
            if (c and motion > .10 and not self.searching and not (c.robot_status & (0x1 | 0x8000))
                    and c.robot_status & 0x200 and detected_at - self.last_auto_move > 1):
                if not self.motion_at or detected_at - self.motion_at > 8:
                    self._event(_('Visible movement'))
                self.motion_at = detected_at
            if faces and self.searching and c:
                self._stop_search(_('Face found'))
            if ((not self.brain.enabled and self.autonomy or self.brain.enabled and detected_at < self.face_follow_until)
                    and self.lifecycle == 'awake' and faces and c and c.conn.state == c.conn.CONNECTED and self.state_at is not None
                    and not c.robot_status & (0x8 | 0x20 | 0x4000)
                    and (not self.brain.enabled or self.brain.state != 'resting')
                    and detected_at - self.state_at < self.TELEMETRY_TIMEOUT
                    and detected_at - self.last_auto_move >= .35
                    and detected_at >= self.cube_glance_until and not self.enrolling
                    and not self._shake_priority(detected_at)
                    and not self._hand_owns_motion()):
                x, y, w, h = self._focus_face(faces, names)
                error = (y + h / 2) / height - .5
                if abs(error) > .10:
                    current = math.degrees(c.head_angle.radians)
                    desired = min(35, max(-20, current - max(-8, min(8, error * 25))))
                    self.motion.head('compagnon', c, math.radians(desired))
                    self._note_gaze_follower('head', detected_at)
                    self.last_auto_move = detected_at
            if self.brain.enabled and c:
                self._update_gaze(c, detected_at, captured_at)

    def _focus_face(self, faces, names):
        """The face to look at: with several people, the best known one recognized (B6); else the largest."""
        if names and len(faces) > 1:
            known = [(self._familiar(name)['visits'], face[2] * face[3], face) for face, name in zip(faces, names) if name]
            if known:
                return max(known, key=lambda item: item[:2])[2]
        return max(faces, key=lambda face: face[2] * face[3])

    # A face ~15 cm wide filling 45 % of the 320-px image is ~30 cm from the camera;
    # growing by a third within 1.5 s means someone leaning in fast.
    FACE_CLOSE_FRACTION = .45
    FACE_APPROACH_GROWTH = 1.35
    FACE_APPROACH_MIN_FRACTION = .28

    def _note_face_size(self, fraction, now):
        self.face_sizes = [(t, f) for t, f in self.face_sizes if now - t <= 1.5] + [(now, fraction)]
        oldest = self.face_sizes[0][1]
        if fraction >= self.FACE_CLOSE_FRACTION or (
                fraction >= self.FACE_APPROACH_MIN_FRACTION and fraction >= oldest * self.FACE_APPROACH_GROWTH):
            self.face_close_at = now

    # --- Table edges: blind moves only where they are safe -----------------
    def _turn_safe(self, now):
        """No known edge within reach of the body corners (edges are only known with a pose)."""
        pose = self._navigation_pose()
        return pose is None or self.table.can_turn(pose.x_mm, pose.y_mm, pose.origin_id, now)

    def _backup_room(self, limit_mm):
        pose = self._navigation_pose()
        if pose is None:
            return 0.0
        return self.table.backup_room(pose.x_mm, pose.y_mm, pose.heading_rad, pose.origin_id, limit_mm)

    def _edge_note(self, message, now, *, force=False):
        if force or now - self.edge_note_at >= 5.0:
            self.edge_note_at = now
            self._event(message)

    LIFT_EDGE_LEAD_S = 2.5            # the cliff bit can come this long before the lift bit
    PUT_DOWN_GRACE_S = 1.5            # after being put down, wheels settle on the table

    def _edge_guard_applies(self, flags):
        """Companion moves only; the charger approach, climb and exit handle the platform edge."""
        return (self.brain.enabled and self.lifecycle == 'awake' and not flags & (0x8 | 0x20 | 0x1000 | 0x2000)
                and self.docking is None and self.charger_exit is None and self.charger_search is None
                and self.fw_dock is None and not self.program.active and not self.game.active)

    def _halt_companion_motion(self, reason):
        self.face_follow_until = 0.0
        self._stop_explore(reason)
        self._stop_cube_search()
        self._stop_put_down()
        if self.cube_play is not None:
            self._stop_cube_play(reason)
        if self.navigation.active:
            self._stop_navigation('requested_stop')
        if self.searching:
            self._stop_search(reason)
        self.drive_deadline = 0
        self.search_wheels_active = False
        if self.client:
            self.motion.wheels('compagnon', self.client, 0, 0)

    def _edge_tick(self, now):
        c = self.client
        if c is None or self.phase != 'connected' or self.state_at is None or now - self.state_at > self.TELEMETRY_TIMEOUT:
            return
        if self.self_right_back or self.self_righting.active:
            return  # The inverted sensor sees air, not a usable table edge.
        flags = self._edge_flags(c)
        pose = self._navigation_pose()
        if pose is not None and not flags & (0x8 | 0x20):
            self.table.note_pose(pose.x_mm, pose.y_mm, pose.heading_rad, pose.origin_id)
        if flags & (0x8 | 0x20):
            # Lifted: the cliff sensor already saw "a drop" before the lift was reported, and sees
            # one again while being put down. None of that is a table edge.
            if now >= self.edge_grace_until:
                self.table.forget_edges_since(now - self.LIFT_EDGE_LEAD_S)
            self.edge_grace_until = now + self.PUT_DOWN_GRACE_S
        if self._near_charger(now):
            # Platform dips and contact flicker never create a retreat or a table edge.
            if self.charger_edge.void or self.cliff_retreat is not None:
                self.cliff_retreat = None
                self._halt_companion_motion(_('Real drop detected (raw sensor)') if self.charger_edge.void
                                            else _('Near the charger'))
                self.motion.halt(c)
            if self.charger_edge.void and not self.charger_void_noted:
                self.charger_void_noted = True
                self._edge_note(_('Real drop detected (raw sensor): I stop moving'), now, force=True)
            return
        # The charger platform edge looks like a drop while climbing on or off: not a table edge.
        if (flags & 0x4000 and pose is not None and not flags & (0x8 | 0x20 | 0x1000) and now >= self.edge_grace_until
                and self.charger_exit is None and self.docking is None and self.charger_search is None):
            self.table.note_edge(pose.x_mm, pose.y_mm, pose.heading_rad, pose.origin_id, now)
        if self.cliff_retreat is not None:
            self._cliff_retreat_tick(c, pose, flags, now)
            return
        if not flags & 0x4000 or flags & (0x8 | 0x20):
            self.edge_stuck = False
        if not self._edge_guard_applies(flags) or now < self.edge_grace_until:
            return
        if flags & 0x4000:
            if self.explore is not None:
                return                     # exploration has its own edge reflex
            if (self.drive_deadline or now < self.face_follow_until or flags & 0x8000 or self.cube_play is not None
                    or self.cube_search is not None or self.navigation.active or self.searching):
                self._halt_companion_motion(_('Edge detected'))
            if flags & 0x40:
                c.cancel_anim()            # no lift or head swing with the front over a drop
            if pose is None or not self.companion_wheels or self.edge_stuck:
                self._edge_note(_('At the edge: I stop moving'), now)
                return
            self.cliff_retreat = CliffRetreat(pose.x_mm, pose.y_mm, pose.heading_rad, now,
                                              self._backup_room(CliffRetreat.BACKUP_MM))
            self._event(_('Edge detected: I back away'))
            self._run_retreat_commands(c, self.cliff_retreat.first(), now)
            return
        if pose is None or now < self.edge_quiet_until:
            return
        # Moves already under way: stop a blind one that leaves known floor or nears an edge.
        # Measured speeds: one tread starting before the other is neither a backup nor a turn yet.
        left, right = pose.left_mmps, pose.right_mmps
        if left < -5 and right < -5 and self._backup_room(15.0) < 10.0:
            message = _('Reversing stopped ({activity}): unknown floor behind', activity=self._moving_activity(now))
        elif left * right < -25 and not self._turn_safe(now):
            message = _('Turn stopped ({activity}): edge too close', activity=self._moving_activity(now))
        else:
            return
        self._halt_companion_motion(message)
        self._edge_note(message, now)

    def _moving_activity(self, now):
        for name, active in ((N_('exploration'), self.explore is not None), (N_('cube game'), self.cube_play is not None),
                             (N_('putting down'), self.put_down_run is not None), (N_('cube search'), self.cube_search is not None),
                             (N_('route'), self.navigation.active), (N_('face search'), self.searching),
                             (N_('face following'), now < self.face_follow_until)):
            if active:
                return i18n._(name)
        return _('reversing or turning')

    def _cliff_retreat_tick(self, c, pose, flags, now):
        run = self.cliff_retreat
        if (flags & (0x8 | 0x20 | 0x1000) or not self.brain.enabled or self.lifecycle != 'awake'
                or not self.companion_wheels or pose is None):
            self.cliff_retreat = None
            self.motion.wheels('securite', c, 0, 0)
            self.drive_deadline = 0
            return
        can_turn = self.table.can_turn(pose.x_mm, pose.y_mm, pose.origin_id, now)
        self._run_retreat_commands(c, run.step(pose.x_mm, pose.y_mm, pose.heading_rad, bool(flags & 0x4000),
                                               now, can_turn), now)

    def _run_retreat_commands(self, c, commands, now):
        for command in commands:
            kind = command[0]
            if kind == 'wheels':
                self.motion.wheels('securite', c, command[1], command[2])
                self.search_wheels_active = True
                self.drive_deadline = now + 0.6
            elif kind == 'stop':
                self.motion.wheels('securite', c, 0, 0)
                self.drive_deadline = 0
            elif kind == 'react':
                self._companion_react(command[1], c, now)
            elif kind == 'done':
                self.cliff_retreat = None
                self.drive_deadline = 0
                self.search_wheels_active = False
                self.edge_stuck = command[1] == 'stuck'
                self.edge_quiet_until = now + 0.8
                self._event({'safe': _('Away from the edge'), 'backed': _('Backed away from the edge (no room to turn)'),
                             'stuck': _('Still at the edge: I stop moving')}[command[1]])

    def _back_away(self, c, now):
        flags = self._edge_flags(c)
        if (not self.companion_wheels or flags & (0x8 | 0x20 | 0x1000 | 0x2000) or self.navigation.active
                or self.docking is not None or self.charger_search is not None):
            return
        # Blind (the cliff sensor looks forward): at most ~6 cm, onto floor already stood on.
        room = self._backup_room(60.0)
        if room < 20.0 or self.cliff_retreat is not None:
            return
        self._stop_search(_('Backing up'))
        self.motion.wheels('compagnon', c, -40.0, -40.0, deadline=self.motion.clock() + room / 40.0)
        self.search_wheels_active = True
        self.drive_deadline = now + room / 40.0

    FACE_TURN_MMPS = 22.0
    FACE_TURN_DEADBAND = .12           # fraction of the image width off-center

    def _follow_face_with_body(self, c, error, now):
        """Small in-place turns toward a face, while greeting or tracking it (not on the charger)."""
        flags = self._edge_flags(c)
        if (now >= self.face_follow_until or not self.brain.enabled or not self.companion_wheels
                or self._shake_priority(now)
                or self._hand_owns_motion()
                or flags & (0x8 | 0x20 | 0x1000 | 0x2000 | 0x4000) or self.explore is not None or self.searching
                or self.docking is not None or self.charger_search is not None or self.charger_exit is not None
                or self.navigation.active or self.cliff_retreat is not None or abs(error) <= self.FACE_TURN_DEADBAND
                or not self._turn_safe(now)):
            return
        # Face to the right of the image (error > 0): turn right (clockwise).
        sign = -1.0 if error > 0 else 1.0
        self.motion.wheels('compagnon', c, -self.FACE_TURN_MMPS * sign, self.FACE_TURN_MMPS * sign)
        self.search_wheels_active = True
        self.drive_deadline = time.monotonic() + .25

    # --- Cubes seen by the camera, and playing with them -------------------
    CUBE_WATCH_PERIOD = 1.5
    CUBE_GLANCE_PERIOD = 12.0
    CUBE_SIDE_FACES = ('_FRONT', '_BACK', '_LEFT', '_RIGHT')
    CUBE_HALF_MM = 22.0

    def _cube_watch_tick(self, now):
        c = self.client
        if (c is None or not (self.learning_mode or self.brain.enabled or self.game.active and self.game_name == 'cache_cache')
                or self.lifecycle != 'awake' or not self.camera_enabled
                or self.enrolling or self._hand_owns_motion()
                or self.docking is not None or self.charger_search is not None or self.charger_exit is not None
                or self.fw_dock is not None
                or (self.cube_watch_worker is not None and self.cube_watch_worker.is_alive())
                or (now < self.cube_watch_next and not self.cube_look_wanted)):
            return
        if self._marker_catalog_loaded() is None or self.raw_image is None:
            return
        pose = self._navigation_pose()
        if pose is None or (self.raw_image_reference is not None and self.raw_image_reference != self.pose_reference):
            return
        # Head raised (following a face): cubes on the table are out of view. Glance down now and then.
        head_deg = math.degrees(c.head_angle.radians)
        if (self.learning_mode is None and head_deg > 8 and now >= self.cube_glance_next and self.cube_play is None and self.explore is None
                and now >= self.object_follow_until
                and (self.cube_seen is None or now - self.cube_seen['at'] > 12)):
            self.cube_glance_next = now + (self.CUBE_TIGHT_PERIOD if now < self.cube_tight_until
                                           else self.CUBE_GLANCE_PERIOD)
            self.cube_glance_until = now + 2.5
            self.cube_glance_from = c.head_angle.radians
            self.motion.head('compagnon', c, math.radians(-5))
            self.cube_watch_next = now + 1.0         # look once the head is down
            return
        self.cube_watch_next = now + (self.LEARNING_CUBE_LOOK_PERIOD_S if self.learning_mode else self.CUBE_WATCH_PERIOD)
        wanted, self.cube_look_wanted = self.cube_look_wanted, False
        if self.raw_image_pose is not None and self.raw_image_pose.origin_id == pose.origin_id:
            pose = self.raw_image_pose
        image, head = self.raw_image, math.degrees(self.raw_image_head if self.raw_image_head is not None else c.head_angle.radians)
        still = not self.drive_deadline and abs(pose.left_mmps) < 1 and abs(pose.right_mmps) < 1
        worker = threading.Thread(target=self._watch_cubes, daemon=True,
                                  args=(image, (pose.x_mm, pose.y_mm, pose.heading_rad), head, wanted),
                                  kwargs={'origin': pose.origin_id, 'still': still,
                                          'observed_at': self.raw_image_at,
                                          'generation': self.connection_generation, 'client': c,
                                          'reference': self.pose_reference})
        self.cube_watch_worker = worker
        worker.start()

    def _watch_cubes(self, image, pose, head, wanted, origin=None, still=False, generation=None, client=None,
                     observed_at=None, reference=None):
        from .perception import detect_markers, sightings
        try:
            detection = detect_markers(self._marker_catalog, image)
            markers = [s for s in sightings(detection, pose, head, time.monotonic())
                       if s.kind == 'cube']
            found = [s for s in markers if s.name.endswith(self.CUBE_SIDE_FACES) and s.normals]
            error = None
        except Exception as exc:
            markers, found, error = [], [], type(exc).__name__ + ': ' + str(exc)[:80]
        debug = os.environ.get('COZMO_SEARCH_DEBUG')
        if debug:
            try:
                image.save(os.path.join(debug, f'cube-{time.time():.2f}-h{head:.0f}.png'))
            except (OSError, AttributeError):
                pass
        with self.lock:
            if generation is not None and (generation != self.connection_generation or client is not self.client):
                return
            if reference is not None and reference != self.pose_reference:
                return
            now = time.monotonic()
            self.cube_look_at = now
            self.cube_looks += 1
            self.cube_look_error = error
            self.gaze_cube = None
            if error is None and observed_at is not None and now - observed_at < self.GAZE_FRAME_MAX_AGE_S:
                rows = [row for row in detection.get('observations', ())
                        if (row.get('match') or {}).get('accepted')
                        and 'LIGHTCUBE' in row['match'].get('name', '')]
                if rows:
                    row = rows[0]
                    corners = row['corners_xy']
                    point = (sum(p[0] for p in corners) / len(corners) / image.width,
                             sum(p[1] for p in corners) / len(corners) / image.height)
                    self.gaze_cube = (regard.Target('cube:' + row['match']['name'], 'cube', point), observed_at)
            if error is None and origin is not None:
                self._world_look(markers, found, pose, origin, head, still, now,
                                 observed_at=observed_at)
                self._world_geometry(detection, pose, origin, head, observed_at, now)
            if not found:
                return
            nearest = min(found, key=lambda s: s.distance_mm)
            # The cube centre sits behind its face marker, along the marker normal.
            n = nearest.normals[0]
            xy = (nearest.x_mm - self.CUBE_HALF_MM * math.cos(n), nearest.y_mm - self.CUBE_HALF_MM * math.sin(n))
            first = self.cube_seen is None or now - self.cube_seen['at'] > 10
            self.cube_seen = {'at': observed_at if observed_at is not None else now, 'xy': xy, 'name': nearest.name, 'distance': nearest.distance_mm,
                              'normals': tuple(nearest.normals)}
            if first:
                self._event(_('Cube seen at {distance} cm', distance='%.0f' % (nearest.distance_mm / 10)))
                self._remember('cube_retrouve')
                self._life_tick(force=True)

    def _world_geometry(self, detection, pose, origin, head, observed_at, now):
        from .piles import positions_from_detection
        if observed_at is None or not 0 <= now - observed_at <= OBSERVATION_MAX_AGE_S:
            return
        mapping = {row['match']['name']: self._marker_cube(row['match']['name'])
                   for row in detection.get('observations', ()) if (row.get('match') or {}).get('name')}
        try:
            positions = positions_from_detection(detection, head, observed_at, mapping,
                                                frame_id=(self.pose_reference, origin))
        except (ValueError, KeyError):
            return
        c, sn = math.cos(pose[2]), math.sin(pose[2])
        self.world.seen_3d([replace(p, center_mm=(pose[0] + p.center_mm[0] * c - p.center_mm[1] * sn,
            pose[1] + p.center_mm[0] * sn + p.center_mm[1] * c, p.center_mm[2])) for p in positions], now)

    def _world_look(self, markers, found, pose, origin, head, still, now, observed_at=None):
        """Tell the world model what a camera look saw, and what it should have seen."""
        current = self._navigation_pose()
        if current is None or current.origin_id != origin:
            return
        home = self._valid_home()
        for name in CUBES:
            sides = [s for s in found if self._marker_cube(s.name) == name]
            if sides:
                s = min(sides, key=lambda s: s.distance_mm)
                n = s.normals[0]
                xy = (s.x_mm - self.CUBE_HALF_MM * math.cos(n), s.y_mm - self.CUBE_HALF_MM * math.sin(n))
                self.world.seen(name, xy, origin, s.distance_mm, now, home=home)
                self._discover_cube(name)
                if (self.game.active and isinstance(self.game, CacheCacheGame)
                        and (observed_at is None or self.game.search_started is not None
                             and observed_at >= self.game.search_started)):
                    ident = next((i for i, cube in self.cube_connections.items()
                                  if self._cube_name(cube['type']) == name), None)
                    self._game_input('cube_seen', ident, now, s.distance_mm)
        if still and self.cube_play is None and self.fw_dock is None and self.put_down_run is None:
            seen = {self._marker_cube(s.name) for s in markers}
            for name in self.world.looked(seen, pose, origin, head, now):
                self._event(_('Cube missing: {where}', where=self.world.where(name, now)['phrase']))
        if not self.brain.enabled or self.lifecycle != 'awake':
            self._world_changes_tick()

    CUBE_SEARCH_STEP_RAD = math.radians(45)
    CUBE_SEARCH_STEPS = 8

    def _start_cube_search(self, c, now, game=False):
        flags = self._edge_flags(c)
        pose = self._navigation_pose()
        look_only = game and (self.game.stage == 'bebe' or not self.companion_wheels or bool(flags & (0x1000 | 0x2000)))
        if (pose is None or not game and not self.companion_wheels or flags & (0x8 | 0x20 | 0x4000)
                or not game and flags & (0x1000 | 0x2000)
                or self.cube_play is not None or self.cube_search is not None):
            if game and self.cube_search is None:
                self._stop_game(_('I cannot look for the cube in this position.'))
            return
        unsafe_turn = self.cliff_retreat is not None or not self._turn_safe(now)
        if unsafe_turn and not look_only:
            self._edge_note(_('No cube search: edge too close to turn'), now)
            if not game:
                return
            look_only = True
            self.game.phrase = _('The edge is too close: I look for the cube with my eyes, without turning.')
        self._stop_search(_('Looking for the cube'))
        if not game:
            self._announce_intention('chercher_cube', c, now)
        head = getattr(c, 'head_angle', None)
        self.cube_glance_from = head.radians if head is not None else None
        self.motion.head(('sequence' if self.game.active else 'compagnon'), c, math.radians(-5))
        self.cube_glance_until = now + 60.0          # keep the head down: no face following meanwhile
        self.cube_search = {'step': 0, 'phase': 'settle', 'until': now + 1.2, 'from': pose.heading_rad,
                            'looked': self.cube_looks, 'started': now, 'game': game, 'look_only': look_only}
        aim = None if look_only else self._cube_search_aim(pose)
        if game and not look_only:
            name = self._cube_name(self.cube_connections[self.game.object_id]['type'])
            cube = self.world.cubes.get(name)
            if cube and cube.xy and cube.valid and cube.origin == pose.origin_id:
                aim = math.atan2(cube.xy[1] - pose.y_mm, cube.xy[0] - pose.x_mm)
        if aim is not None:
            self.cube_search.update(phase='aim', heading=aim, until=now + 6.0)
            self._event(_('I am looking for the cube, first where I saw it'))
        else:
            self._event(_('I am looking for the cube'))

    CUBE_AIM_TOLERANCE_RAD = math.radians(15)

    def _cube_search_aim(self, pose):
        """The heading toward the last known place of the cube that moved last, if it is worth turning there."""
        moved = [c for c in self.world.cubes.values()
                 if c.displaced and c.valid and c.origin == pose.origin_id and c.moved_at is not None]
        if not moved:
            return None
        cube = max(moved, key=lambda c: c.moved_at)
        heading = math.atan2(cube.xy[1] - pose.y_mm, cube.xy[0] - pose.x_mm)
        return heading if abs(angle(heading - pose.heading_rad)) > self.CUBE_AIM_TOLERANCE_RAD else None

    def _stop_cube_search(self, reason=None):
        if self.cube_search is None:
            return
        self.intentions.discard('chercher_cube')
        self.cube_search = None
        self.cube_glance_until = 0.0
        self.drive_deadline = 0
        if self.client:
            try:
                self.motion.wheels('compagnon', self.client, 0, 0)
            except Exception:
                pass
        if reason:
            self._event(reason)

    def _cube_search_tick(self, now):
        run, c = self.cube_search, self.client
        if run is None:
            return
        flags = c.robot_status if c is not None and type(c.robot_status) is int else 0
        game = run.get('game', False)
        if (c is None or not (self.game.active if game else self.brain.enabled) or self.lifecycle != 'awake'
                or flags & (0x8 | 0x20 | 0x4000) or not game and flags & 0x1000
                or not run.get('look_only') and not self.companion_wheels
                or self.state_at is None or now - self.state_at > self.TELEMETRY_TIMEOUT
                or not game and now - run['started'] > 60):
            self._stop_cube_search(_('Cube search interrupted'))
            return
        if not game and self.cube_seen and now - self.cube_seen['at'] < 2:
            self._finish_intention('chercher_cube', 'completed', c)
            self._stop_cube_search(_('Cube found'))
            return
        pose = self._navigation_pose()
        if pose is None:
            return
        if game and not run.get('look_only') and (self.cliff_retreat is not None or not self._turn_safe(now)):
            self.motion.wheels(('sequence' if self.game.active else 'compagnon'), c, 0, 0)
            self.drive_deadline = 0
            run.update(look_only=True, phase='settle', until=now + .8)
            self.game.phrase = _('The edge is too close: I look for the cube with my eyes, without turning.')
            self._event(self.game.phrase)
        if run['phase'] == 'aim':
            left = angle(run['heading'] - pose.heading_rad)
            if flags & 0x4000 or not self._turn_safe(now):
                self._stop_cube_search(_('Cube search stopped: edge too close to turn'))
            elif abs(left) <= self.CUBE_AIM_TOLERANCE_RAD or now >= run['until']:
                self.motion.wheels(('sequence' if self.game.active else 'compagnon'), c, 0, 0)
                self.drive_deadline = 0
                run.update(phase='settle', until=now + 0.8)
            else:
                speed = math.copysign(22.0, left)
                self.motion.wheels(('sequence' if self.game.active else 'compagnon'), c, -speed, speed)
                self.drive_deadline = now + 0.6
        elif run['phase'] == 'settle' and now >= run['until']:
            run.update(phase='look', looked=self.cube_looks, until=now + 2.5)
            self.cube_look_wanted = True
        elif run['phase'] == 'look' and (self.cube_looks > run['looked'] or now >= run['until']):
            if game:
                self.game.search_step_done(now)
                self._dispatch_game_actions(now)
                if self.cube_search is None:
                    return
            if run.get('look_only'):
                run.update(phase='settle', until=now + .8)
                return
            if run['step'] + 1 >= self.CUBE_SEARCH_STEPS:
                if game:
                    self.game.timeout(now)
                    self._dispatch_game_actions(now)
                    return
                self._finish_intention('chercher_cube', 'failed', c)
                self._world_record('cube_perdu')
                self._stop_cube_search(_('Cube not found'))
                return
            run.update(phase='turn', step=run['step'] + 1, from_heading=pose.heading_rad, until=now + 4.0)
        elif run['phase'] == 'turn':
            turned = abs(angle(pose.heading_rad - run['from_heading']))
            if flags & 0x4000 or not self._turn_safe(now):
                self._stop_cube_search(_('Cube search stopped: edge too close to turn'))
                return
            if turned >= self.CUBE_SEARCH_STEP_RAD or now >= run['until']:
                self.motion.wheels(('sequence' if self.game.active else 'compagnon'), c, 0, 0)
                self.drive_deadline = 0
                run.update(phase='settle', until=now + 0.8)
            else:
                self.motion.wheels(('sequence' if self.game.active else 'compagnon'), c, -22.0, 22.0)
                self.drive_deadline = now + 0.6

    def _start_cube_play(self, c, now, game=None, autonomous=False):
        """Start a game, or return its refusal reason for an explicit command."""
        from .cube_play import CubePlay, CubeSnapshot
        if not self.brain.enabled:
            return _('Wait for the companion to resume to play with a cube.')
        if self.lifecycle != 'awake':
            return _('Wake Cozmo to play with a cube.')
        if self.cube_play is not None:
            return _('A cube game is already running.')
        if self.cube_seen is None or now - self.cube_seen['at'] > 8:
            return _('Show Cozmo a cube first.')
        if not self.companion_wheels:
            return _("Allow companion mode's wheels to play with a cube.")
        flags = self._edge_flags(c)
        if flags & (0x8 | 0x20):
            return _('Put Cozmo down to play with a cube.')
        if flags & (0x1000 | 0x2000):
            return _('Take Cozmo off the charger to play with a cube.')
        if flags & 0x4000 or self.cliff_retreat is not None:
            return _('Move Cozmo away from the edge to play with a cube.')
        pose = self._navigation_pose()
        if pose is None:
            return _("Cozmo's position is unavailable to play with a cube.")
        if autonomous and self.stage_behavior is not None and game is None:
            unlocked = tuple(g for g in ('inspect', 'tap', 'pounce', 'push', 'carry', 'roll')
                             if g in self.stage_behavior.unlocked_games)
            candidates = [g for g in unlocked if g != self.cube_play_last_game] or list(unlocked)
            if not candidates:
                return _('No cube game available for now.')
            weights = {g: 1.0 for g in candidates}
            game = self.variant_chooser.choose('cube_game', weights, self.humeurs.values(), self.stage_behavior.stage)
        play = CubePlay(CubeSnapshot(now, pose.x_mm, pose.y_mm, pose.heading_rad),
                        self.cube_seen['xy'], last_game=self.cube_play_last_game, game=game)
        self._stop_search(_('Cube game'))
        self._stop_cube_search()
        self.cube_play = play
        self.cube_play_shared = bool(self._people_present(now) or self.faces and now - self.face_time < 2)
        self.cube_play_success = False
        self.cube_play_pickup_attempted = False
        self.cube_play_last_game = self.cube_play.game
        self.cube_play_nav = None
        self.cube_play_tap_seen = self.cube_signal_at
        self.cube_play_pickup_at = None
        self._event(_('Cube game: {game}', game={'pounce': _('lift swipe'), 'push': _('push'), 'tap': _('tap the cube'),
                                                 'inspect': _('inspection'), 'carry': _('carry'),
                                                 'roll': _('roll')}[self.cube_play.game]))

    def _stop_cube_play(self, reason):
        if self.cube_play is None:
            return
        self.cube_play = None
        self.cube_play_pickup_at = None
        self._stop_put_down()
        self._stop_fw_dock(_('game interrupted'))
        if self.cube_play_nav is not None and self.navigation.active and self.navigation.run_id == self.cube_play_nav:
            self._stop_navigation('requested_stop')
        self.cube_play_nav = None
        self.drive_deadline = 0
        if self.client:
            try:
                self.motion.wheels('compagnon', self.client, 0, 0)
                self._cube_play_light('off')
            except Exception:
                pass
        self._event(reason)

    CUBE_DOCK_MMPS = 30.0

    # Marker families I, J, K are cubes 1, 2, 3 (paperclip, lamp or heart, "ab" over "T").
    CUBE_FAMILY_TYPES = {'I': 'LIGHTCUBE1', 'J': 'LIGHTCUBE2', 'K': 'LIGHTCUBE3'}

    def _target_cube_id(self):
        """Match the visible marker family to a connected cube."""
        name = (self.cube_seen or {}).get('name', '')
        prefix = 'MARKER_LIGHTCUBE'
        family = name[len(prefix):len(prefix) + 1] if name.startswith(prefix) else None
        wanted = self.CUBE_FAMILY_TYPES.get(family)
        for object_id, cube in sorted(self.cube_connections.items()):
            if wanted and str(cube.get('type', '')).endswith(wanted):
                return object_id
        return None

    def _cube_play_light(self, color):
        """Light the cube being played with, only if it is connected by radio."""
        object_id = self._target_cube_id()
        if object_id is not None:
            self._cube_light(object_id, color)

    def _cube_play_tick(self, now):
        from .cube_play import CubeSnapshot
        play, c = self.cube_play, self.client
        if play is None:
            return
        if (c is None or self.phase != 'connected' or not self.brain.enabled or self.lifecycle != 'awake'
                or self.state_at is None or now - self.state_at > self.TELEMETRY_TIMEOUT):
            self._stop_cube_play(_('Cube game interrupted'))
            return
        self.cube_play_shared |= bool(self._people_present(now) or self.faces and now - self.face_time < 2)
        flags = self._edge_flags(c)
        if flags & (0x8 | 0x20 | 0x1000):
            self._stop_cube_play(_('Cube game interrupted: picked up'))
            return
        pose = self._navigation_pose()
        if pose is None:
            return
        nav = 'idle'
        if self.cube_play_nav is not None:
            if self.navigation.run_id == self.cube_play_nav:
                nav = 'active' if self.navigation.active else (
                    'completed' if self.navigation.state == 'completed' else 'failed')
            else:
                nav = 'failed'
        tapped = self.cube_signal_at > self.cube_play_tap_seen
        self.cube_play_tap_seen = max(self.cube_play_tap_seen, self.cube_signal_at)
        fresh = self.cube_seen and self.cube_seen['at'] >= self.cube_look_at - .01
        cube = self.cube_seen['xy'] if fresh else None
        normals = self.cube_seen.get('normals', ()) if fresh else ()
        pickup = None
        if self.cube_play_pickup_at is not None:
            result = self.fw_dock_result
            if self.fw_dock is not None:
                pickup = 'active'
            elif result is not None and result['at'] >= self.cube_play_pickup_at:
                pickup = self._pickup_verdict(result, now)
            elif now - self.cube_play_pickup_at > 2.0:
                pickup = 'failed'
        commands = play.step(CubeSnapshot(now, pose.x_mm, pose.y_mm, pose.heading_rad, nav=nav, cube=cube,
                                          looked_at=self.cube_look_at, tapped=tapped,
                                          busy=now < self.companion_busy_until, cliff=bool(flags & 0x4000),
                                          pickup=pickup, putting_down=self.put_down_run is not None,
                                          cube_normals=normals))
        for command in commands:
            kind = command[0]
            if kind == 'navigate':
                x, y, heading = command[1:]
                xs, ys = (pose.x_mm, x), (pose.y_mm, y)
                request = {'origin_id': pose.origin_id, 'session_reference': self.pose_reference,
                           'goal': {'x_mm': x, 'y_mm': y, 'heading_rad': angle(heading)},
                           'map': {'bounds_mm': [min(xs) - 150, min(ys) - 150, max(xs) + 150, max(ys) + 150],
                                   'obstacles_mm': [], 'clearance_mm': 40}}
                try:
                    self._start_navigation(request, keep_companion=True)
                    self.cube_play_nav = self.navigation.run_id
                except (ValueError, RobotError):
                    self.cube_play_nav = -1
            elif kind == 'look':
                self.cube_look_wanted = True
                self.cube_play_nav = None
            elif kind == 'wheels':
                self.cube_play_nav = None
                self.motion.wheels('compagnon', c, command[1], command[2])
                self.drive_deadline = now + 0.6
            elif kind == 'stop':
                self.motion.wheels('compagnon', c, 0, 0)
                self.drive_deadline = 0
            elif kind == 'lift':
                self.motion.lift('compagnon', c, command[1])
            elif kind == 'light':
                try:
                    self._cube_play_light(command[1])
                except Exception:
                    pass
            elif kind == 'react':
                if command[1] == 'cube_win':
                    self.cube_play_success = True
                    if self.cube_play_shared:
                        self._positive_social(now)
                self._companion_react(command[1], c, now)
            elif kind in ('pickup', 'roll'):
                self.cube_play_nav = None
                self.cube_play_pickup_at = now
                self.cube_play_dock_kind = kind
                try:
                    # Pickups use hybrid docking, rolls blind docking, as the app does. Slower than
                    # the robot's default so the marker stays trackable from one image to the next.
                    self._start_fw_dock(c, {'action': 'pickup_low' if kind == 'pickup' else 'roll_low',
                                            'method': 2 if kind == 'pickup' else 0,
                                            'speed': self.CUBE_DOCK_MMPS}, keep_companion=True)
                    self.cube_play_pickup_attempted = True
                except (ValueError, RobotError) as exc:
                    self._event(_('Cannot pick up the cube: {error}', error=str(exc)))
                    self._stop_cube_play(_('Cube game interrupted before the pickup'))
                    return
            elif kind == 'put_down':
                self._start_put_down(c, origin='compagnon')
            elif kind == 'note':
                self._event(command[1])
            elif kind == 'done':
                # A real attempt satisfies play even when the cube resists or pickup times out.
                # Only shared games count toward growth; aborted approaches and safety stops never count.
                # These compare the 'done' reasons cube_play.py emits: keep them in step with that module.
                completed = (command[1] in (_('Cube play finished'), _("The cube isn't moving"))
                             or command[1] == _('Cube pickup took too long') and self.cube_play_pickup_attempted)
                if completed:
                    self.besoins.apply('partie_jouee' if self.cube_play_success else 'jeu_perdu')
                    self.besoins.record_activity('play_cube', now=now)
                    self._remember('jeu_fini' if self.cube_play_shared else 'jeu_solo',
                                   data={'jeu': play.game, 'gagne': bool(self.cube_play_success)})
                if command[1] == _('Cube pickup took too long'):
                    self._stop_fw_dock(_('Cube pickup took too long'))
                self.cube_play_pickup_at = None
                self.cube_play = None
                self.cube_play_nav = None
                self.drive_deadline = 0
                self._event(command[1])

    # --- Experimental: docking with the robot's own controller -------------
    FW_DOCK_ACTIONS = {'pickup_low': 0, 'pickup_high': 1, 'place_low': 3, 'roll_low': 5, 'align': 10}
    FW_DOCK_TIMEOUT = 30.0

    def _marker_catalog_names(self):
        catalog = self._marker_catalog
        return {v['name'] for v in getattr(catalog, 'variants', {}).values()} if catalog is not None else set()

    def _fw_log(self, entry):
        self.fw_dock_log = (self.fw_dock_log + [dict(entry, at=round(time.monotonic(), 2))])[-60:]

    def _on_robot_state_packet(self, client, packet):
        # Robot clock (ms), to stamp what is sent about a camera image.
        self.robot_ts = int(getattr(packet, 'timestamp', 0) or 0)

    def _on_dock_event(self, client, packet):
        with self.lock:
            if not self._owns_packet_source(client):
                return
            fields = {}
            for slot in getattr(type(packet), '__slots__', ()):
                value = getattr(packet, slot.lstrip('_'), None)
                fields[slot.lstrip('_')] = value.name if hasattr(value, 'name') else value
            name = type(packet).__name__
            self._fw_log({'event': name, **fields})
            self._event(_('Robot docking: {event} {fields}', event=name, fields=fields))
            if name == 'LiftLoad':
                self.lift_load = {'at': time.monotonic(), 'has_load': bool(fields.get('has_load'))}
            if name == 'PickAndPlaceResult':
                self.fw_dock_result = {'at': time.monotonic(), 'success': bool(fields.get('did_succeed')),
                                       'result': fields.get('result')}
                if fields.get('did_succeed') and getattr(self, 'cube_play_dock_kind', 'pickup') != 'roll':
                    # The firmware also reports success with an empty lift (seen 2026-11-14): ask once
                    # the lift has finished rising (a moving lift could mislead the load reading).
                    self.lift_check_due = time.monotonic() + 0.8
                if self.fw_dock is not None:
                    self.fw_dock['done'] = _('Result received')

    def _start_fw_dock(self, c, data, keep_companion=False):
        from pycozmo import protocol_encoder as pe
        if not hasattr(pe, 'DockWithObject'):
            raise RobotError(_('PyCozmo without docking messages.'))
        if c.robot_status & (0x8 | 0x20 | 0x1000):
            raise RobotError(_('Put Cozmo down flat, off the charger.'))
        if self._marker_catalog_loaded() is None:
            raise RobotError(_('Marker catalog unavailable.'))
        action = data.get('action', 'pickup_low')
        if action not in self.FW_DOCK_ACTIONS:
            raise ValueError(_('Unknown docking action.'))
        method = data.get('method', 2)
        if type(method) is not int or not 0 <= method <= 3:
            raise ValueError(_('Invalid docking method.'))
        self._stop_search(_('Docking with the cube'))
        if not keep_companion:
            self._stop_companion(_('Docking with the cube'))
            self.autonomy = False
        origin = 'compagnon' if keep_companion else 'interface'
        self.motion.halt(c)
        self.motion.lift(origin, c, 32)
        self.motion.head(origin, c, math.radians(-15))
        self._set_camera(c, True)
        from .firmware_dock import DISTANCE_SCALE
        try:
            c.conn.send(pe.SetCarryState(state=pe.CarryState.CARRY_NONE))
        except AttributeError:
            pass
        run = {'client': c, 'motion_origin': origin, 'action': self.FW_DOCK_ACTIONS[action], 'method': method, 'sent': False,
               'started': time.monotonic(), 'done': None, 'frames': 0, 'signals': 0, 'tracked': 0, 'detected': 0,
               'speed': float(data.get('speed', 60.0)), 'scale': float(data.get('scale', DISTANCE_SCALE)),
               'x_offset': float(data.get('x_offset', 0.0)), 'load_check': bool(data.get('load_check', False)),
               # The marker's yaw from a single small marker is too noisy: the controller then swings
               # out to square up and loses the cube (hardware 2026-11-14). With 0 it drives straight
               # at the marker, correcting only sideways; the first real pickup came that way.
               'angle_sign': 1.0 if data.get('angle') == 'measured' else 0.0}
        self.fw_dock = run
        self.fw_dock_log = []
        self._event(_('Cube docking by the robot (trial)'))
        threading.Thread(target=self._fw_dock_worker, args=(run,), daemon=True).start()

    def _stop_fw_dock(self, reason, abort=True):
        run = self.fw_dock
        if run is None:
            return
        self.fw_dock = None
        if abort:
            try:
                from pycozmo import protocol_encoder as pe
                self.motion.send('compagnon', run['client'], pe.AbortDocking())
                self.motion.halt(run['client'])
            except Exception:
                pass
        lease = run.get('lease')
        if lease:
            self.motion.finish(lease, stop=abort)
        self._fw_log({'end': reason, 'frames': run['frames'], 'signals': run['signals'],
                      'tracked': run['tracked'], 'detected': run['detected']})
        self._event(_('Docking with the cube: {reason}', reason=reason))

    def _pickup_verdict(self, result, now):
        """'success' only when something confirms the cube is on the lift: the robot's lift-load
        answer, else the cube itself reporting motion during the pickup. None while waiting."""
        if not result['success']:
            return 'failed'
        if getattr(self, 'cube_play_dock_kind', 'pickup') == 'roll':
            return 'success'
        load = self.lift_load
        if load is not None and load['at'] >= result['at']:
            verdict = 'success' if load['has_load'] else 'failed'
        elif now - result['at'] < 4.0:
            return None
        else:
            target = self._target_cube_id()
            moved_at = self.cube_moved_at.get(target)
            verdict = 'success' if (target is not None and moved_at is not None
                                    and self.cube_play_pickup_at is not None
                                    and moved_at >= self.cube_play_pickup_at) else 'failed'
        if verdict == 'failed' and not getattr(self, '_empty_lift_noted', None) == result['at']:
            self._empty_lift_noted = result['at']
            self._event(_('Lift raised empty: pickup missed'))
        return verdict

    def _start_put_down(self, c, *, origin='interface'):
        """Lower the lift to the floor, tell the robot it no longer carries anything, back off."""
        from pycozmo import protocol_encoder as pe
        self.motion.lift(origin, c, 32)
        self.put_down_run = {'client': c, 'motion_origin': origin, 'phase': 'lowering', 'until': time.monotonic() + 1.2, 'from': None}
        self._event(_('I am putting the cube down'))

    def _lift_check_tick(self, now):
        due, c = self.lift_check_due, self.client
        if due is None or c is None or now < due:
            return
        flags = self._edge_flags(c)
        if flags & 0x100 or now > due + 2.0:        # lift in position (or give up waiting)
            self.lift_check_due = None
            try:
                from pycozmo import protocol_encoder as pe
                self.motion.send('compagnon', c, pe.CheckLiftLoad())
            except Exception:
                pass

    def _stop_put_down(self):
        run, self.put_down_run = self.put_down_run, None
        if run is not None and run['phase'] == 'backing' and run['client'] is self.client and self.client:
            self.motion.wheels('compagnon', self.client, 0, 0)
            self.drive_deadline = 0

    PUT_DOWN_BACKUP_MM = 50.0

    def _put_down_tick(self, now):
        from pycozmo import protocol_encoder as pe
        run = self.put_down_run
        if run is None:
            return
        c = run['client']
        if c is not self.client or self.phase != 'connected':
            self.put_down_run = None
            return
        flags = self._edge_flags(c)
        if flags & (0x8 | 0x20 | 0x1000 | 0x4000):
            self._stop_put_down()
            return
        pose = self._navigation_pose()
        if run['phase'] == 'lowering' and now >= run['until']:
            try:
                c.conn.send(pe.SetCarryState(state=pe.CarryState.CARRY_NONE))
            except AttributeError:
                pass
            # Backing up is blind: only over floor already stood on.
            run.update(phase='backing', until=now + 3.0, start=pose and (pose.x_mm, pose.y_mm),
                       goal=min(self.PUT_DOWN_BACKUP_MM, self._backup_room(self.PUT_DOWN_BACKUP_MM + 20) - 20))
        elif run['phase'] == 'backing':
            moved = (math.hypot(pose.x_mm - run['start'][0], pose.y_mm - run['start'][1])
                     if pose is not None and run['start'] else 0.0)
            if moved >= run['goal'] or now >= run['until'] or run['goal'] < 10:   # no room: put down in place
                self.motion.wheels(run.get('motion_origin', 'interface'), c, 0, 0)
                self.drive_deadline = 0
                self.put_down_run = None
                self._event(_('Cube put down'))
            else:
                self.motion.wheels(run.get('motion_origin', 'interface'), c, -30.0, -30.0)
                self.drive_deadline = now + 0.6

    def _fw_record(self, run, image, arrived, head, pose, nearest, signal):
        """With COZMO_SEARCH_DEBUG set, keep every docking image and what was made of it."""
        folder = os.environ.get('COZMO_SEARCH_DEBUG')
        if not folder:
            return
        try:
            import json
            name = f'dock-{run["started"]:.0f}-{run["frames"]:03d}.png'
            image.save(os.path.join(folder, name))
            with open(os.path.join(folder, f'dock-{run["started"]:.0f}.jsonl'), 'a') as out:
                out.write(json.dumps({'image': name, 'at': arrived, 'head': head,
                                      'pose': pose and [pose.x_mm, pose.y_mm, pose.heading_rad],
                                      'corners': nearest and nearest['corners_xy'],
                                      'how': run.get('how'), 'signal': signal and list(signal.__dict__.values())}) + '\n')
        except Exception:
            pass

    def _fw_dock_worker(self, run):
        from pycozmo import protocol_encoder as pe
        from .firmware_dock import error_signal, predict_corners
        last_ts = None
        while True:
            with self.lock:
                if self.fw_dock is not run:
                    return
                if run['done']:
                    self._stop_fw_dock(run['done'], abort=False)
                    return
                lease = run.get('lease')
                if lease is not None and not lease.active:
                    self._stop_fw_dock(lease.reason, abort=False)
                    return
                if time.monotonic() - run['started'] > self.FW_DOCK_TIMEOUT:
                    self._stop_fw_dock(_('timed out'))
                    return
                image, ts, arrived, c = self.raw_image, self.raw_image_ts, self.raw_image_at, run['client']
                image_pose, image_head, image_reference = self.raw_image_pose, self.raw_image_head, self.raw_image_reference
                head = c.head_angle.radians
                pose = self._navigation_pose()
            if image is None or ts is None or arrived == last_ts:
                time.sleep(.02)
                continue
            last_ts = arrived
            gray = image.convert('L')
            nearest = None
            track = run.get('track')
            if track is not None and arrived - track['at'] < 0.8 and pose is not None:
                # Follow the cube from the previous image (fast), like the app's tracker, starting
                # from where the robot's own motion says it should now be.
                dx, dy = pose.x_mm - track['pose'][0], pose.y_mm - track['pose'][1]
                travelled = dx * math.cos(track['pose'][2]) + dy * math.sin(track['pose'][2])
                turned = angle(pose.heading_rad - track['pose'][2])
                guess = predict_corners(track['corners'], track['distance'], travelled, turned,
                                        head - track['head'])
                try:
                    nearest = self._marker_catalog.track_quad(gray, guess, track['code'], shift_px=6, max_error=.24)
                except Exception:
                    nearest = None
                run['tracked'] += nearest is not None
                run['how'] = 'tracked' if nearest is not None else None
            if nearest is None:
                try:
                    names = {n for n in self._marker_catalog_names() if 'LIGHTCUBE' in n}
                    found = [o for o in self._marker_catalog.detect(gray, refine=True, refine_names=names,
                                                                    refine_limit=1)['observations']
                             if 'LIGHTCUBE' in o['match'].get('name', '')
                             and not o['match']['name'].endswith(('_TOP', '_BOTTOM'))]
                except Exception:
                    found = []
                if found:
                    nearest = max(found, key=lambda o: abs(o['corners_xy'][1][0] - o['corners_xy'][0][0]))
                    run['detected'] += 1
                    run['how'] = 'detected'
            signal = None
            if nearest is not None:
                signal = error_signal(nearest['corners_xy'], head, previous_angle=run.get('angle'),
                                      scale=run['scale'], x_offset_mm=run['x_offset'])
            if signal is not None and pose is not None:
                run['angle'] = signal.angle_rad
                run['track'] = {'corners': nearest['corners_xy'], 'code': nearest['match']['code'], 'at': arrived,
                                'pose': (pose.x_mm, pose.y_mm, pose.heading_rad), 'distance': signal.x_mm,
                                'head': head}
            self._fw_record(run, image, arrived, head, pose, nearest, signal)
            with self.lock:
                if self.fw_dock is not run:
                    return
                run['frames'] += 1
                if signal is None:
                    continue
                try:
                    if not run['sent']:
                        packet = pe.DockWithObject(speed_mmps=run['speed'], accel_mmps2=200.0, decel_mmps2=500.0,
                            action=run['action'], do_lift_load_check=run['load_check'], num_retries=0,
                            docking_method=run['method'], back_up_while_lifting_cube=False)
                        lease = self.motion.send(run.get('motion_origin', 'interface'), c, packet,
                            deadline=self.motion.clock() + max(0, self.FW_DOCK_TIMEOUT
                                - (time.monotonic() - run['started'])))
                        if not lease:
                            self._stop_fw_dock(lease.reason)
                            return
                        run['lease'] = lease
                        run['sent'] = True
                        self._fw_log({'sent': 'DockWithObject', 'action': run['action'], 'method': run['method']})
                    self.motion.send(run.get('motion_origin', 'interface'), c,
                        pe.DockingErrorSignal(timestamp=ts, x_dist_err_mm=signal.x_mm, y_hor_err_mm=signal.y_mm,
                            z_height_mm=signal.z_mm, angle_err_rad=run['angle_sign'] * signal.angle_rad,
                            is_approximate=False, did_tracking_succeed=True))
                except Exception as exc:
                    self._stop_fw_dock(_('Cannot send: {error}', error=(str(exc) or type(exc).__name__)[:160]))
                    return
                run['signals'] += 1
                if run['signals'] % 3 == 1:
                    self._fw_log({'signal': [round(signal.x_mm), round(signal.y_mm), round(math.degrees(signal.angle_rad), 1)],
                                  'ts': ts})

    def _hold_shake_face(self, client):
        """Hold the controller's last clip image when its short queue drains."""
        controller = getattr(client, 'anim_controller', None)
        if controller is not None and self._shake_face_hold is None:
            self._shake_face_hold = (controller, controller.image_displayed)
            # play_anim_ppclip does not set this flag, unlike display_image.
            # Clip frames still play; background and reactive eyes cannot replace them.
            controller.image_displayed = True
        if self.reactive_face is not None:
            self.reactive_face.clear()

    def _release_shake_face(self):
        if self._shake_face_hold is not None:
            controller, displayed = self._shake_face_hold
            self._shake_face_hold = None
            controller.image_displayed = displayed

    def _end_shake_reaction(self):
        """Release the bounded reaction before an explicit command takes over."""
        self._release_shake_face()
        if self.motion.origin == 'secousse':
            self.motion.finish(self.motion.active)
            self.brain_generation += 1
            self._shake_motion_until = -math.inf
            self.companion_busy_until = 0.0

    def _stop_companion(self, reason, keep_wanted=True, *, restore_hand_lift=True, now=None):
        self._end_shake_reaction()
        if self.self_righting.active or self.self_righting.phase == 'announcing':
            self.self_righting.interrupt()
            if self.self_right_lease:
                self.motion.finish(self.self_right_lease)
        self.companion_busy_until = 0.0
        self._companion_body_until = 0.0
        self._voice_pending = None
        self._stop_motor_sessions(reason, now)
        self._clear_gaze()
        self._clear_hand_activity(restore_lift=restore_hand_lift)
        self.name_called_at = None
        self.name_look_until = 0.0
        self.name_focus_until = 0.0
        self._restore_gift_lights()
        # Activities pause the companion; only the Stop latch requires a user resume.
        if not keep_wanted:
            self.companion_wanted = False
            self.rest_return_error = None
            self.camera_reward = None
        self.pending_home = None
        self.home_purpose = None
        self.intentions.clear()
        self._stop_explore(reason)
        self._stop_cube_play(reason)
        self._stop_cube_search()
        self._stop_put_down()
        self.cliff_retreat = None
        if self.brain.enabled:
            self.brain.stop(reason)
            self.brain_generation += 1
            self._event(reason)

    def _companion_control_preference(self, control, enabled):
        """Explicit off choices suspend automatic resume for this connection."""
        if enabled:
            self.companion_disabled_controls.discard(control)
        else:
            self.companion_disabled_controls.add(control)

    def _companion_pause_reason(self, now):
        labels = {'camera': _('camera off'), 'vision': _('detection off'),
                  'autonomy': _('following off'), 'search': _('search stopped')}
        if self.companion_disabled_controls:
            return ', '.join(labels[key] for key in labels if key in self.companion_disabled_controls)
        if self.companion_errors and now < self.companion_resume_after:
            return _('companion error; trying again in a few moments')
        return None

    def _enable_companion(self, c, resumed=False):
        if self.motion.stop_latched or self.companion_disabled_controls:
            return
        self._clear_gaze()
        self.companion_wanted = True
        if self.lifecycle == 'asleep' or (self.lifecycle == 'awake' and self.newborn and self.memoire.is_open):
            # Asleep: wake up. Never born in this memory: companion mode starts with the birth (the wake decides).
            self._start_lifecycle('wake', c)
        if not self.vision:
            try:
                from .vision import FaceVision
                self.vision = FaceVision(self._on_detection)
            except Exception:
                self._event(_('Face detection unavailable: reactions without the camera'))
        self._set_camera(c, True)
        self.camera_colour_failed = False
        self.camera_frames.clear()
        if self.hand_detector is not None and not self.hand_detector.available:
            self.hand_detector = None
        self._stop_search(_('Preparing companion mode'))
        self.motion.halt(c)
        self.drive_deadline = 0
        self.autonomy = True
        self.brain_generation += 1
        self.brain.start(time.monotonic())
        self._event(_('Companion resumed') if resumed else _('Companion ready'))

    # Asleep on the charger in companion mode: what wakes Cozmo up.
    COMPANION_WAKE_FULL_FOR = 30.0      # charging stopped this long: battery full
    COMPANION_MAX_SLEEP = 3600.0

    def _companion_sleep_tick(self, now):
        c = self.client
        if (not self.brain.enabled or self.lifecycle != 'asleep' or c is None or self.phase != 'connected'
                or self.enrolling or self.motion.stop_latched):
            return
        if self.state_at is None or now - self.state_at > self.TELEMETRY_TIMEOUT:
            return
        flags = self._edge_flags(c)
        if flags & 0x1000:
            self.companion_off_charger_since = None
        elif self.companion_off_charger_since is None:
            self.companion_off_charger_since = now
        if flags & 0x2000:
            self.companion_sleep_full_since = None
        elif self.companion_sleep_full_since is None:
            self.companion_sleep_full_since = now
        reason = None
        if flags & 0x8:
            reason = _('Woken: picked up')
        elif not flags & 0x1000 and self.companion_off_charger_since is not None \
                and now - self.companion_off_charger_since >= 1.5:
            # The charger contact flickers now and then: only a lasting absence counts.
            reason = _('Woken: no longer on the charger')
        elif self.poked_at and now - self.poked_at < 1.0:
            reason = _('Woken: touched')
            self.brain.called(now)
        elif self.cube_signal_at and now - self.cube_signal_at < 1.0:
            reason = _('Woken: cube handled')
            self.brain.called(now)
        elif (not self._rest_sleep_held() and self.companion_sleep_full_since is not None
              and now - self.companion_sleep_full_since >= self.COMPANION_WAKE_FULL_FOR):
            reason = _('Woken: charge complete')
        elif (not self._rest_sleep_held() and self.companion_slept_at is not None
              and now - self.companion_slept_at >= self.COMPANION_MAX_SLEEP):
            reason = _('Woken: long charge complete')
        if reason:
            self._event(reason)
            self.brain.woke(now)
            self._start_lifecycle('wake', c)

    def _rest_sleep_held(self):
        return bool(self.day_phase and self.day_phase.phase == 'nuit' or self.besoins.values()['repos'] < .3)

    def _night_id(self):
        if not self.day_phase or self.day_phase.phase != 'nuit':
            return None
        local = datetime.datetime.fromtimestamp(self.memoire.clock()).astimezone()
        if local.hour < vie.MORNING_WAKE_HOUR:
            local -= datetime.timedelta(days=1)
        return local.date().isoformat()

    def _companion_resume_blockers(self, now, *, include_running=False):
        """Use the same conditions for automatic resume and its status diagnostic."""
        if self.brain.enabled and not include_running:
            return []
        c = self.client
        conditions = [
            ('not_requested', not self.companion_wanted, N_('Companion is not requested.')),
            ('stop', self.motion.stop_latched, N_('Stop is active. Touch Resume to continue.')),
            ('controls_off', bool(self.companion_disabled_controls), N_('A companion control was explicitly turned off.')),
            ('connection', c is None or self.phase != 'connected' or c.conn.state != c.conn.CONNECTED,
             N_('The robot is not connected.')),
            ('lifecycle', self.lifecycle != 'awake', N_('Cozmo is not awake.')),
            ('telemetry', self.state_at is None or now - self.state_at > 1.0,
             N_('Waiting for fresh robot telemetry.')),
            ('protection', self.cliff_guard_requested_at is not None and not self._cliff_protection_ready(),
             N_('Waiting for edge protection confirmation.')),
            ('sequence', self.program.active, N_('A sequence is running.')),
            ('game', self.game.active or self._preparing_game(), N_('A game is running or being prepared.')),
            ('navigation', self.navigation.active, N_('Navigation is running.')),
            ('learning', self.learning_mode is not None, N_('Motor discovery is running.')),
            ('enrollment', bool(self.enrolling or self.hand_enrollment or self.colour_pending),
             N_('Learning a face, gesture or colour.')),
            ('cubes', bool(self.cubes_multi_diagnostic), N_('The cube check is running.')),
            ('handling', self.fw_dock is not None or self.put_down_run is not None,
             N_('A cube pickup or put-down is running.')),
            ('search', self.searching or self.charger_search is not None, N_('A search is running.')),
            ('delay', now < self.companion_resume_after or now < self.companion_busy_until,
             N_('Waiting for the current reaction or recovery delay.')),
            ('manual_control', bool(self.drive_deadline) or self.motion.origin == 'interface',
             N_('Manual controls still own the movement.')),
            ('media', any(bool(getattr(getattr(c, 'anim_controller', None), key, False))
                          for key in ('playing_animation', 'streaming_animation', 'playing_audio')),
             N_('Animation or audio playback is still active.')),
            ('charger', self.docking is not None or self.charger_exit is not None,
             N_('A charger manoeuvre is running.')),
        ]
        return [{'code': code, 'reason': i18n._(message)} for code, blocked, message in conditions if blocked]

    def _companion_resume_tick(self, now):
        """Resume after an activity, quiet manual controls or a recovered link."""
        blockers = self._companion_resume_blockers(now, include_running=True)
        if self._recover_program_media(now, blockers):
            blockers = self._companion_resume_blockers(now, include_running=True)
        if self.brain.enabled:
            return
        if blockers:
            return
        c = self.client
        self._enable_companion(c, resumed=True)

    def _recover_program_media(self, now, blockers):
        """A late AnimationStarted must not undo a successful sequence cleanup.

        Only retry when media is the sole blocker, the current program is terminal,
        and fresh robot telemetry and empty queues confirm sustained inactivity.
        Stop, explicit off controls and every other activity remain authoritative.
        """
        c = self.client
        controller = getattr(c, 'anim_controller', None)
        queue = getattr(controller, 'queue', None)
        eligible = ({item['code'] for item in blockers} == {'media'}
                    and self.program.plan is not None
                    and self.program.state in ('finished', 'cancelled', 'failed')
                    and not self.program.cleanup_errors
                    and not getattr(controller, 'image_displayed', False)
                    and c is not None and not c.robot_status & 0x40 and queue is not None)
        if eligible:
            with queue.lock:
                eligible = not (queue.audio_queue or queue.image_queue or queue.pkt_queue)
        if not eligible:
            self.program_media_quiet_since = None
            return False
        if self.program_media_quiet_since is None:
            self.program_media_quiet_since = now
        if now - self.program_media_quiet_since < self.PROGRAM_MEDIA_QUIET_S:
            return False
        self.program_media_quiet_since = None
        try:
            self._cancel_program_animation(c)
            self._restore_program_eyes(c)
        except Exception as exc:
            reason = _('Animation recovery failed: {error}', error=str(exc)[:160])
            self.program.cleanup_errors.append(reason)
            self._event(reason, level=Level.WARN)
            return False
        self._event(_('Sequence media released after robot idle confirmation'))
        return True

    def _detect_robot_shake(self, client, now):
        own_motion = (self.motion.own_body_motion(client, now)
                      or now < self._companion_body_until)
        onset = self.shake_detector.update(now, self._accel(client), self._gyro(client),
                                           own_motion=own_motion,
                                           falling=bool(client.robot_status & 0x20),
                                           reaction_motion=(now < self._shake_motion_until
                                                            or now < self._companion_body_until))
        if not onset:
            if (self.brain.enabled and not self.game.active and not self.motion.stop_latched
                    and (self.shake_detector.ended or self.shake_detector.still_shaking
                         and now >= self.brain.memory.shake_next)):
                self._brain_tick(now)
            return
        self.poked_at = 0.0
        self.tap_detector.reset()
        self.robot_shake_times.append(now)
        data = {'rms_mmps2': round(self.shake_detector.rms),
                'gyro_radps': round(self.shake_detector.gyro_peak, 3)}
        self._mood_event('secoue', data=data)
        self._remember('humeur', data={'evenement': 'secousse_robot', **data})
        self._event(_('Cozmo shake detected'), category='robot.secousse')
        if self.motion.stop_latched or self.phase != 'connected' or self.lifecycle != 'awake':
            return
        if isinstance(self.game, ReveilleMoiGame) and self.game.active:
            if self._game_problem(now):
                self._stop_game(self._game_problem(now))
                return
            before = self.game.state
            self.game.robot_shaken(now)
            if self.game.state != before:
                self.game_had_input = True
                self.game_shared |= bool(self._people_present(now) or self._face_in_view(now))
            self._dispatch_game_actions(now, body_shake=True)
        elif self.brain.enabled and not self.game.active:
            self.robot_shaken_at = now
            self._brain_tick(now)

    def _detect_tap(self, client, now):
        if self._shake_priority(now):
            self.caress_praise.step(now, blocked=True)
            self.tap_detector.reset()
            return
        flags = client.robot_status if type(client.robot_status) is int else 0
        accel, gyro = self._accel(client), self._gyro(client)
        if flags & 0x8 and accel and gyro and (
                max(abs(v) for v in gyro) > PROVISIONAL_HAND_SHAKE_GYRO
                or abs(math.sqrt(sum(v * v for v in accel)) - 9810.) > PROVISIONAL_HAND_SHAKE_ACCEL):
            self.hand_shaken_until = now + PROVISIONAL_HAND_SHAKEN_S
        try:
            wheels = abs(client.left_wheel_speed.mmps) + abs(client.right_wheel_speed.mmps)
        except (AttributeError, TypeError):
            wheels = 0.0
        # Still: head and lift in position, no animation, no wheel motion, not held or falling.
        still = (flags & 0x300 == 0x300 and not flags & (0x8 | 0x20 | 0x40) and wheels < 1.0
                 and now >= self.companion_busy_until and not self.searching and not self.drive_deadline)
        if self._high_five_contact(client, now, flags, wheels):
            return
        if self.tap_detector.update(now, accel, gyro, still):
            self._note_touch(now, gentle=gentle_touch(accel, gyro))
        blocked = (bool(flags & (0x8 | 0x20 | 0x40)) or wheels >= 1.0
                   or bool(self.drive_deadline) or self.game.active or self.program.active
                   or self.motion.stop_latched or self.lifecycle != 'awake'
                   or not self.memoire.is_open or self.memory_opening)
        last_caress = self.caress_praise.last_caress
        praise = self.caress_praise.step(now, blocked=blocked)
        if self.caress_praise.last_caress != last_caress:
            self._camera_reward('hearts', now)
        if praise:
            self.praise()

    def _trigger_lib(self):
        catalog = self.media.originals()
        if catalog is None:
            return None
        if self._trigger_library is None:
            from .reactions import TriggerLibrary
            self._trigger_library = TriggerLibrary(catalog.root, self.media.animation_names())
        return self._trigger_library

    def _brain_observation(self, c, now):
        from .reactions import orientation
        self._cube_gesture_stream_tick()
        for ident, deadline in list(self.cube_pending_moves.items()):
            if now >= deadline:
                self.cube_pending_moves.pop(ident, None)
                if self.cube_shaken_at is None or now - self.cube_shaken_at >= self.CUBE_SHAKE_GRACE_S:
                    self.cube_signal_at = now
        link_ok = (self.phase == 'connected' and c.conn.state == c.conn.CONNECTED
                   and self.state_at is not None and now - self.state_at < self.TELEMETRY_TIMEOUT)
        flags = self._edge_flags(c)
        head = getattr(getattr(c, 'head_angle', None), 'radians', 0.0)
        body_accel = self._accel(c)
        # Dynamic acceleration during a shake is not a reliable gravity direction.
        if not self.shake_detector.latched:
            self.companion_orientation = orientation(body_accel, math.degrees(head),
                                                     getattr(getattr(c, 'pose_pitch', None), 'radians', None),
                                                     self.companion_orientation)
        on_charger = bool(flags & (0x1000 | 0x2000))
        home = self._valid_home()
        charger_known = False
        if home is not None and not on_charger:
            pose = self._navigation_pose()
            charger_known = pose is not None and charger_frame((pose.x_mm, pose.y_mm), home)[0] >= 40
        voltage = getattr(c, 'battery_voltage', 0.0)
        face = self._face_in_view(now)
        behavior, phase = self.stage_behavior, self.day_phase
        night_id = self._night_id()
        moods = self.humeurs.values()
        moods['confiance'] = min(1.0, moods['confiance'] + self.besoins.confidence())
        # Candidates do not spend a budget: only a consume_whim action commits one.
        whim_available = self.besoins.whim_available(now)
        whims = {}
        for cube in self.cube_connections.values():
            if name := self._cube_name(cube['type']):
                self._discover_cube(name)
        self._world_changes_tick()
        games = behavior.unlocked_games if behavior else None
        if behavior:
            games = tuple(dict.fromkeys(g for g in games + self.SOCIAL_GAMES_BY_STAGE[behavior.stage]
                                        if g not in ('cache_cache', 'suite_couleurs', 'reveille_moi')))
        if whim_available:
            for activity in ('play_cube', 'look_for_cube', 'explore', 'search'):
                whim = self.besoins.whim(activity, moods, now=now, person_present=face, commit=False, maintenance_advisory=True)
                if whim:
                    whims[activity] = whim.to_dict()
        if self.name_called_at is not None and now - self.name_called_at >= self.NAME_VALID_S:
            self.name_called_at = None
        return Observation(
            now=now, link_ok=link_ok,
            body_discovery_ready=(self.learning_mode is None and not self.motion.stop_latched
                                  and now >= self.learning_next_at
                                  and (self.learning_budget is None or self.learning_budget.reason(now, duration_s=1.5) is None)
                                  and any(self.learning.body.model(a)['essais'] < 4 for a in ('head', 'lift'))),
            **self._hand_brain_inputs(now),
            camera_ok=bool(self.vision and self.camera_enabled and self.face_time and now - self.face_time < 2),
            robot_shaken=self.robot_shaken_at is not None,
            robot_still_shaking=self.shake_detector.still_shaking,
            robot_shaking_now=self.shake_detector.shaking_now,
            robot_shake_ended=self.shake_detector.ended,
            robot_shake_strength=self.shake_detector.rms / 5000.0,
            free_fall=(body_accel is not None and sum(a * a for a in body_accel) < 4000.0 ** 2),
            shake_count=sum(now - at <= 20 for at in self.robot_shake_times),
            picked_up=bool(flags & 0x8), falling=bool(flags & 0x20), cliff=bool(flags & 0x4000),
            orientation=self.companion_orientation, on_charger=on_charger,
            battery_voltage=voltage if type(voltage) in (int, float) else 0.0,
            poked=bool(self.poked_at and now - self.poked_at < 1.0),
            touch_count=sum(now - at <= self.brain.TOUCH_WINDOW_S for at in self.touch_times),
            called_by_name=self.name_called_at is not None and now - self.name_called_at < self.NAME_VALID_S,
            positive_social_at=max((self.positive_social[label] for label in self._labels_in_view(now)
                                    if label in self.positive_social), default=None) if face else None,
            cube_tapped=bool(self.cube_signal_at and now - self.cube_signal_at < 1.0),
            cube_shaken=self.cube_shaken_at is not None and now - self.cube_shaken_at < 8,
            cube_discovered=bool(self.cube_discoveries),
            world_change=self.world_changes[0] if self.world_changes else '',
            frame_lost=self.world.relocalisation(now)['etat'] == 'perdu',
            frame_loss_id=self.world.frame_loss_id,
            connected_cube=bool(self.cube_connections),
            face=face,
            face_close=bool(self.face_close_at and now - self.face_close_at < 1.0),
            # Kept 8 s: a reaction playing when the cube shows up must not make it forgotten.
            cube_seen=bool(self.cube_seen and now - self.cube_seen['at'] < 8 and self.cube_seen['distance'] < 600),
            cube_playing=self.game.active or self.cube_play is not None or self.cube_search is not None,
            cube_taken=(self.world_taken['count']
                        if self.world_taken and now - self.world_taken['at'] < self.CUBE_TAKEN_FOR else 0),
            cube_recently_seen=bool(self.cube_seen and now - self.cube_seen['at'] < 10),
            motion=bool(self.motion_at and now - self.motion_at < 1.0),
            searching=self.searching, search_reason=self.search_reason, exploring=self.explore is not None,
            busy=(self.learning_trial is not None or now < self.companion_busy_until
                  or now < self.object_follow_until), charger_known=charger_known,
            relocalising=bool(self.charger_search and self.charger_search.get('relocalise')),
            docking=self.docking is not None or self.charger_search is not None or self.pending_home is not None,
            charging=bool(flags & 0x2000), wheels_allowed=self.companion_wheels,
            rest_requested=now < self.rest_requested_until and self.besoins.values()['repos'] < self.REST_RECOVERED,
            charger_for=now - self.charger_since if self.charger_since is not None else None,
            charge_seen=self.charge_seen and self.charger_since is not None,
            charge_ended_for=(now - self.charge_ended_at if self.charge_ended_at is not None
                              and self.charger_since is not None else None),
            weak_stay=self.weak_stay,
            battery_filtered=None if on_charger else self._filtered_battery(),
            off_charger_for=None if on_charger else self._off_charger_for(now),
            can_explore=self.companion_explore and self.companion_wheels,
            can_find_charger=self.media.originals() is not None,
            mood=moods, mood_cause={name: self.humeurs.cause(name) for name in MOODS},
            activity_level=behavior.activity_level if behavior else 1.0,
            stage=behavior.stage if behavior else 'adulte',
            unlocked_games=games,
            day_energy=phase.energy_factor if phase else 1.0, day_phase=phase.phase if phase else 'journee',
            sleepy=phase.sleepy if phase else False, quiet=phase.quiet_reactions if phase else False,
            night_id=night_id, night_returned=bool(night_id and self.night_rest_return == night_id),
            needs=self.besoins.values(), availability=self.besoins.availability(), traits=self.besoins.trait_weights(),
            whims=whims, whim_available=whim_available, whim_propensity=self.besoins.whim_tendency,
            preferences={activity: self.besoins.activity_preference(activity)
                                      for activity in ('play_cube', 'look_for_cube', 'explore', 'search')},
            first_face=self.first_face_pending,
            faces=self.face_count if face else 0, known_people=self._known_people(),
            people=self._people_in_view(now, face),
            recall={label: self._familiar(label).get('recall', {}) for label in self._labels_in_view(now)} if face else {},
            reunion_days=self.reunion['days'] if self.reunion else 0.0,
            reunion_known=bool(self.reunion and self.face_name and now - self.face_time < 2
                               and self._person(self.face_name) in self.reunion['people']))

    def _face_in_view(self, now):
        return bool(self.last_face_seen_at and now - self.last_face_seen_at < 1.2)

    def _brain_tick(self, now):
        c = self.client
        if not self.brain.enabled or c is None or self.lifecycle != 'awake':
            self._world_changes_tick()
            return
        from .self_righting import on_back
        recovering = (self.self_right_back or self.self_righting.active
                      or on_back(self._accel(c), getattr(getattr(c, 'pose_pitch', None), 'radians', None)))
        # The visit first: the people met are then known to the brain with their past visits.
        self._memory_presence(self._face_in_view(now), now)
        observation = self._brain_observation(c, now)
        self._mood_presence(observation.face, now)
        if ((self.enrolling or self.hand_enrollment or self.colour_pending) and observation.link_ok and observation.orientation == 'upright'
                and not observation.picked_up and not observation.falling and not observation.robot_shaken):
            return          # learning a face: no idle reaction, game or move; physical events still count
        if (self._hand_lease_active() and observation.link_ok and not observation.robot_shaken and not observation.picked_up
                and not observation.falling and observation.orientation == 'upright'):
            self.hand_events.clear()
            return
        if (self.sign_pause_until and not observation.robot_shaken and observation.link_ok and observation.orientation == 'upright'
                and not observation.picked_up and not observation.falling
                and not observation.signing_noticed and not observation.sign
                and observation.gesture != 'stop'):
            self.hand_events.clear()
            return
        actions = self.brain.step(observation)
        if recovering and self.self_righting.phase == 'help' and self.brain.enabled:
            self.brain.reason = _('Turn me over please!')
        if not self._shake_priority(now) or ('react', 'falling') in actions or not self.brain.enabled:
            self._release_shake_face()
        self.robot_shaken_at = None
        # Every input is single-use, even if the brain refuses a disallowed move.
        self.hand_events.clear()
        if self.brain.enabled and observation.link_ok and observation.orientation == 'upright' \
                and not observation.picked_up:
            self._connect_available_cube(c, now)
        if self.brain.state != self.last_brain_state:
            self.last_brain_state = self.brain.state
            self._event(self.brain.reason)
        for action in actions:
            kind = action[0]
            # Keep perception and brain memory running, but leave the recovery
            # controller's stillness window and lease free of ordinary motion.
            if recovering and kind not in ('react', 'halt', 'hand_stop', 'consume_whim'):
                continue
            if (now < self.object_follow_until and kind not in self.OBJECT_FOLLOW_ACTIONS
                    and not (kind == 'react' and (action[1] in self.URGENT_REACTIONS
                                                  or action[1] in ('battery_low', 'battery_critical')))):
                continue
            if kind == 'discover_body':
                self._start_body_trial(now)
            elif kind == 'hand_stop':
                self.command('stop', {})
                return
            elif kind == 'hand_move':
                self._hand_move(c, now, action[1])
            elif kind == 'hand_offer':
                self._hand_offer(c, now, action[1])
            elif kind == 'high_five':
                self._start_high_five(c, now)
            elif kind == 'sign_attention':
                self._sign_attention(c, now)
            elif kind == 'sign_pause':
                self._sign_pause(c, now)
            elif kind == 'sign_action':
                self._sign_action(c, now, action[1])
            elif kind == 'consume_whim':
                self.besoins.whim(action[1], observation.mood, now=now, person_present=observation.face, maintenance_advisory=True)
            elif kind == 'halt':
                self.brain_generation += 1
                self.autonomy = False
                self._stop_search(self.brain.reason)
                self.motion.halt(c)
            elif kind == 'stop_search':
                self._stop_search(self.brain.reason)
            elif kind == 'search':
                try:
                    self.command('search', {'enabled': True}, _user=False)
                except (ValueError, RobotError):
                    self._event(_('Search not possible for now'))
            elif kind == 'look_for_cube':
                self._start_cube_search(c, now)
            elif kind == 'play_cube':
                self._start_cube_play(c, now, autonomous=True)
            elif kind == 'invite_game':
                self._companion_react('game_invite', c, now, {'jeu': self.GAME_LABELS[action[1]]})
                self.game_invitation = (action[1], now + self.GAME_INVITATION_TAP_S)
                self._event(_('Invitation: {game}', game=i18n._(self.GAME_NAMES[action[1]])))
            elif kind == 'stop_relocalise':
                self._finish_charger_search('stopped', _('I am staying with you; I will find my bearings later'))
            elif kind == 'relocalise':
                try:
                    self._start_charger_search(c, now, keep_companion=True)
                    self.charger_search['relocalise'] = True
                    self.world.start_relocalisation()
                except (ValueError, RobotError) as exc:
                    self._event(_('I cannot find my bearings yet: {error}', error=str(exc)))
            elif kind == 'back_away':
                self._back_away(c, now)
            elif kind == 'turn_to_face':
                self.face_follow_until = now + 3.0
            elif kind == 'answer_name':
                if self._answer_name(c, now):
                    self.name_called_at = None
            elif kind == 'gift_show':
                self._gift_show(c, now, action[1])
            elif kind == 'track_face':
                self.face_follow_until = now + float(action[1])
            elif kind == 'explore':
                try:
                    self._start_explore(c, now)
                    self.besoins.apply('exploration')
                    self.besoins.record_activity('explore')
                except (ValueError, RobotError) as exc:
                    self._event(str(exc))
            elif kind == 'find_charger':
                self._low_battery_return(now)
                try:
                    self._go_home(c, now, keep_companion=True)
                except (ValueError, RobotError) as exc:
                    self._event(_('Cannot look for the charger: {error}', error=str(exc)))
            elif kind == 'rest_on_charger':
                self.night_rest_return = observation.night_id or self.night_rest_return
                try:
                    self.rest_requested_until = now + self.REST_REQUEST_MAX_S
                    self._go_home(c, now, keep_companion=True, purpose='rest')
                    self._event(self.brain.reason)
                except (ValueError, RobotError) as exc:
                    self._event(_('Cannot go back to rest: {error}', error=str(exc)))
            elif kind == 'sleep':
                self._mood_event('repos')
                self._stop_search(_('Cozmo is falling asleep on his charger'))
                self.companion_sleep_full_since = None
                self.companion_slept_at = now
                self._start_lifecycle('sleep', c)
                return
            elif kind == 'leave_charger':
                try:
                    self._start_charger_exit(c, now, origin='compagnon')
                except (ValueError, RobotError) as exc:
                    self._event(_('Cannot leave the charger: {error}', error=str(exc)))
            elif kind == 'recharge':
                self._low_battery_return(now)
                try:
                    self._go_home(c, now, keep_companion=True)
                    self._event(_('Low battery: returning to the charger'))
                except (ValueError, RobotError) as exc:
                    self._event(_('Cannot return to the charger: {error}', error=str(exc)))
            elif kind == 'react':
                self._companion_react(action[1], c, now, *action[2:])
                if action[1] == 'cube_discovery' and self.cube_discoveries:
                    name = self.cube_discoveries.popleft()
                    if (self.companion_wheels and self.cube_seen and self._turn_safe(now)
                            and self._marker_cube(self.cube_seen['name']) == name):
                        self._start_cube_play(c, now, game='inspect')
                elif action[1] == 'cube_startle':
                    self.cube_shaken_at = None
                elif action[1] == 'notice' and self.world_changes:
                    self.world_changes.popleft()

    # Physical situations interrupt a reaction in progress; others wait for it.
    URGENT_REACTIONS = frozenset({'robot_shaken', 'robot_dizzy', 'robot_annoyed', 'falling', 'picked_up', 'upside_down', 'on_back', 'on_face', 'on_left', 'on_right'})

    def _announce_intention(self, intention, client, now, phrase=None):
        """An eyes-only anticipation; wheel controllers keep their own safety checks."""
        if self._shake_priority(now):
            return
        self.intentions.add(intention)
        anticipation = expression.get_anticipation(intention)
        if self.brain.enabled and hasattr(client, 'play_anim_ppclip'):
            from pycozmo.anim import PreprocessedClip
            from pycozmo.image_encoder import ImageEncoder
            from pycozmo.protocol_encoder import DisplayImage
            from .sequences import procedural_image
            frames = {}
            for at, shape in expression.transition_face({}, anticipation.face, duration_ms=anticipation.duration_ms):
                frames[round(at / 33) * 33] = [DisplayImage(image=bytes(ImageEncoder(procedural_image(**shape)).encode()))]
            client.enable_animations(True)
            self.motion.play_clip('compagnon', client, PreprocessedClip(frames))
        self._event(_('Intention: {what}', what=phrase or anticipation.phrase or intention))

    def _intention_tick(self, now):
        pending = self.pending_home
        if pending is None:
            return
        client, due, visual, generation = pending
        if (client is not self.client or self.phase != 'connected' or generation != self.brain_generation
                or not self.brain.enabled or not self.companion_wheels or self.lifecycle != 'awake'
                or client.conn.state != client.conn.CONNECTED or self.state_at is None
                or now - self.state_at > self.MOTION_TELEMETRY_MAX_AGE
                or self.motion.stop_latched
                or client.robot_status & (0x8 | 0x20 | 0x1000 | 0x2000 | 0x4000)):
            self.pending_home = None
            self.intentions.discard('aller_chargeur')
            if self.home_purpose == 'rest' and not self.motion.stop_latched:
                self._set_rest_return_error(_('Return interrupted: put him down flat and check the link.'), now)
            self.home_purpose = None
            return
        if now < due:
            return
        self.pending_home = None
        try:
            self._begin_home(client, now, keep_companion=True, visual=visual)
        except (ValueError, RobotError) as exc:
            if self.home_purpose == 'rest':
                self._set_rest_return_error(str(exc), now)
                self.home_purpose = None
            self._event(str(exc))
            self._finish_intention('aller_chargeur', 'stopped', client)

    def _finish_intention(self, intention, state, client):
        if intention not in self.intentions:
            return
        self.intentions.discard(intention)
        if state not in ('completed', 'failed'):
            if intention == 'aller_chargeur':
                self.home_purpose = None
            return
        outcome = expression.get_outcome(intention, state == 'completed')
        already_reacted = state == 'completed' and (
            intention == 'aller_chargeur' and self.brain.memory.on_charger is True
            or intention == 'chercher_cube' and self.cube_search is not None
            and self.brain.memory.last.get('cube_seen', float('-inf')) >= self.cube_search['started'])
        self._mood_event(outcome.mood_event,
                         data=self._return_data(time.monotonic()) if intention == 'aller_chargeur' and state == 'completed' else None)
        if state == 'completed':
            if intention == 'aller_chargeur':
                self.brain.memory.on_charger = True
            elif intention == 'chercher_cube':
                self.brain.memory.last['cube_seen'] = time.monotonic()
        if intention == 'aller_chargeur':
            self.home_purpose = None
        if not already_reacted and self.brain.enabled and self.client is client and self.phase == 'connected':
            self._companion_react(outcome.reaction, client, time.monotonic())

    def _build_expression_clip(self, name, still=False):
        """Modulate only our procedural scripts, preserving catalog timing and physical controllers."""
        if not name.startswith('rea:') or name in ('rea:bonjour', 'rea:curieux'):
            clip = self.media.build_animation(name, motion=False, still=still)
            if self.day_phase and self.day_phase.quiet_reactions:
                from pycozmo.anim import PreprocessedClip
                from pycozmo.protocol_encoder import OutputAudio
                return PreprocessedClip({at: [p for p in packets if not isinstance(p, OutputAudio)]
                                         for at, packets in clip.keyframes.items()})
            return clip
        from pycozmo.anim import PreprocessedClip
        from pycozmo.image_encoder import ImageEncoder
        from pycozmo.protocol_encoder import AnimBackpackLights, AnimHead, AnimLift, DisplayImage
        from .original_media import FRAME_MS, add_audio, on_grid
        from .sequences import EXPRESSIVE, procedural_image, packets_from
        with self.lock:
            stage = (self.life or {}).get('stade') or 'adulte'
            moods = self.humeurs.values()
            quiet = bool(self.day_phase and self.day_phase.quiet_reactions)
            if self.day_phase and self.day_phase.sleepy:
                moods['envie_de_jouer'] = min(moods['envie_de_jouer'], -.5)
            parameters = expression.modulate_parameters(moods, stage, self.variant_chooser.rng)
        if name in EXPRESSIVE:
            faces, head, lift, sounds, lights = EXPRESSIVE[name]()
        else:
            return self.media.build_animation(name, motion=False, still=still)
        speed, amplitude = parameters['speed_factor'], parameters['amplitude_factor']
        pause = parameters['pause_ms']
        frames = {}
        def at_ms(at):
            return round(pause + at / speed)
        previous, previous_at = {}, 0
        for at, shape in faces:
            # Spark coordinates are discrete decorations; interpolate numeric face controls only.
            simple = {key: value for key, value in shape.items() if isinstance(value, (int, float, dict))}
            simple['height'] = max(.1, simple.get('height', 1.0) + parameters['eye_scale_offset'])
            simple['lid'] = max(0.0, min(1.0, simple.get('lid', 0.0) - parameters['eye_openness_offset']))
            span = min(150, max(0, at_ms(at) - previous_at))
            for offset, face in expression.transition_face(previous, simple, duration_ms=span):
                when = max(previous_at, at_ms(at) - span) + offset
                frames[when] = [DisplayImage(image=bytes(ImageEncoder(procedural_image(**face)).encode()))]
            frames[at_ms(at)] = [DisplayImage(image=bytes(ImageEncoder(procedural_image(**dict(shape, **simple))).encode()))]
            previous, previous_at = simple, at_ms(at)
        if not still:
            for at, duration, degrees in head:
                frames.setdefault(at_ms(at), []).append(AnimHead(duration_ms=round(duration / speed),
                    angle_deg=max(-25, min(44, degrees * amplitude))))
            for at, duration, mm in lift:
                frames.setdefault(at_ms(at), []).append(AnimLift(duration_ms=round(duration / speed),
                    height_mm=max(32, min(48, 32 + (mm - 32) * amplitude))))
        for at, level in lights:
            frames.setdefault(at_ms(at), []).append(AnimBackpackLights(colors=(level,) * 5))
        grid = on_grid(frames)
        # Preserve scripted contours and silent fallbacks; night reactions have no audio.
        pitch = 2 ** (parameters['pitch_offset'] / 12)
        if sounds and not quiet:
            for at, samples in sounds:
                shifted = [samples[min(len(samples) - 1, int(i * pitch))]
                           for i in range(int(len(samples) / pitch))]
                add_audio(grid, at_ms(at), packets_from(shifted))
        clip = PreprocessedClip(grid)
        # Authored face accents exclude the interpolated transition frames.
        clip.voice_accents_ms = tuple(round(at_ms(at) / FRAME_MS) * FRAME_MS
                                      for index, (at, shape) in enumerate(faces)
                                      if index and shape != faces[index - 1][1])
        return clip

    def _robot_greeting_busy(self, now):
        """Called under the session lock, including after clip preparation."""
        return (any(run is not None for run in
                    (self.charger_exit, self.docking, self.charger_search, self.pending_home,
                     self.fw_dock, self.cube_play, self.cube_search, self.put_down_run,
                     self.learning_trial, self.learning_mode, self.explore, self.cliff_retreat))
                or bool(self.drive_deadline or self.enrolling or self.searching or self.motion.active)
                or self.program.active or self.game.active or self.navigation.active
                or now < self.companion_busy_until)

    SHAKE_REACTIONS = frozenset({'robot_shaken', 'robot_dizzy', 'robot_annoyed', 'robot_recovery',
                                  'robot_stunned', 'robot_groggy', 'robot_groggy_strong'})
    FAST_REACTIONS = {'robot_shaken': 'startle', 'robot_dizzy': 'dizzy',
                      'robot_annoyed': 'annoyed', 'robot_recovery': 'recovery',
                      'robot_stunned': 'stunned', 'robot_groggy': 'groggy', 'robot_groggy_strong': 'groggy_strong', 'cube_startle': 'startle',
                      'startle': 'startle', 'game_wake': 'startle', 'game_body_wake': 'startle'}

    def _warm_fast_reactions(self, client, generation):
        """Start one cancellable worker; synthesis waits for the wake to finish."""
        with self.lock:
            if (self.client is not client or self.connection_generation != generation
                    or self.phase != 'connected' or self.closed.is_set()
                    or self._fast_reaction_stop.is_set()
                    or self._fast_reaction_worker and self._fast_reaction_worker.is_alive()):
                return
            stop = self._fast_reaction_stop
            worker = threading.Thread(target=self._prepare_fast_reactions,
                                      args=(client, generation, stop), daemon=True,
                                      name='fast-reactions')
            self._fast_reaction_worker = worker
            worker.start()

    def _stop_fast_reactions(self):
        with self.lock:
            self._fast_reaction_stop.set()
            worker = self._fast_reaction_worker
        # A synthesis already in progress may finish, but no closed session retains
        # a CPU worker. Never join while holding the lock it needs for publication.
        if worker and worker is not threading.current_thread():
            worker.join()
        with self.lock:
            if self._fast_reaction_worker is worker:
                self._fast_reaction_worker = None
                self._fast_reaction_cache = {}

    def _prepare_fast_reactions(self, client, generation, stop):
        """Keep the current stage's three vocals and two derived grumbles; retain no PCM."""
        from .sequences import with_voice
        from .audio import pcm_to_packets
        try:
            while not stop.is_set():
                with self.lock:
                    if (self.client is not client or self.connection_generation != generation
                            or self.phase != 'connected' or self.closed.is_set()):
                        return
                    stage = (self.life or {}).get('stade') or 'bebe'
                    ready = (not self.memory_opening and self.lifecycle == 'awake'
                             and not self.pending_wake_after_put_down)
                    kinds = (('startle', 'surprise'), ('dizzy', 'surprise'), ('annoyed', 'colere'))
                    personality = self.voice_personality
                    missing = [(kind, emotion) for kind, emotion in kinds
                               if (stage, personality, kind) not in self._fast_reaction_cache]
                if not ready or not missing:
                    if stop.wait(.05):
                        return
                    continue
                kind, emotion = missing[0]
                silent = self._fast_reaction_silent[kind]
                if stop.is_set():
                    return
                vocal = vocalises.synthesize(emotion, personality=personality, seed=7, stage=stage)
                if stop.is_set():
                    return
                audio = tuple(pcm_to_packets(vocal.samples))
                voiced = with_voice(silent, audio, vocal.timing, urgent=True)
                still_silent = self._fast_reaction_still_silent[kind]
                still_voiced = with_voice(still_silent, audio, vocal.timing, urgent=True)
                grumbles = {}
                if kind == 'annoyed':
                    # Derive a short wordless grumble off-lock, with a quiet tail.
                    import numpy as np
                    pcm = vocal.samples[:int(.22 * vocal.sample_rate)].copy()
                    fade = min(len(pcm), int(.04 * vocal.sample_rate))
                    pcm[-fade:] = (pcm[-fade:] * np.linspace(1, 0, fade)).astype(pcm.dtype)
                    grumble_audio = tuple(pcm_to_packets(pcm))
                    del pcm
                    for after in ('groggy', 'groggy_strong'):
                        quiet = self._fast_reaction_silent[after]
                        still = self._fast_reaction_still_silent[after]
                        grumbles[(stage, personality, after)] = (
                            quiet, with_voice(quiet, grumble_audio, urgent=True), grumble_audio,
                            still, with_voice(still, grumble_audio, urgent=True))
                del vocal
                with self.lock:
                    if (self.client is not client or self.connection_generation != generation
                            or self.closed.is_set() or stop.is_set()):
                        return
                    if (stage == ((self.life or {}).get('stade') or 'bebe')
                            and personality == self.voice_personality):
                        self._fast_reaction_cache = {key: value for key, value in self._fast_reaction_cache.items()
                                                     if key[:2] == (stage, personality)}
                        self._fast_reaction_cache[(stage, personality, kind)] = (silent, voiced, audio, still_silent, still_voiced)
                        self._fast_reaction_cache.update(grumbles)
        except Exception as exc:
            with self.lock:
                if self.client is client and self.connection_generation == generation:
                    self._event(_('Fast reaction preparation unavailable: {error}', error=type(exc).__name__))

    def _play_fast_reaction(self, situation, client, detected_at):
        """Reuse a prepared clip; Stop and transport/game state are checked at execution."""
        with self.lock:
            game_reaction = situation in ('game_wake', 'game_body_wake')
            if (self.motion.stop_latched or self.client is not client or self.phase != 'connected'
                    or client.conn.state != client.conn.CONNECTED or self.lifecycle != 'awake'
                    or self.state_at is None or time.monotonic() - self.state_at >= self.TELEMETRY_TIMEOUT
                    or self.program.active or self.navigation.active
                    or (not self.brain.enabled and not game_reaction)
                    or self.game.active and not game_reaction
                    or game_reaction and (not isinstance(self.game, ReveilleMoiGame) or self.game.state != 'waking')):
                return False
            stage = (self.life or {}).get('stade') or 'bebe'
            kind = self.FAST_REACTIONS[situation]
            prepared = self._fast_reaction_cache.get((stage, self.voice_personality, kind))
            voiced = bool(self.vocalizations_enabled and not (self.day_phase and self.day_phase.quiet_reactions))
            shake_motion = situation in self.SHAKE_REACTIONS or situation == 'game_body_wake'
            if shake_motion:
                clip = prepared[1 if voiced else 0] if prepared else self._fast_reaction_silent[kind]
            else:
                clip = (prepared[4 if voiced else 3] if prepared
                        else self._fast_reaction_still_silent[kind])
            # Invalidate an older, slower physical reaction worker before it can enqueue.
            self.brain_generation += 1
            client.cancel_anim()
            client.enable_animations(True)
            held_face = self._shake_face_hold is not None
            if situation in self.SHAKE_REACTIONS:
                self._hold_shake_face(client)
            # Only these prepared body-shake clips receive the held allowance.
            if shake_motion and self.motion.active and self.motion.origin == 'secousse':
                self.motion.finish(self.motion.active)
            result = self.motion.play_clip('secousse' if shake_motion else 'compagnon', client, clip)
            if (result is not None and not result) or self.motion.stop_latched:
                if not held_face:
                    self._release_shake_face()
                return False
            # Send the already encoded first face now, without waiting for the animation
            # controller's next 30 Hz tick. All motor tracks passed the common gate.
            first = next((p for at in sorted(clip.keyframes) for p in clip.keyframes[at]
                          if type(p).__name__ == 'DisplayImage'), None)
            if first is not None:
                client.conn.send(first)
                if self._shake_face_hold is not None:
                    # The animation's initial transport frame has no image. It
                    # must repeat this expression rather than the previous face.
                    self._shake_face_hold[0].last_image_pkt = first
                latency_ms = max(0.0, (time.monotonic() - detected_at) * 1000)
                self._event(_('Fast reaction: detection → first packet {latency} ms', latency='{:.1f}'.format(latency_ms)),
                            category='robot.latence', level=Level.EVENT)
            self._companion_body_until = 0.0
            if shake_motion:
                self._shake_motion_until = time.monotonic() + max(clip.keyframes, default=0) / 1000 + .35
            self.companion_busy_until = time.monotonic() + max(clip.keyframes, default=0) / 1000 + .1
            self._companion_vocal_audio = prepared[2] if prepared and voiced else ()
            self._voice_pending = None
            self.last_utterance = {'type': 'vocalization' if self._companion_vocal_audio else 'silence',
                                   'texte': '', 'emotion': 'colere' if kind == 'annoyed' else 'surprise'}
            self._event(_('Reaction: {label}', label=i18n._(SITUATION_LABELS[situation]) if situation in SITUATION_LABELS else situation))
            return True

    def _companion_react(self, situation, client, now, words=None):
        from .reactions import choose
        if self.self_right_back or self.self_righting.active:
            if not self.self_righting.active and self.self_righting.phase != 'announcing':
                if situation in self.URGENT_REACTIONS or situation == 'stuck_over':
                    if self.self_righting.phase != 'help':
                        self._self_right_signal()
                    elif (self._self_right_help_at is None
                          or now - self._self_right_help_at >= self.brain.STUCK_REPEAT):
                        self._self_right_help()
            return
        if self._shake_priority(now) and situation != 'falling' and situation not in self.SHAKE_REACTIONS and situation not in ('game_wake', 'game_body_wake'):
            return
        if situation == 'falling' and self.motion.origin == 'secousse':
            self.motion.finish(self.motion.active)
        if situation in self.FAST_REACTIONS:
            if situation == 'robot_groggy_strong':
                self._mood_event('secoue_fort', apply_needs=False)
            elif situation == 'robot_groggy':
                self._mood_event('secoue_apres', apply_needs=False)
            if situation in self.REACTION_MOODS:
                self._mood_event(self.REACTION_MOODS[situation])
            self._play_companion_clip(REACTIONS[situation].fallback, None, self.brain_generation,
                                      client, True, situation, still=True, detected_at=now)
            return
        if situation == 'robot_greeting':
            with self.lock:
                if self.motion.stop_latched or self._robot_greeting_busy(now):
                    return
        # Learning belongs to external facts, never to a reaction or its retries.
        if situation in self.REACTION_MOODS:
            self._mood_event(self.REACTION_MOODS[situation],
                             apply_needs=not (self.cube_play is not None and situation in ('cube_win', 'cube_sad')))
        flags = client.robot_status if type(client.robot_status) is int else 0
        if flags & 0x4000 and situation not in self.URGENT_REACTIONS and not flags & 0x1000:
            return
        head = math.degrees(getattr(getattr(client, 'head_angle', None), 'radians', 0.0))
        name, fallback, phrase = choose(situation, self._trigger_lib(), head, chooser=self.variant_chooser,
                                        moods=self.humeurs.values(), stage=(self.life or {}).get('stade') or 'adulte',
                                        traits=self.besoins.trait_weights())
        if situation in ('first_face', 'reunion', 'reunion_known'):
            self._life_met(situation)
        if phrase and '{' in phrase:
            # The name (and the game) of the person met; without them, the plain phrase.
            words = dict(words or {})
            if self.face_name:
                words.setdefault('nom', self.face_name)
            try:
                phrase = phrase.format(**words)
            except (KeyError, IndexError, ValueError):
                phrase = REACTIONS[situation].phrase
        if ((self.stage_behavior and self.stage_behavior.max_vocabulary == 0)
                or (self.day_phase and self.day_phase.quiet_reactions)):
            phrase = None
        # A meeting worker must see other reactions' reservations, not its own.
        if situation != 'robot_greeting':
            self.companion_busy_until = now + 1.0       # until the clip is ready
        generation = self.brain_generation
        urgent = situation in self.URGENT_REACTIONS
        threading.Thread(target=self._play_companion_clip, daemon=True,
                         args=(name or fallback, phrase, generation, client, urgent, situation,
                               # Studying a face: no head swing that would lose it.
                               situation.startswith(('game_', 'hand_', 'high_five_', 'sign_'))
                               or situation in ('cube_colour', 'colour_found') or bool(flags & 0x8)
                               or situation == 'acquaintance_study' or not self._turn_safe(now)),
                         kwargs=({**({'game_context': (self.game_generation, self.game.state)}
                                    if situation.startswith('game_') else {}),
                                  **({'words': dict(words)} if words and situation == 'colour_found' else {})})).start()

    def _play_companion_clip(self, name, phrase, generation, client, urgent, situation, still=False, game_context=None, words=None, detected_at=None):
        played = False
        try:
            played = self._try_play_companion_clip(name, phrase, generation, client, urgent, situation,
                                                  still=still, game_context=game_context, words=words, detected_at=detected_at)
        finally:
            if situation == 'gift_show' and not played:
                with self.lock:
                    self.brain.discard_gift()

    def _try_play_companion_clip(self, name, phrase, generation, client, urgent, situation, still=False, game_context=None, words=None, detected_at=None):
        if self._shake_priority(time.monotonic()) and situation != 'falling' and not situation.startswith(('robot_', 'game_')):
            return False
        if situation in self.FAST_REACTIONS:
            with self.lock:
                if (self.brain_generation != generation
                        or game_context is not None and game_context != (self.game_generation, self.game.state)):
                    return False
                return self._play_fast_reaction(situation, client, time.monotonic() if detected_at is None else detected_at)
        try:
            # Near a known edge: eyes and sound only, no head or lift swing to shift the weight.
            clip = self._build_expression_clip(name, still=still)
        except Exception as exc:
            with self.lock:
                self._event(_('Reaction unavailable: {error}', error=str(exc) or type(exc).__name__))
            return
        with self.lock:
            utterance = self._reaction_utterance(situation, words)
            quiet = bool(self.day_phase and self.day_phase.quiet_reactions)
            enabled = self.vocalizations_enabled
            personality, seed = self.voice_personality, self.voice_seed
            self.voice_seed += 1
            stage = (self.life or {}).get('stade') or 'bebe'
        audio, vocal = None, None
        spoken_text = ''
        # Automatic learned words use the installed Piper voice; manual speech keeps its existing choice.
        if utterance.text and not quiet:
            try:
                variant = self.voice_variant
                if self.media.speech.parse(variant)[0] != 'piper' or not self.media.voice_usable(variant):
                    from .voice import CATALOG
                    variant = next(('piper:' + name + ':naturelle' for name in CATALOG
                                    if self.media.voice_usable('piper:' + name + ':naturelle')), None)
                if variant:
                    audio = self.media.synthesize(utterance.text, variant)
                    spoken_text = utterance.text
            except Exception:
                audio = None
        if not audio and enabled and not quiet and utterance.kind != 'silence':
            vocal = vocalises.synthesize(utterance.emotion,
                babbling=bool(utterance.kind == 'babbling' or utterance.text),
                personality=personality, seed=seed, stage=stage,
                syllables=utterance.syllables or None)
            from .audio import pcm_to_packets
            audio = pcm_to_packets(vocal.samples)
        from .sequences import with_voice
        original_clip = clip
        if audio:
            clip = with_voice(clip, audio, vocal.timing if vocal else None, urgent=urgent or situation == 'cliff')
        with self.lock:
            game_reaction = situation.startswith('game_') and situation != 'game_invite'
            if game_context is not None and game_context != (self.game_generation, self.game.state):
                return
            if self.lifecycle != 'awake':
                return
            if self._shake_priority(time.monotonic()) and situation != 'falling' and situation not in self.SHAKE_REACTIONS and not game_reaction:
                return False
            meeting_reaction = (situation == 'robot_greeting' and self.meeting_transport is not None
                                and self.meeting_channel is not None and self.meeting.phase == 'cooldown')
            if ((not self.brain.enabled and not game_reaction and situation != 'cube_colour' and not meeting_reaction)
                    or situation == 'robot_greeting' and not meeting_reaction
                    or self.brain_generation != generation or self.client is not client):
                return
            if self.state_at is None or time.monotonic() - self.state_at >= self.TELEMETRY_TIMEOUT:
                return
            if self.program.active or self.game.active and not game_reaction or self.navigation.active:
                return
            if situation == 'robot_greeting' and (self.motion.stop_latched
                    or self._robot_greeting_busy(time.monotonic())):
                return
            if spoken_text:
                current = {word.key: word for word in self.vocabulary.words if word.sayable}
                labels = getattr(getattr(self.vision, 'registry', None), 'labels', {})
                people = {self._person(label) for label in labels.values()} if isinstance(labels, dict) else set()
                if any(key not in current or current[key].category == 'name' and
                       (current[key].person_id not in people or current[key].text not in spoken_text)
                       for key in utterance.word_keys):
                    return False
            if situation == 'gift_show':
                moods = self.humeurs.values()
                flags = client.robot_status if type(client.robot_status) is int else 0
                if (flags & (0x8 | 0x20 | 0x4000) or self.enrolling or self.drive_deadline
                        or self.companion_orientation != 'upright' or not self._turn_safe(time.monotonic())
                        or self.explore is not None or self.searching or self.cube_play is not None
                        or self.cube_search is not None or self.docking is not None or self.charger_search is not None
                        or self.day_phase and (self.day_phase.phase == 'nuit' or self.day_phase.quiet_reactions)
                        or moods['calme'] <= self.brain.GIFT_CALM_ABOVE):
                    return
            if vocal and not self.vocalizations_enabled:
                clip = original_clip
                vocal = None
                audio = None
            if urgent:
                client.cancel_anim()
            duration = (max(clip.keyframes) / 1000.0 if clip.keyframes else 1.0) + .5
            if audio:
                duration = max(duration, len(audio) / 30.0 + .5)
            self.companion_busy_until = time.monotonic() + duration
            self._companion_body_until = (time.monotonic() + duration if any(
                type(p).__name__ in ('AnimHead', 'AnimLift')
                for ps in clip.keyframes.values() for p in ps) and not self.motion.has_wheels(clip) else 0.0)
            client.enable_animations(True)
            played = self.motion.play_clip('compagnon', client, clip)
            if played is not None and not played:
                self._companion_body_until = 0.0
                self.companion_busy_until = time.monotonic()
                return False
            self._companion_vocal_audio = tuple(audio) if vocal else ()
            self.last_utterance = {'type': utterance.kind if spoken_text else
                                   ('babbling' if vocal and (utterance.text or utterance.kind == 'babbling') else
                                    'vocalization' if vocal else 'silence'),
                                   'texte': spoken_text, 'emotion': utterance.emotion}
            self._voice_pending = ({'utterance': utterance, 'generation': generation, 'client': client,
                                    'end': time.monotonic() + duration} if spoken_text else None)
            if situation == 'called_by_name' and self.name_look_until:
                self.name_look_until = time.monotonic() + duration + self.NAME_LOOK_S
            if situation == 'called_by_name' and self.name_focus_until:
                self.name_focus_until = time.monotonic() + duration + self.NAME_LOOK_S
            if situation == 'gift_show':
                at = time.monotonic()
                self.gift_lights = {'until': at + duration, 'cubes': []}
                for ident, cube in self.cube_connections.items():
                    self.gift_lights['cubes'].append((ident, cube['factory_id'], cube.get('color', 'off')))
                    try:
                        self._cube_light(ident, 'green', temporary=True)
                    except Exception:
                        self._event(_('Cube light unavailable for the show'))
                self.brain.gift_wait_until = at + duration + self.brain.GIFT_WAIT_S
                # Reuse the existing mood event vocabulary; this is no game result.
                self._remember('humeur', subject=self._person(self.gift_person),
                               data={'spectacle': 'cadeau', 'sequence': 'rea:cadeau'})
            self._event(_('Reaction: {label}', label=i18n._(SITUATION_LABELS[situation]) if situation in SITUATION_LABELS else situation))
            return True

    @staticmethod
    def _cube_number(kind):
        return next((n for n in (1, 2, 3) if str(kind).endswith('LIGHTCUBE' + str(n))), None)

    def _three_distinct_cubes(self):
        cubes = list(self.cube_connections.values())
        return (set(self.cube_connections) == {0, 1, 2} and len({c['factory_id'] for c in cubes}) == 3
                and {self._cube_number(c['type']) for c in cubes} == {1, 2, 3})

    def _cubes_multi_snapshot(self, now):
        cubes = []
        for number in (1, 2, 3):
            connected = [(radio_id, cube) for radio_id, cube in self.cube_connections.items()
                         if self._cube_number(cube['type']) == number]
            radio_id, cube = connected[0] if len(connected) == 1 else (None, {})
            unique = bool(cube) and sum(c['factory_id'] == cube['factory_id']
                                       for c in self.cube_connections.values()) == 1
            detected = any(obj.get('type_value') == number and now - obj['seen_at'] < 30
                           for obj in self.objects.values())
            cubes.append({'number': number, 'connected': unique,
                          'available': unique or detected, 'object_id': radio_id,
                          'factory_id': cube.get('factory_id'),
                          'state': _('connected') if unique else _('detected') if detected else _('unavailable')})
        return {'confirmed': self.cubes_multi_confirmed and self._three_distinct_cubes(),
                'connected_count': len(self.cube_connections), 'cubes': cubes,
                'diagnostic_running': self.cubes_multi_diagnostic is not None,
                'last_result': self.cubes_multi_result,
                'reports': [dict(report) for report in self.cubes_multi_reports]}

    def _start_cubes_diagnostic(self, now):
        if self.cubes_multi_diagnostic:
            raise RobotError(_('Three-cube check already running.'))
        self._stop_companion(_('Explicit three-cube check'))
        self.cube_connect_pending = None
        self._release_cube_reservations()
        self.cubes_multi_confirmed = False
        # One physical identity per cube type, with paired identities preferred.
        candidates = []
        connected = {c['factory_id'] for c in self.cube_connections.values()}
        for number in (1, 2, 3):
            if any(self._cube_number(c['type']) == number for c in self.cube_connections.values()):
                continue
            choices = [factory for factory, obj in self.objects.items()
                       if obj.get('type_value') == number and now - obj['seen_at'] < 30
                       and factory not in connected]
            if choices:
                candidates.append(min(choices, key=lambda factory: (factory not in self.saved_cubes, factory)))
        self.cubes_multi_diagnostic = {'candidates': candidates, 'pending': None, 'deadline': now}
        self.cubes_multi_result = _('Three-cube check running…')
        self._event(self.cubes_multi_result, category='cubes.multi')
        for radio_id, cube in self.cube_connections.items():
            self._event(_('Cube already connected: object_id={object_id}, factory_id={factory_id}', object_id=radio_id, factory_id=cube['factory_id']),
                        category='cubes.multi')
        self._cubes_diagnostic_tick(now)

    def _finish_cubes_diagnostic(self, diagnostic_result):
        if self.cubes_multi_diagnostic is None:
            return
        self.cubes_multi_diagnostic = None
        self._release_cube_reservations()
        self.cubes_multi_result = diagnostic_result
        self._event(diagnostic_result, category='cubes.multi')

    def _cubes_diagnostic_tick(self, now):
        diagnostic = self.cubes_multi_diagnostic
        if diagnostic is None:
            return
        c = self.client
        if (not c or self.phase != 'connected' or c.conn.state != c.conn.CONNECTED
                or self.state_at is None or now - self.state_at >= self.TELEMETRY_TIMEOUT):
            self._finish_cubes_diagnostic(_('Check interrupted: link or telemetry lost.'))
            return
        if self._three_distinct_cubes():
            self.cubes_multi_confirmed = True
            self._finish_cubes_diagnostic(_('Three distinct cubes connected at the same time: Memory is available.'))
            return
        if diagnostic['pending'] is not None and now < diagnostic['deadline']:
            return
        if diagnostic['pending'] is not None:
            self._event(_('Check: no confirmation for factory_id={factory_id}.', factory_id=diagnostic['pending']),
                        category='cubes.multi')
            self._release_cube_reservations([slot for slot, factory in self.cube_slots.reserved.items()
                                             if factory == diagnostic['pending']])
            diagnostic['pending'] = None
        if not diagnostic['candidates']:
            missing = [str(cube['number']) for cube in self._cubes_multi_snapshot(now)['cubes']
                       if not cube['connected']]
            self._finish_cubes_diagnostic(_('Simultaneous connection not confirmed. Missing cubes: {cubes}. '
                                            'One-cube precaution kept.', cubes=', '.join(missing)))
            return
        factory = diagnostic['candidates'].pop(0)
        diagnostic['pending'], diagnostic['deadline'] = factory, now + self.CUBE_CONNECT_TIMEOUT_S
        try:
            self._request_cube_connection(c, factory, self.objects[factory]['type_value'], now=now)
        except Exception:
            self._finish_cubes_diagnostic(_('Check interrupted: connection request not sent.'))
            return
        self._event(_('Check: connection requested for factory_id={factory_id}.', factory_id=factory), category='cubes.multi')

    CUBE_CONNECT_TIMEOUT_S = 4.0

    def _release_cube_reservations(self, slots=None):
        # Cancel the robot's pending request before making its slot available again.
        for slot in list(self.cube_slots.reserved) if slots is None else slots:
            if slot in self.cube_slots.connected:
                continue
            try:
                free_slot(self.client, slot)
            except Exception:
                self._event(_('Release of cube slot {slot} not sent.', slot=slot), category='cubes.multi')
                continue
            self.cube_slots.free(slot)

    def _cube_connection_tick(self, now):
        if self.cube_connect_pending and now >= self.cube_connect_pending[2]:
            self.cube_connect_pending = None
            self._event(_('Cube change cancelled: disconnection not confirmed.'), category='cubes.multi')
        expired = [slot for slot, factory in self.cube_slots.reserved.items()
                   if slot not in self.cube_slots.connected
                   and now - self.cube_attempts.get(factory, -1e9) >= self.CUBE_CONNECT_TIMEOUT_S]
        self._release_cube_reservations(expired)

    def _request_cube_connection(self, client, factory_id, cube_type, *, preferred_slot=None, now=None):
        try:
            slot = self.cube_slots.allocate(factory_id, cube_type, preferred_slot=preferred_slot)
        except ValueError as exc:
            raise RobotError(_('No cube slot available, or a cube of this type is already reserved.')) from exc
        self.cube_attempts[factory_id] = time.monotonic() if now is None else now
        try:
            connect_cube(client, factory_id, slot)
        except Exception:
            if slot not in self.cube_slots.connected:
                self.cube_slots.free(slot)
            raise
        return slot

    def _connect_available_cube(self, client, now):
        self._cube_connection_tick(now)
        # Ordinary companion use keeps one cube; games and programs own preparation requests.
        if (self.program.active or self._preparing_game() or self.cubes_multi_diagnostic or self.cube_connect_pending or self.cube_connections
                or any(slot not in self.cube_slots.connected for slot in self.cube_slots.reserved)
                or any(now - at < 8 for at in self.cube_attempts.values())):
            return
        connected_ids = {cube['factory_id'] for cube in self.cube_connections.values()}
        # Saved cubes first, as the original app's manual cube pool; others remain a fallback.
        candidates = sorted(self.objects.items(), key=lambda item: item[0] not in self.saved_cubes)
        for factory_id, obj in candidates:
            if (obj.get('type_value') in (1, 2, 3) and factory_id not in connected_ids
                    and now - obj['seen_at'] < 15 and now - self.cube_attempts.get(factory_id, -1e9) >= 30):
                self._request_cube_connection(client, factory_id, obj['type_value'], preferred_slot=1, now=now)
                self._event(_('Connection to a saved cube requested') if factory_id in self.saved_cubes
                            else _('Connection to a cube requested'))
                return

    def _stop_search(self, reason):
        self._stop_explore(reason)
        self.searching = False
        self.search_reason = reason
        if self.search_wheels_active and self.client:
            self.motion.wheels('compagnon', self.client, 0, 0)
            self.search_wheels_active = False
            self.drive_deadline = 0

    # --- Free exploration (companion) ------------------------------------
    def _start_explore(self, c, now):
        from .explore import ExploreRun, Snapshot
        if self._edge_flags(c) & (0x8 | 0x20 | 0x1000 | 0x2000 | 0x4000):
            raise RobotError(_('Cannot explore: robot picked up, on the charger or at the edge.'))
        pose = self._navigation_pose()
        if pose is None:
            raise RobotError(_('Robot position unavailable.'))
        home = self._valid_home()
        anchor = (home[0], home[1]) if home is not None else None
        c.cancel_anim()
        self.motion.lift('compagnon', c, 32)
        if self.vision:
            self._set_camera(c, True)
        origin = pose.origin_id
        self.explore = ExploreRun(Snapshot(now, pose.x_mm, pose.y_mm, pose.heading_rad), anchor=anchor,
                                  clear=lambda x, y, h: self.table.clear_ahead(x, y, h, origin, time.monotonic()),
                                  back_room=lambda x, y, h: self.table.backup_room(x, y, h, origin, ExploreRun.BACKUP_MM))
        self.bumped_at = None
        self._event(_('Exploration'))

    def _stop_explore(self, reason):
        if self.explore is None:
            return
        self.explore = None
        self.drive_deadline = 0
        if self.client:
            try:
                self.motion.wheels('compagnon', self.client, 0, 0)
            except Exception:
                pass

    def _explore_tick(self, now):
        from .explore import Snapshot
        run, c = self.explore, self.client
        if run is None:
            return
        if (c is None or self.phase != 'connected' or c.conn.state != c.conn.CONNECTED
                or self.state_at is None or now - self.state_at > self.TELEMETRY_TIMEOUT
                or not self.brain.enabled or not self.companion_wheels or self.lifecycle != 'awake'):
            self._stop_explore(_('Exploration interrupted'))
            return
        flags = self._edge_flags(c)
        if flags & (0x8 | 0x20 | 0x1000):
            self._stop_explore(_('Exploration interrupted: picked up or on the charger'))
            return
        pose = self._navigation_pose()
        if pose is None:
            self._stop_explore(_('Position unavailable'))
            return
        bumped = self.bumped_at is not None and now - self.bumped_at < 0.5
        self.bumped_at = None if bumped else self.bumped_at
        commands = run.step(Snapshot(now, pose.x_mm, pose.y_mm, pose.heading_rad,
                                     cliff=bool(flags & 0x4000), bumped=bumped))
        for command in commands:
            kind = command[0]
            if kind == 'wheels':
                self.motion.wheels('compagnon', c, command[1], command[2])
                self.drive_deadline = now + 0.6
            elif kind == 'stop':
                self.motion.wheels('compagnon', c, 0, 0)
                self.drive_deadline = 0
            elif kind == 'head':
                self.motion.head('compagnon', c, math.radians(command[1]))
            elif kind == 'react':
                self._companion_react(command[1], c, now)
            elif kind == 'done':
                self._event(command[1])
                self.explore = None
                self.drive_deadline = 0

    def _search_tick(self, now):
        c = self.client
        if not self.searching or not c:
            return
        if (not self.autonomy or not self.vision or c.conn.state != c.conn.CONNECTED
                or self.state_at is None or now - self.state_at > self.TELEMETRY_TIMEOUT
                or not self.face_time or now - self.face_time > 2):
            self._stop_search(_('Camera or telemetry unavailable'))
            return
        if c.robot_status & self.SEARCH_UNSAFE_FLAGS:
            self._stop_search(_('Search stopped: robot picked up, on the charger or edge detected'))
            return
        if now - self.search_started >= self.SEARCH_LIMIT:
            self._mood_event('recherche_visage_vaine')
            self._stop_search(_('Search finished without a face'))
            return
        if self.faces and now - self.face_time < 2:
            self._stop_search(_('Face found'))
            return
        if not self.search_head_raised:
            # Look up once, where faces are, and hold: only the body sweeps.
            self.motion.head(self.search_motion_origin, c, math.radians(self.SEARCH_HEAD_DEG),
                             max_speed=self.GAZE_HEAD_SPEED_RADPS, accel=self.GAZE_HEAD_ACC_RADPS2)
            self.search_head_raised = True
        if (now >= self.search_next_wheels and not self.search_wheels_active
                and not (self.brain.enabled and not self._turn_safe(now))):     # near an edge: head only
            # Sweep left, then right, return towards the start and change position.
            movements = ([(-35, 35)] * 2 + [(35, -35)] * 4
                         + [(-35, 35)] * 2 + [(35, 35), (-35, -35)])
            if self.brain.enabled:
                # The supervisor has no obstacle map, so it may only turn in place.
                movements = [(-25, 25)] * 2 + [(25, -25)] * 4 + [(-25, 25)] * 2
            left, right = movements[self.search_step % len(movements)]
            self.motion.wheels(self.search_motion_origin, c, left, right)
            self.search_wheels_active = True
            self.drive_deadline = now + .6
            self.search_step += 1
            self.search_next_wheels = now + 1.25

    def _finish_planner_stop(self, callback):
        # Planner execution can hold its lock while entering command(). Never
        # wait for that lock under the session lock. Reapply Stop afterwards
        # so a plan racing cancellation cannot leave the motors running.
        try:
            callback()
        finally:
            try:
                self.command('stop', {}, _cancel_planner=False)
            except RobotError:
                pass  # Already disconnected; no motors remain under this session.

    def command(self, action, data, *, _cancel_planner=True, _user=True):
        # Keep an uncontended Stop atomic without sending it twice. A contended
        # Stop still runs before waiting, then silences the previous lock owner.
        stop_lock = (action == 'stop' and (not _cancel_planner or self.stop_callback is None)
                     and self.lock.acquire(blocking=False))
        try:
            return self._command(action, data, _cancel_planner=_cancel_planner, _user=_user,
                                 _repeat_stop=not stop_lock)
        finally:
            if stop_lock:
                self.lock.release()

    def _command(self, action, data, *, _cancel_planner=True, _user=True, _repeat_stop=True):
        closing = action == 'stop' and self.phase == 'disconnecting'
        # Offline editor commands never touch the robot: they leave its reaction alone.
        if _user and action not in ('stop', 'creation_preview', 'creation_save', 'creation_load'):
            with self.lock:
                self._end_shake_reaction()
        if action == 'rencontre' or action.startswith('rencontre_'):
            with self.lock:
                return self._meeting_command(action, data, user=_user)
        if action in ('creation_preview', 'creation_save', 'creation_load'):
            from .editeur import Timeline, preview_timeline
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
            stopped_client = self.client
            early_stop_confirmed = self.motion.stop(stopped_client)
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
                action in ('drive', 'head', 'lift', 'animation', 'creation_play', 'navigate',
                           'called_by_name', 'drive_off_charger', 'return_to_charger', 'find_charger',
                           'dock_cube', 'cube_play', 'put_down_cube', 'game_play', 'game_ready',
                           'game_color', 'enroll_face', 'cubes_diagnostic', 'colour_learn')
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
            from .editeur import Timeline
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
            if action in ('drive', 'stop', 'head', 'lift', 'animation', 'speech', 'voice', 'search', 'drive_off_charger', 'return_to_charger', 'find_charger'):
                self.pending_wake_after_put_down = False
                self.pending_sleep_after_put_down = False
            if (self.lifecycle != 'awake' and (action == 'stop' or not self.motion.stop_latched)
                    and not (action == 'search' and data.get('enabled') is False)
                    and action in ('drive', 'stop', 'head', 'lift', 'animation', 'speech', 'voice', 'search', 'drive_off_charger', 'return_to_charger', 'find_charger')):
                self._cancel_lifecycle(_('Transition interrupted by a command'))
            if action == 'called_by_name':
                if not self.brain.enabled:
                    raise RobotError(_('Wait for the companion to resume to call Cozmo by his name.'))
                now = time.monotonic()
                self.name_called_at = now
                if self.lifecycle == 'asleep':
                    self.brain.woke(now)
                    self._start_lifecycle('wake', c)
                self._brain_tick(now)
            elif action == 'drive':
                left = self._number(data, 'left', -80, 80)
                right = self._number(data, 'right', -80, 80)
                self._stop_navigation('manual_drive')
                self._stop_search(_('Manual driving'))
                self._stop_companion(_('Manual driving'))
                self.companion_resume_after = time.monotonic() + 2.0
                self.autonomy = False
                retreat = left <= 0 and right <= 0 and left + right < 0
                if self.manual_edge and retreat:
                    self.manual_edge = False
                elif self.manual_edge and (left or right):
                    raise RobotError(_('Drop ahead: reverse first.'))
                self._require_motion(self.motion.wheels('interface', c, left, right, expiry_wheels_only=False))
                self.drive_deadline = time.monotonic() + 0.6
            elif action == 'drive_off_charger':
                self._start_charger_exit(c, time.monotonic())
            elif action == 'return_to_charger':
                self._go_home(c, time.monotonic())
            elif action == 'find_charger':
                # ``visual`` forces the camera search even when odometry knows the charger.
                self._go_home(c, time.monotonic(), visual=bool((data or {}).get('visual')))
            elif action == 'dock_cube':
                self._start_fw_dock(c, data)
            elif action == 'cube_play':
                if self.enrolling:
                    raise RobotError(_('Cozmo is learning a face: wait a moment.'))
                reason = self._start_cube_play(c, time.monotonic(), game=data.get('game'))
                if reason is not None:
                    raise RobotError(reason)
            elif action == 'put_down_cube':
                self._stop_companion(_('Putting the cube down'))
                self._start_put_down(c)
            elif action == 'stop':
                self._stop_fw_dock(_('stop requested'))
                self._stop_game(_('Stop requested.'))
                self._stop_search(_('Stop requested'))
                self._stop_companion(_('Stop requested'), keep_wanted=False, restore_hand_lift=False)
                self.companion_busy_until = self.companion_resume_after = 0.0
                self.autonomy = False
                self.drive_deadline = 0
                if not early_stop_confirmed or not stop_confirmed:
                    raise RobotError(_('Motor stop not confirmed.'))
            elif action == 'head':
                self._stop_search(_('Manual driving'))
                self._stop_companion(_('Manual driving'))
                self.companion_resume_after = time.monotonic() + 2.0
                self.autonomy = False
                self._require_motion(self.motion.head('interface', c, math.radians(self._number(data, 'degrees', -25, 44))))
            elif action == 'lift':
                self._stop_search(_('Manual driving'))
                self._stop_companion(_('Manual driving'))
                self.companion_resume_after = time.monotonic() + 2.0
                self._require_motion(self.motion.lift('interface', c, self._number(data, 'mm', 32, 92)))
            elif action == 'camera':
                if type(data.get('enabled')) is not bool:
                    raise ValueError(_('Invalid camera value.'))
                if _user:
                    self._companion_control_preference(action, data['enabled'])
                self._set_camera(c, data['enabled'] and self.lifecycle != 'asleep')
                if not data['enabled']:
                    self._stop_search(_('Camera turned off'))
                    self._stop_companion(_('Camera turned off'))
                    self.autonomy = False
                    if self.vision:
                        self.vision.closed.set()
                        self.vision = None
                    self.faces = []
                    self.image = None
            elif action == 'vision':
                if type(data.get('enabled')) is not bool:
                    raise ValueError(_('Invalid vision value.'))
                if _user:
                    self._companion_control_preference(action, data['enabled'])
                if data['enabled'] and self.vision is None:
                    from .vision import FaceVision
                    self.vision = FaceVision(self._on_detection)
                    if 'camera' not in self.companion_disabled_controls:
                        self._set_camera(c, True)
                elif not data['enabled']:
                    self._stop_search(_('Detection turned off'))
                    self._stop_companion(_('Detection turned off'))
                    self.autonomy = False
                    if self.vision:
                        self.vision.closed.set()
                    self.vision = None
                    self.faces = []
            elif action == 'autonomy':
                if type(data.get('enabled')) is not bool or (data['enabled'] and not self.vision):
                    raise ValueError(_('Turn on face detection before following.'))
                if _user:
                    self._companion_control_preference(action, data['enabled'])
                self.autonomy = data['enabled']
                if not self.autonomy:
                    self._stop_search(_('Following turned off'))
                    self._stop_companion(_('Following turned off'))
                else:
                    self.search_reason = None
            elif action == 'search':
                if type(data.get('enabled')) is not bool:
                    raise ValueError(_('Invalid search value.'))
                if data['enabled']:
                    now = time.monotonic()
                    if self.enrolling:
                        raise RobotError(_('Cozmo is learning a face: wait a moment.'))
                    if not self.autonomy or not self.vision or not self.camera_enabled:
                        raise RobotError(_('Turn on following and the camera before searching.'))
                    if not self.face_time or now - self.face_time > 2:
                        raise RobotError(_('Wait for a camera image before searching.'))
                    if c.robot_status & self.SEARCH_UNSAFE_FLAGS:
                        raise RobotError(_('Put the robot on the floor, off the charger and away from edges.'))
                    self.motion.halt(c)
                    self.drive_deadline = 0
                    self.search_wheels_active = False
                    self.searching = True
                    self.search_motion_origin = 'interface' if _user else 'compagnon'
                    self.search_started = now
                    self.search_next_wheels = now
                    self.search_step = 0
                    self.search_head_raised = False
                    self.search_reason = None
                else:
                    if _user:
                        self._companion_control_preference(action, False)
                    self._stop_search(_('Search stopped'))
                    self._stop_companion(_('Search stopped'))
                if data['enabled'] and _user:
                    self._companion_control_preference(action, True)
            elif action == 'companion':
                # Legacy activation clients remain accepted; companion mode is automatic.
                if type(data.get('enabled')) is not bool:
                    raise ValueError(_('Invalid companion mode value.'))
                if data['enabled']:
                    self.companion_wanted = True
                    if self.lifecycle == 'asleep':
                        self._start_lifecycle('wake', c)
                    else:
                        self._companion_resume_tick(time.monotonic())
            elif action == 'companion_settings':
                if set(data) - {'wheels', 'explore', 'battery_low', 'battery_critical', 'vocalisations'} or not data:
                    raise ValueError(_('Unknown companion setting.'))
                low = self._number(data, 'battery_low', 3.3, 4.5) if 'battery_low' in data else self.brain.battery_low
                critical = (self._number(data, 'battery_critical', 3.3, 4.5) if 'battery_critical' in data
                            else self.brain.battery_critical)
                if critical > low:
                    raise ValueError(_('The critical threshold must be lower than or equal to the low threshold.'))
                if 'vocalisations' in data:
                    self._command('voice_settings', {'vocalisations': data['vocalisations']}, _user=False)
                self.brain.battery_low, self.brain.battery_critical = float(low), float(critical)
                # Obsolete movement preferences are accepted and ignored for old clients.
                for key in ('wheels', 'explore'):
                    if key in data and type(data[key]) is not bool:
                        raise ValueError(_('Invalid movement setting.'))
            elif action == 'enroll_face':
                if not self.vision:
                    raise ValueError(_('Turn on face detection.'))
                from .face_registry import FaceRegistry
                FaceRegistry.check_name(data.get('name'))
                if self.enrolling:
                    raise RobotError(_('Cozmo is already learning a face: wait a moment.'))
                enrolling = (self.vision, self.connection_generation, self.face_registry_generation,
                             *self._start_study(c, time.monotonic()))
                self.enrolling = True
            elif action == 'clear_faces':
                if self.vision:
                    registry = self.vision.registry
                else:
                    from .face_registry import FaceRegistry
                    import cv2
                    registry = FaceRegistry(cv2)
                self.face_registry_generation += 1
                self._forget_hand_people()
                registry.clear()
                self.vocabulary = parole.Vocabulary(tuple(word for word in self.vocabulary.words
                                                         if word.category != 'name'))
                self._speech_new_word = None
                self.last_utterance = None
                self.face_name = None
                self.people_seen.clear()
                if self.presence is not None:
                    self.presence['familiar'] = {}
                # Deleting the faces deletes what the memory knows of these people (docs/specs/memory.md).
                if self.memoire.is_open:
                    try:
                        self.memoire.erase('personnes', wait=False)
                        self._save_voice()
                    except MemoryClosed:
                        pass
            elif action in ('voice', 'speech'):
                c.enable_animations(True)
                self.motion.audio('interface' if _user else 'compagnon', c, audio)
                # Any clip started meanwhile would cut the sound (it clears the queue): the
                # companion waits for its end before its next reaction.
                self.companion_busy_until = max(self.companion_busy_until,
                                                time.monotonic() + len(audio) / 30 + .3)
            elif action == 'volume':
                percent = data.get('percent')
                if isinstance(percent, bool) or not isinstance(percent, int) or not 0 <= percent <= 100:
                    raise ValueError(_('The volume must be a whole number between 0 and 100.'))
                c.set_volume((percent * 65535 + 50) // 100)
                self.volume_percent = percent
            elif action == 'voice_variant':
                variant = data.get('voice')
                self.media.speech.parse(variant)            # ValueError : voix inconnue
                if not self.media.voice_usable(variant):
                    raise ValueError(_('This voice is not installed: download it in Settings.'))
                self.voice_variant = variant
                from .voice import save_choice
                save_choice(variant)
            elif action == 'cubes_diagnostic':
                if not _user:
                    raise RobotError(_('The three-cube check must be requested explicitly.'))
                self._start_cubes_diagnostic(time.monotonic())
            elif action == 'cube_connect':
                now = time.monotonic()
                self._cube_connection_tick(now)
                if self.cubes_multi_diagnostic:
                    raise RobotError(_('Three-cube check running: wait or stop.'))
                factory_id = data.get('factory_id')
                if isinstance(factory_id, bool) or not isinstance(factory_id, int):
                    raise ValueError(_('Invalid cube identifier.'))
                obj = self.objects.get(factory_id)
                if not obj or obj.get('type_value') not in (1, 2, 3) or time.monotonic() - obj['seen_at'] > 30:
                    raise RobotError(_('Cube not available.'))
                if any(cube['factory_id'] == factory_id for cube in self.cube_connections.values()):
                    raise RobotError(_('Cube already connected.'))
                if any(slot not in self.cube_slots.connected for slot in self.cube_slots.reserved):
                    raise RobotError(_('A cube connection is already in progress: wait for its confirmation.'))
                if self.cube_connections and not self.cubes_multi_confirmed:
                    # Preserve the manual single-cube switch, waiting for disconnect
                    # reports before allocating a slot to the new physical identity.
                    self.cube_connect_pending = (factory_id, obj['type_value'], now + self.CUBE_CONNECT_TIMEOUT_S)
                    for slot in tuple(self.cube_connections):
                        free_slot(c, slot)
                else:
                    self._request_cube_connection(c, factory_id, obj['type_value'], preferred_slot=1, now=now)
                self._event(_('Connection to a cube requested'))
            elif action == 'program_start':
                cube = None
                # Legacy API callers may still bind an unnumbered program to a slot.
                legacy_cube = data.get('object_id')
                if plan.cube_required and legacy_cube is not None and plan.cube_numbers == {None}:
                    if type(legacy_cube) is not int or legacy_cube not in self.cube_connections:
                        raise RobotError(_('Cube unavailable. Shake it, then run the sequence again.'))
                    cube = (legacy_cube, self.cube_connections[legacy_cube]['factory_id'])
                now = time.monotonic()
                search_face = plan.uses('search_face')
                if plan.uses('speech') and not self.media.speech_available():
                    raise RobotError(_('Install eSpeak NG or a Piper voice (Settings, Voice tab) for sequences that make Cozmo speak.'))
                problem = self._program_problem(now, plan, cube, camera_start=search_face,
                                                check_cube=bool(cube), starting=True)
                if problem:
                    self.program.refuse(plan, problem)
                    self._event(problem, level=Level.WARN)
                    raise RobotError(problem)
                if search_face:
                    if self.vision is None:
                        from .vision import FaceVision
                        self.vision = FaceVision(self._on_detection)
                    if not self.camera_enabled:
                        self._set_camera(c, True)
                self._stop_search(_('Programmed sequence'))
                self._stop_companion(_('Programmed sequence'))
                self.autonomy = False
                c.cancel_anim()
                self.motion.halt(c)
                self.drive_deadline = 0
                self.program.start(plan, time.monotonic(), cube)
                if plan.cube_required and cube is None:
                    self.cube_connect_pending = None
                    self._release_cube_reservations()
                    self.program.preparation = {'deadline': now + self.GAME_PREPARATION_S, 'lights': []}
                self._event(_('Sequence started: {name}', name=plan.name))
                self._program_tick(time.monotonic())
                if self.program.state == 'failed':
                    raise RobotError(self.program.reason)
            elif action == 'game_play':
                self._prepare_game(data.get('name'), time.monotonic(), data.get('level', 'auto'))
            elif action == 'game_start':
                if not self.game_preparation or self.game_preparation['state'] != 'ready' or _user:
                    self.game_preparation = None
                name = data.get('game', 'feu_vert')
                if name != 'feu_vert':
                    self._start_game(name, data.get('object_id'), time.monotonic())
                    return
                ident = data.get('object_id')
                if isinstance(ident, bool) or not isinstance(ident, int):
                    raise ValueError(_('Choose a connected cube.'))
                requested = data.get('level', 'auto')
                automatic = requested == 'auto'
                level = self.progress.snapshot()['level'] if automatic else requested
                if type(level) is not int or not 0 <= level <= 3:
                    raise ValueError(_('Choose a difficulty level from 0 to 3, or automatic.'))
                now = time.monotonic()
                problem = self._game_problem(now, object_id=ident)
                if problem:
                    raise RobotError(problem)
                self.game_people = self._people_present(now)
                self.game_shared = bool(self.game_people or self._face_in_view(now))
                self.game_had_input = False
                self._save_game_light(ident)
                self._stop_search(_('Green Light game'))
                self._stop_companion(_('Green Light game'))
                self.autonomy = False
                self.drive_deadline = 0
                c.cancel_anim()
                self.motion.halt(c)
                self.game_light_error = None
                if self.game_name != 'feu_vert':
                    self.game = CubeReactionGame()
                self.game_name = 'feu_vert'
                self.game_recorded = False
                self.game.start(ident, time.monotonic(), level=level, automatic=automatic)
                self._apply_game_light()
                if not self.game.active:
                    raise RobotError(self.game.reason)
                self._event(_('Green Light: game started'))
            elif action in ('cube_lights', 'cube_color'):
                object_id = data.get('object_id')
                if isinstance(object_id, bool) or not isinstance(object_id, int) or object_id not in self.cube_connections:
                    raise RobotError(_('Cube not connected.'))
                if self.cube_play is not None and object_id == self._target_cube_id():
                    raise RobotError(_("This cube is used by the companion's game: stop it before changing its colour."))
                from .cube_lights import COLORS
                if not isinstance(data.get('color'), str) or data['color'] not in COLORS:
                    raise ValueError(_('Unknown colour.'))
                self._cube_light(object_id, data['color'])
                name = self._cube_name(self.cube_connections[object_id]['type'])
                if name:
                    self.cube_colors[name] = data['color']
                    if self.memoire.is_open:
                        self.memoire.set_fact(name[-5:].lower(), 'couleur', data['color'],
                                              'observation', 'personne', 1.0)
                if self.lifecycle == 'awake':
                    self._companion_react('cube_colour', c, time.monotonic())
            elif action == 'cube_blink':
                object_id = data.get('object_id')
                if isinstance(object_id, bool) or not isinstance(object_id, int) or object_id not in self.cube_connections:
                    raise RobotError(_('Cube not connected.'))
                self._cube_blink(object_id, time.monotonic())
            elif action == 'animation':
                self._stop_search(_('Animation started'))
                self._stop_companion(_('Companion mode interrupted by an animation'))
                self.autonomy = False
                self.motion.halt(c)
                self.drive_deadline = 0
                c.enable_animations(True)
                self._require_motion(self.motion.play_clip('interface', c, clip))
                self.companion_resume_after = time.monotonic() + max(clip.keyframes, default=0) / 1000.0 + .3
            elif action == 'lights':
                from pycozmo import lights
                light = {'red': lights.red_light, 'green': lights.green_light,
                         'blue': lights.blue_light, 'white': lights.white_light,
                         'off': lights.off_light}.get(data.get('color'))
                if light is None:
                    raise ValueError(_('Unknown colour.'))
                c.set_all_backpack_lights(light)
            else:
                raise ValueError(_('Unknown command.'))
        if enrolling is not None:
            try:
                self._finish_enrollment(data['name'].strip(), *enrolling)
            finally:
                with self.lock:
                    self.enrolling = False
                    # No glance at the table right after: the person is still there.
                    self.cube_glance_next = max(self.cube_glance_next, time.monotonic() + self.CUBE_GLANCE_PERIOD)

    # --- Making acquaintance (B3) ---------------------------------------------
    # A few samples of the face, taken a little apart while Cozmo studies it (head nudged by ENROLL_NUDGE degrees
    # and brought back). All of them are needed: with fewer, nothing is recorded.
    ENROLL_SAMPLES = 3
    ENROLL_SPACING = .6
    ENROLL_SAMPLE_TIMEOUT = 4.0         # how long each sample waits for a face in view
    ENROLL_STUDY = 3.5
    ENROLL_NUDGE = 3.0
    ENROLL_INCOMPLETE = N_('I did not see your face well: look straight at me and start again.')

    def _start_study(self, c, now):
        """Hold the framing; in companion mode, Cozmo also looks attentively while it learns the face:
        (staged, brain generation, head angle in degrees to nudge around)."""
        staged = self.brain.enabled and self.lifecycle == 'awake'
        head = getattr(getattr(c, 'head_angle', None), 'radians', None)
        lowered_from = self.cube_glance_from if now < self.cube_glance_until else None
        self._halt_companion_motion(_('Learning a face'))
        self._stop_fw_dock(_('learning a face'))
        self.cube_glance_until = 0.0
        if staged:
            self.brain_generation += 1          # drops a reaction still being prepared
            c.cancel_anim()
            flags = self._edge_flags(c)
            if lowered_from is not None and not flags & (0x8 | 0x20 | 0x4000) and self._turn_safe(now):
                # Looking down for cubes: back to where the face was.
                self.motion.head('interface', c, lowered_from)
                head = lowered_from
            self.brain.studying(now)
            self._companion_react('acquaintance_study', c, now)
            self.companion_busy_until = max(self.companion_busy_until, now + self.ENROLL_STUDY)
        return staged, self.brain_generation, None if head is None else math.degrees(head)

    def _still_studying(self, generation):
        c = self.client
        return (c is not None and self.brain.enabled and self.brain_generation == generation
                and self.lifecycle == 'awake' and self.phase == 'connected')

    def _study_head(self, degrees, generation):
        """A small movement of the head around where it looks, as it would to see better; never near an edge
        nor while held. True when the command was sent."""
        now = time.monotonic()
        with self.lock:
            c = self.client
            if not self._still_studying(generation) or not self._turn_safe(now):
                return False
            flags = self._edge_flags(c)
            if flags & (0x8 | 0x20 | 0x4000):
                return False
            if isinstance(self.motion.head('interface', c, math.radians(min(44.0, max(-25.0, degrees)))), Refusal):
                return False
            self.last_auto_move = now
            return True

    def _check_enrollment(self, vision, connection_generation, face_generation):
        """Under the robot lock: the request may only write to the vision and connection it started on."""
        if (self.vision is not vision or self.connection_generation != connection_generation
                or self.face_registry_generation != face_generation or self.phase != 'connected'):
            raise RobotError(_('Face learning cancelled: the faces or the connection changed.'))

    def _study_samples(self, latest, vision, connection_generation, face_generation, staged, generation, origin):
        """Up to ENROLL_SAMPLES distinct images of a detected face, each waited for a bounded time."""
        crops, seen_at, away, nudging = [], None, False, staged and origin is not None
        deadline = time.monotonic() + self.ENROLL_SAMPLE_TIMEOUT
        try:
            while len(crops) < self.ENROLL_SAMPLES and time.monotonic() < deadline:
                with self.lock:
                    self._check_enrollment(vision, connection_generation, face_generation)
                face = latest(1.0)
                if face is None:
                    nudging = False             # face out of view: back to the start, no more movement
                    if away:
                        away = not self._study_head(origin, generation)
                elif seen_at is None or (face[1] > seen_at and face[1] - seen_at >= self.ENROLL_SPACING):
                    crops.append(face[0])
                    seen_at = face[1]
                    deadline = time.monotonic() + self.ENROLL_SAMPLE_TIMEOUT
                    if nudging and len(crops) < self.ENROLL_SAMPLES:
                        # One small step aside, then back.
                        target = origin if away else origin + self.ENROLL_NUDGE
                        if self._study_head(target, generation):
                            away = not away
                    continue
                time.sleep(.05)
        finally:
            if away:
                self._study_head(origin, generation)
        return crops

    def _finish_enrollment(self, name, vision, connection_generation, face_generation, staged, generation, origin):
        """Outside the robot lock: take the samples, then record the face, remember the person and show joy.
        An incomplete set of samples is refused: nothing is saved nor remembered."""
        crops, started = None, time.monotonic()
        latest = getattr(vision, 'latest_face', None)
        if callable(latest):                    # a vision without samples records its latest face itself
            crops = self._study_samples(latest, vision, connection_generation, face_generation, staged,
                                        generation, origin)
            if len(crops) < self.ENROLL_SAMPLES:
                with self.lock:
                    self._check_enrollment(vision, connection_generation, face_generation)
                    if staged and self._still_studying(generation):
                        self.brain.study_failed()
                    self._event(_('Face not learned: {name}', name=name))
                raise ValueError(i18n._(self.ENROLL_INCOMPLETE))
        # Let the study end before the joy (bounded: the study clip sets how long Cozmo is busy).
        end = started + self.ENROLL_STUDY + 1.0
        while staged and time.monotonic() < min(self.companion_busy_until, end):
            with self.lock:
                self._check_enrollment(vision, connection_generation, face_generation)
            time.sleep(.05)
        with self.lock:
            self._check_enrollment(vision, connection_generation, face_generation)
            try:
                if crops:
                    vision.enroll(name, crops)
                else:
                    vision.enroll(name)
            except ValueError:
                if staged and self._still_studying(generation):
                    self.brain.study_failed()
                raise
            # Making acquaintance (B3): a person Cozmo now knows, in its life journal too.
            person = self._person(name)
            if person and self.memoire.is_open:
                try:
                    self.memoire.record('personne_connue', subject=person)
                    self.memoire.add_milestone('personne', _('Got acquainted with {name}', name=name), subject=person)
                except (MemoryClosed, ValueError):
                    pass
            now = time.monotonic()
            if crops:
                self.people_seen[name] = now
            self._event(_('Face learned: {name}', name=name))
            if staged and self._still_studying(generation):
                self.brain.acquainted(now, name)
                self._companion_react('acquainted', self.client, now, {'nom': name})

    def select_voice(self, variant):
        """Choose the speech synthesis voice (usable without a connected robot) and remember it."""
        self.media.speech.parse(variant)                    # ValueError : voix inconnue
        if not self.media.voice_usable(variant):
            raise ValueError(_('This voice is not installed: download it in Settings.'))
        self.voice_variant = variant
        from .voice import save_choice
        save_choice(variant)

    def delete_voice(self, ident):
        """Delete a downloaded Piper voice; if it was the current voice, go back to eSpeak NG."""
        self.media.speech.remove(ident)
        if not self.media.voice_usable(self.voice_variant):
            from .voice import save_choice
            self.voice_variant = 'espeak:fr'
            save_choice(self.voice_variant)

    @staticmethod
    def _number(data, name, low, high):
        value = data.get(name)
        if isinstance(value, bool) or not isinstance(value, (float, int)) or not low <= value <= high or not math.isfinite(value):
            raise ValueError(_('{name} must be between {low} and {high}.', name=name, low=low, high=high))
        return value

    def _drive_deadline_tick(self, now):
        if self.drive_deadline and now >= self.drive_deadline:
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
                if self.phase == 'connected':
                    self._save_moods()
                    self._save_world()
                try:
                    if self.phase == 'connected':
                        self._needs_tick(time.monotonic())
                        self._life_tick()
                        self._intention_tick(time.monotonic())
                    self._edge_tick(time.monotonic())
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
                    if self.brain.enabled:
                        if self.companion_healthy_since is None:
                            self.companion_healthy_since = time.monotonic()
                        elif time.monotonic() - self.companion_healthy_since >= 30.0:
                            self.companion_errors = 0
                    else:
                        self.companion_healthy_since = None
                except Exception:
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
        self.event_journal.close()
