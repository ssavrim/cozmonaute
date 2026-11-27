"""Robot session and command boundary, independent of the web transport."""
import datetime
import io
import math
import os
import secrets
import threading
import time
from collections import deque
from .brain import CompanionBrain, Observation
from .edges import CliffRetreat, TableMemory
from .cube_game import CubeReactionGame
from .programs import ProgramRun, compile_program, MAX_SECONDS
from .firmware import describe_firmware
from .humeurs import Humeurs, LABELS as MOOD_LABELS, MOODS
from .memoire import Memoire, MemoryClosed
from .progress import LocalProgress
from .event_journal import EventJournal, Level
from .reactions import REACTIONS, battery_percent
from .monde import CUBES, CubeWorld
from .banc_cubes import BenchError, CubeBench
from .navigation import (NavigationRequest, NavigationRun, PoseSample, angle, charger_frame,
                         dock_reverse_command, plan_navigation, predock_goal, reason_message)


class RobotError(Exception):
    pass


def volts(value):
    return '{:.2f} V'.format(value).replace('.', ',')


def duration(seconds):
    return '{:.0f} s'.format(seconds) if seconds < 120 else '{:.0f} min'.format(seconds / 60)


SITUATION_LABELS = {
    'falling': 'chute', 'picked_up': 'soulevé', 'held': 'tenu dans les bras', 'put_down': 'reposé',
    'upside_down': 'à l’envers', 'on_back': 'sur le dos', 'on_face': 'sur le nez', 'on_left': 'sur le côté',
    'on_right': 'sur le côté', 'stuck_left': 'demande de l’aide', 'stuck_right': 'demande de l’aide',
    'stuck_over': 'demande de l’aide', 'placed_on_charger': 'posé sur le chargeur', 'cliff': 'bord',
    'poked': 'touché', 'cube': 'cube', 'cube_again': 'cube, encore', 'face': 'bonjour', 'motion': 'mouvement', 'battery_low': 'fatigue',
    'battery_critical': 'batterie très basse', 'bored': 'petite vie', 'idle_on_charger': 'repos sur le chargeur',
    'obstacle': 'obstacle', 'face_greet': 'coucou', 'face_track': 'je te regarde', 'face_play': 'on joue ?',
    'attention': 'appel', 'fun': 'petite danse', 'explore_look': 'coup d’œil',
    'too_close_scared': 'peur', 'too_close_wary': 'méfiance', 'too_close_annoyed': 'trop près',
    'cube_seen': 'un cube !', 'cube_ready': 'prêt', 'cube_pounce': 'coup de bras', 'cube_win': 'joie',
    'cube_sad': 'déception', 'cube_invite': 'tape le cube', 'cube_inspect': 'inspection', 'cube_lost': 'cube perdu',
    'first_face': 'premier visage', 'reunion': 'retrouvailles', 'reunion_known': 'retrouvailles',
    'face_known': 'bonjour par son prénom', 'face_known_play': 'on joue ?', 'face_known_replay': 'on rejoue ?',
    'face_known_calm': 'bonjour tranquille', 'stranger_shy': 'timide', 'acquaintance_study': 'étude du visage',
    'acquainted': 'enchanté',
}


class RobotSession:
    TELEMETRY_TIMEOUT = 3.0
    # Speaker volume sent at every connection: low by default (user request
    # 2026-11-12); the robot's own volume cannot be read back.
    DEFAULT_VOLUME_PERCENT = 25
    SEARCH_LIMIT = 45.0
    # Picked up, falling, on charger, charging, cliff detected.
    SEARCH_UNSAFE_FLAGS = 0x8 | 0x20 | 0x1000 | 0x2000 | 0x4000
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
        self.face_time = 0.0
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
        self.search_next_head = 0.0
        self.search_next_wheels = 0.0
        self.search_step = 0
        self.search_head_step = 0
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
        self.progress = progress if progress is not None else LocalProgress()
        # The robot's own memory (docs/specs/memoire.md): RAM only unless the app gives a folder.
        self.memoire = memoire if memoire is not None else Memoire()
        # Its life (docs/use_cases/a-naissance-quotidien.md), read from the memory when it opens.
        self.memory_opening = False         # the memory of this connection is being opened and read
        self.life = None                    # {'naissance_a', 'nom'}, None until the memory was read
        self.newborn = False                # no birth in the memory: companion mode starts with the birth
        self.birth_sequence = None          # chosen once for this pending birth; kept through Stop/disconnection
        self.birth_sequence_robot = None    # a different robot must get its own choice
        self.pending_birth_sequences = {}   # robot serial -> story, until its birth completes or is erased
        self.first_face_pending = False     # born, and no face seen yet
        self.reunion = None                 # {'days', 'people', 'slow_wake'}: a long absence, until a face is met
        self.lifecycle_variant = None       # what the current wake plays: 'wake', 'reunion' or 'birth'
        # Character moods (docs/specs/etats-personnage.md), saved in the memory.
        self.humeurs = Humeurs()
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
        self.navigation_worker = None
        self.pose_reference = secrets.token_hex(16)
        self._last_pose_origin = None
        self._pose_was_unsafe = False
        self.cube_diagnostics = deque(maxlen=12)
        self.bench = CubeBench()          # measurement bench of the cube signals, idle unless a trial runs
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
        self.companion_wanted = False
        self._trigger_library = None
        from .reactions import TapDetector
        self.tap_detector = TapDetector()
        self.brain_generation = 0
        # Provisional, adjustable threshold; not a battery percentage.
        self.low_battery_voltage = 3.5
        self.closed = threading.Event()
        self.watchdog = threading.Thread(target=self._watchdog, daemon=True)
        self.watchdog.start()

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
                    raise RobotError('Une autre adresse est déjà utilisée. Déconnecte Cozmo avant de changer de robot.')
                return  # Repeated requests must not create a second client or fail a successful connection.
        if lost:
            # Close the obsolete transport before starting another one. Keep the
            # watchdog/stop lock free during the transport's shutdown.
            self._disconnect_now()
        with self.lock:
            if self.phase == 'error':
                if self.client is not None:
                    raise RobotError('La tentative précédente se termine. Réessaie dans un instant.')
                self.phase = 'disconnected'
            if self.phase != 'disconnected':
                raise RobotError('Déconnexion en cours. Attends sa fin avant de reconnecter Cozmo.')
            self.connection_generation += 1
            generation = self.connection_generation
            self.connection_ip = ip
            self.pose_reference = secrets.token_hex(16)
            self._last_pose_origin = None
            self._pose_was_unsafe = False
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
            client.add_handler(protocol_encoder.ObjectPowerLevel, self._on_cube_power)
            client.add_handler(protocol_encoder.ObjectStoppedMoving, self._on_cube_radio_fact)
            client.add_handler(protocol_encoder.ObjectUpAxisChanged, self._on_cube_radio_fact)
            for name in self.BENCH_SIGNALS:
                if hasattr(protocol_encoder, name):
                    client.add_handler(getattr(protocol_encoder, name), self._on_bench_signal)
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
                client.conn.send(protocol_encoder.EnableStopOnCliff(enable=True))
                try:
                    client.set_volume((self.DEFAULT_VOLUME_PERCENT * 65535 + 50) // 100)
                    self.volume_percent = self.DEFAULT_VOLUME_PERCENT
                except Exception:
                    self.volume_percent = None
                self.phase = 'connected'
                # The first RobotState establishes the charger baseline.
                self.charger_present = self.charger_candidate = None
                self._event('Connexion établie ; protection de bord demandée')
                self.saved_cubes, self.saved_cubes_state = {}, 'reading'
                threading.Thread(target=self._read_saved_cubes, args=(client,), daemon=True).start()
                self.memory_opening = True
                threading.Thread(target=self._open_memory, args=(client, generation), daemon=True).start()
                if client.robot_status & (0x8 | 0x20):
                    self.pending_wake_after_put_down = True
                    self._event('Réveil en attente : robot soulevé')
                else:
                    self._start_lifecycle('wake', client)
        except Exception as exc:
            with self.lock:
                if self.client is client and self.connection_generation == generation:
                    if type(exc).__name__ == 'ConnectionTimeout':
                        self.error = 'Le robot ne répond pas. Vérifie son alimentation et son réseau Wi-Fi, puis réessaie.'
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
            with self.lock:
                if self.connection_generation == generation:
                    self.memory_opening = False

    def _read_memory(self, client, generation):
        """Open this robot's memory outside the robot lock; a robot without a serial keeps none."""
        serial = getattr(client, 'serial_number', None)
        if type(serial) is not int or not 0 < serial < 2**32:
            return
        try:
            token = self.memoire.open(serial)
        except Exception as exc:
            self._event('Mémoire indisponible : {}'.format(type(exc).__name__))
            return
        try:
            states = self.memoire.load_states()
            places = {name: fact['valeur'] for name in CUBES for fact in self.memoire.facts(name[-5:].lower())
                      if fact['predicat'] == 'dernier_endroit'}
            life = self.memoire.life() or {}
            milestones = {m['type'] for m in self.memoire.milestones()}
            people = set(self.memoire.people())
        except MemoryClosed:
            states, places, life, milestones, people = None, {}, None, set(), set()
        with self.lock:
            current = self.client is client and self.connection_generation == generation
            if current and states is not None:
                self.humeurs.restore(states)
                self.mood_saved_at = time.monotonic()
            if current:
                self._restore_world(places)
            if current and life is not None:
                self.birth_sequence_robot = serial
                self.birth_sequence = self.pending_birth_sequences.get(serial)
                self._restore_life(life, milestones, people)
        if not current:
            self.memoire.close(wait=False, token=token)

    # --- Its life: birth, reunions, name (docs/use_cases/a-naissance-quotidien.md) ---

    # VIE-10: after more than two days without a connection, the wake is slower and the first face a reunion.
    REUNION_AFTER = 2 * 86400.0
    # How long a wake waits for the memory of the connection before it plays the ordinary wake.
    MEMORY_WAIT = 3.0
    # The longest transition (the birth) and the cap on the others.
    LIFECYCLE_MAX = {'birth': 24.0}
    LIFECYCLE_DEFAULT_MAX = 10.0
    NAME_MAX = 24

    def _restore_life(self, life, milestones, people):
        born = bool(life.get('naissance_a'))
        self.life = {'naissance_a': life.get('naissance_a'), 'nom': life.get('nom')}
        self.newborn = not born
        self.first_face_pending = born and 'premier_visage' not in milestones
        last = self.memoire.last_activity
        away = self.memoire.clock() - last if born and last is not None else 0.0
        if away >= self.REUNION_AFTER and not self.first_face_pending:
            self.reunion = {'days': away / 86400, 'people': people, 'slow_wake': False}
            self._event('Retrouvailles : {} jours sans se voir'.format(int(away // 86400)))
        elif self.newborn:
            self._event('Mémoire neuve : le mode compagnon commencera par la naissance de Cozmo')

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
        self.newborn = False
        self.first_face_pending = True
        born = iso(self.memoire.clock())
        self.life = dict(self.life or {'nom': None}, naissance_a=born)
        try:
            self.memoire.set_life(naissance_a=born)
            self.memoire.record('naissance', data={'sequence': self.birth_sequence})
            self.memoire.add_milestone('naissance', 'Premier éveil')
        except MemoryClosed:
            pass
        self._event('Cozmo est né : donne-lui un nom et fais connaissance')
        self.pending_birth_sequences.pop(self.birth_sequence_robot, None)

    def _life_met(self, situation):
        """A life reaction is played: the first face of its life, or a reunion."""
        name = self.face_name if time.monotonic() - self.face_time < 2 else None
        subject = self._person(name)
        if situation == 'first_face':
            self.first_face_pending = False
            try:
                self.memoire.add_milestone('premier_visage', 'Premier visage' + (' : ' + name if subject else ''),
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
            raise ValueError('Nom invalide.')
        name = ' '.join(name.split()) if name else ''
        if len(name) > self.NAME_MAX or not all(ch.isprintable() for ch in name):
            raise ValueError('Un nom de 1 à {} caractères.'.format(self.NAME_MAX))
        m = self.memoire
        if not m.is_open:
            raise ValueError('Connecte Cozmo pour lui donner un nom : chaque robot a le sien.')
        try:
            m.set_life(nom=name or None)
            m.flush()
        except MemoryClosed as exc:
            raise ValueError('Mémoire fermée : reconnecte Cozmo.') from exc
        with self.lock:
            self.life = dict(self.life or {'naissance_a': None}, nom=name or None)
        self._event('Cozmo s’appelle maintenant ' + name if name else 'Cozmo n’a plus de nom')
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
                self._event(f'Cubes enregistrés dans le robot : {len(saved)}')
            elif state == 'failed':
                self._event('Cubes enregistrés illisibles ; choix automatique ordinaire',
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
        self._event('Position du chargeur gardée après la reconnexion')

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
                pose = self._navigation_pose()
                unsafe_pose = bool(client.robot_status & (0x8 | 0x20))
                if ((pose and self._last_pose_origin is not None and pose.origin_id != self._last_pose_origin)
                        or unsafe_pose and not self._pose_was_unsafe):
                    self.pose_reference = secrets.token_hex(16)
                    self.world.frame_lost()
                self._last_pose_origin = pose.origin_id if pose else self._last_pose_origin
                self._pose_was_unsafe = unsafe_pose
                self._restore_carried_home(pose, unsafe_pose)
                home = None if unsafe_pose else self._valid_home()
                if home is not None:
                    self.world.charger(home, pose.origin_id)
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
                        self._cancel_lifecycle('Transition interrompue : robot soulevé')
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
                    self._event('Retour rapide pour batterie faible : je charge plus longtemps cette fois')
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
        self._event('Chargeur quitté après {} sur le chargeur ({})'.format(
            duration(stay), 'charge terminée' if finished else 'encore en charge' if self.departure['seen']
            else 'aucune charge signalée'))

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
                self._event('Batterie {:.0f} s après la descente du chargeur : {} (tension filtrée)'.format(
                    after, volts(voltage)))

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
            self._event('Batterie faible {} après la descente du chargeur : la prochaine charge sera plus '
                        'longue'.format(duration(off)))

    def _return_data(self, now):
        """What the memory keeps of a return to the charger: the stay and the departure before it (diagnostics)."""
        d = self.departure
        if d is None:
            return None
        data = {'hors_chargeur_s': round(now - d['at']), 'charge_precedente_s': round(d['stay_s']),
                'charge_terminee': d['finished'], 'charge_longue': d['weak'],
                **{key: value for key, value in d['voltages'].items() if value is not None}}
        low = d['low_return']
        data['batterie_faible'] = low is not None
        if low is not None and low['voltage'] is not None:
            data['tension_retour_v'] = round(low['voltage'], 3)
        return data

    def _event(self, message, *, category='console', level=Level.EVENT):
        self.event_journal.emit(category, level, message)

    MOOD_SAVE_PERIOD = 60.0
    # Companion reactions that are also mood events (each played once per occurrence by brain.py).
    REACTION_MOODS = {'picked_up': 'souleve', 'falling': 'souleve', 'upside_down': 'retourne', 'on_back': 'retourne',
                      'on_face': 'retourne', 'on_left': 'retourne', 'on_right': 'retourne',
                      'cube': 'cube_manipule', 'cube_again': 'cube_manipule', 'cube_win': 'jeu_gagne', 'cube_sad': 'jeu_perdu'}
    MOOD_FACE_AGAIN = 600.0             # a face after 10 min without any: sociability rises
    MOOD_FACE_GAP = 5.0                 # shorter absences do not end a presence
    MOOD_LONG_PRESENCE = 180.0          # a presence this long: sociability is satisfied

    def _mood_event(self, event, data=None):
        """Apply a mood event (humeurs.EVENTS) and note its effect in the journal; `data` goes with its memory."""
        if event in self.MOOD_MEMORIES:
            self._remember(self.MOOD_MEMORIES[event], data=data)
        changes = self.humeurs.apply(event)
        if changes:
            self._event('Humeur : ' + ', '.join('{} {:+.2f}'.format(MOOD_LABELS[name], delta)
                                                for name, delta in changes.items()), level=Level.INFO)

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

    def _remember(self, kind, subject=None, data=None):
        if self.memoire.is_open:
            try:
                self.memoire.record(kind, subject=subject, data=data)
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
    GAME_LABELS = {'feu_vert': 'Feu vert'}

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
        return view

    def memory_erase(self, data):
        """Erase everything, one person or what is older than a date (settings, with confirmation)."""
        scope = data.get('portee')
        m = self.memoire
        if not m.is_open:
            raise ValueError('Connecte Cozmo pour effacer sa mémoire.')
        subject = before = None
        if scope == 'personne':
            subject = data.get('sujet')
            if subject not in m.people():
                raise ValueError('Personne inconnue de la mémoire.')
        elif scope == 'avant':
            try:
                day = datetime.date.fromisoformat(str(data.get('avant')))
            except ValueError as exc:
                raise ValueError('Date invalide.') from exc
            before = datetime.datetime.combine(day, datetime.time()).timestamp()
        elif scope != 'tout':
            raise ValueError('Portée inconnue.')
        if scope == 'tout':
            with self.lock:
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
            raise ValueError('Mémoire fermée : reconnecte Cozmo.') from exc
        with self.lock:
            if self.presence is not None:
                self.presence['familiar'] = {}        # what is left is read again at the next visit
        if scope == 'tout':
            # Nothing of the erased life may be written back from RAM.
            with self.lock:
                self.humeurs.reset()
                self._reset_world()
                self.presence = None
                # Born again at the next connection (I3), not in the middle of this one.
                self.life = {'naissance_a': None, 'nom': None}
                self.newborn = self.first_face_pending = False
                self.reunion = None
            self._event('Mémoire effacée : Cozmo repartira de sa naissance')
        else:
            self._event('Mémoire : ' + ('souvenirs d’une personne effacés' if scope == 'personne'
                                        else 'souvenirs d’avant le ' + day.strftime('%d/%m/%Y') + ' effacés'))
        return self.memory_view()

    def memory_share(self, data):
        from .memoire import set_names_shared
        shared = data.get('noms')
        if type(shared) is not bool:
            raise ValueError('Réglage invalide.')
        if self.memoire.root is None:
            raise ValueError('Cette mémoire ne garde rien sur le disque.')
        set_names_shared(shared, self.memoire.root)
        return self.memory_view()

    def _save_moods(self, now=None, force=False):
        now = time.monotonic() if now is None else now
        if not force and now - self.mood_saved_at < self.MOOD_SAVE_PERIOD:
            return
        self.mood_saved_at = now
        if self.memoire.is_open:
            try:
                self.memoire.save_states(self.humeurs.saved())
            except MemoryClosed:
                pass

    # --- What Cozmo knows about its cubes (monde.py) ------------------------

    WORLD_SAVE_PERIOD = 5.0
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
        self._event('Cube déplacé hors de ma vue : ' + self.world.where(name, now)['phrase'])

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
                c.stop_all_motors()
            except Exception:
                self.navigation.reason += ': stop_not_confirmed'
        self._event(reason_message(self.navigation.reason))
        return True

    def _start_navigation(self, data, keep_companion=False):
        request = NavigationRequest.parse(data)
        with self.lock:
            if self.program.active or self.game.active:
                raise RobotError('Arrêtez la séquence ou la partie avant la navigation.')
            if self.navigation_worker and self.navigation_worker.is_alive():
                raise RobotError('La planification précédente se termine. Réessayez ensuite.')
            now = time.monotonic()
            if request.session_reference != self.pose_reference:
                raise RobotError('Relisez la référence de pose avant de déclarer ce trajet.')
            problem = self._navigation_problem(now)
            if problem:
                raise RobotError(reason_message(problem))
            pose = self._navigation_pose()
            if pose.origin_id != request.origin_id:
                raise RobotError('Le référentiel de la carte ne correspond plus au robot.')
            if not request.floor.point_clear(pose.point):
                raise RobotError('La pose de départ rencontre une limite de la carte déclarée.')
            self._stop_navigation('new_navigation')
            self._stop_search('Navigation demandée')
            if not keep_companion:
                self._stop_companion('Navigation demandée')
            self.autonomy = False
            c = self.client
            c.cancel_anim()
            c.stop_all_motors()
            self.drive_deadline = 0
            self.navigation_generation += 1
            generation = self.navigation_generation
            self.navigation_client = c
            self.navigation.prepare(request, pose, now, generation)
            worker = threading.Thread(target=self._plan_navigation,
                                      args=(request, pose, c, generation), daemon=True)
            self.navigation_worker = worker
            try:
                worker.start()
            except RuntimeError:
                self._stop_navigation('planner_start_failed', failed=True)
                raise
            self._event('Calcul du trajet sur la carte déclarée.')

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
                self._event('Trajet calculé sur la carte déclarée.')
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
                c.stop_all_motors()
            except Exception:
                self.navigation.reason += ': stop_not_confirmed'
                self.navigation.state = 'failed'
            self._event(reason_message(self.navigation.reason))
            return
        try:
            c.drive_wheels(*command)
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
        self._stop_navigation('lifecycle_changed')
        self._stop_program('Transition de réveil ou sommeil.')
        self._stop_game('Transition de réveil ou sommeil.')
        if self.lifecycle in ('waking', 'sleeping'):
            try:
                client.cancel_anim()
            except Exception:
                pass
        self.lifecycle_generation += 1
        generation = self.lifecycle_generation
        self.lifecycle = 'waking' if kind == 'wake' else 'sleeping'
        self._event('Réveil de Cozmo' if kind == 'wake' else 'Cozmo s’endort')
        worker = threading.Thread(target=self._run_lifecycle,
                                  args=(kind, client, generation, disconnect_after), daemon=True)
        self.lifecycle_worker = worker
        worker.start()

    def _run_lifecycle(self, kind, client, generation, disconnect_after):
        variant = clip_kind = kind
        try:
            start = time.monotonic()
            deadline, memory_deadline = start + 3.0, start + self.MEMORY_WAIT
            while True:
                with self.lock:
                    if self.client is not client or self.lifecycle_generation != generation:
                        return
                    fresh = self.state_at is not None and time.monotonic() - self.state_at < self.TELEMETRY_TIMEOUT
                    # A wake waits (briefly) for the memory: it decides between birth, reunion and wake.
                    reading = kind == 'wake' and self.memory_opening and time.monotonic() < memory_deadline
                    if fresh and not reading:
                        if kind == 'wake':
                            variant = self._wake_variant()
                            if variant == 'birth':
                                from .sequences import BIRTH_VARIANTS
                                self._event('Naissance : ' + BIRTH_VARIANTS[self.birth_sequence][1])
                            elif variant == 'reunion':
                                self._event('Réveil lent après une longue absence')
                        clip_kind = 'birth:' + self.birth_sequence if variant == 'birth' else variant
                        self.lifecycle_variant = variant
                        break
                    if not fresh and (client.conn.state != client.conn.CONNECTED or time.monotonic() >= deadline):
                        raise RobotError('Télémétrie indisponible pendant la transition.')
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
                    raise RobotError('Liaison perdue pendant la transition.')
                client.stop_all_motors()
                client.enable_animations(True)
                client.enable_procedural_face(False)
                client.play_anim_ppclip(clip)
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
                        raise RobotError('Liaison perdue pendant la transition.')
            with self.lock:
                if self.client is not client or self.lifecycle_generation != generation:
                    return
                if kind == 'wake':
                    client.enable_procedural_face(True)
                    self.lifecycle = 'awake'
                    if variant == 'birth':
                        self._record_birth()
                    else:
                        self._event('Cozmo est réveillé')
                else:
                    self.lifecycle = 'asleep'
                    self._event('Cozmo dort')
        except Exception as exc:
            with self.lock:
                if self.client is not client or self.lifecycle_generation != generation:
                    return
                self._event('Transition indisponible : ' + (str(exc) or type(exc).__name__))
                if kind == 'wake':
                    try:
                        client.enable_procedural_face(True)
                    except Exception:
                        pass
                    self.lifecycle = 'awake'
                else:
                    self.lifecycle = 'asleep'
        finally:
            if disconnect_after:
                with self.lock:
                    still_current = self.client is client and self.lifecycle_generation == generation
                if still_current:
                    self._disconnect_now()

    def _start_charger_exit(self, c, now):
        if not c.robot_status & 0x1000:
            raise RobotError('Cozmo n’est pas sur son chargeur.')
        if c.robot_status & (0x8 | 0x20):
            raise RobotError('Reposez Cozmo sur son chargeur avant de le faire descendre.')
        pose = self._navigation_pose()
        if pose is None:
            raise RobotError('Position du robot indisponible.')
        from pycozmo.protocol_encoder import EnableStopOnCliff
        self._stop_search('Descente du chargeur')
        self._stop_companion('Descente du chargeur', keep_wanted=True)
        self.autonomy = False
        c.stop_all_motors()
        c.conn.send(EnableStopOnCliff(enable=False))
        self.charger_exit = {'client': c, 'started': now, 'x': pose.x_mm, 'y': pose.y_mm,
                             'origin': pose.origin_id, 'off_at_mm': None, 'distance_mm': 0.0}
        self.charger_exit_result = {'state': 'running', 'reason': None, 'distance_mm': 0.0}
        self._event('Descente du chargeur ; protection de bord suspendue')
        c.drive_wheels(self.CHARGER_EXIT_SPEED, self.CHARGER_EXIT_SPEED)
        self.drive_deadline = now + 0.6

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
            c.stop_all_motors()
        finally:
            try:
                from pycozmo.protocol_encoder import EnableStopOnCliff
                c.conn.send(EnableStopOnCliff(enable=True))
            except Exception:
                self._event('Protection de bord non rétablie : reconnectez le robot', level=Level.WARN)
                return
        if state == 'completed':
            # A deliberate exit is not a wake trigger: commit the charger change now.
            self.charger_present = self.charger_candidate = False
            self.pending_wake_after_put_down = False
        self._event(f'Descente du chargeur : {reason} ({run["distance_mm"]:.0f} mm) ; protection de bord rétablie')

    def _charger_exit_tick(self, now):
        run = self.charger_exit
        if run is None:
            return
        c = self.client
        if c is not run['client'] or self.phase != 'connected' or c.conn.state != c.conn.CONNECTED:
            self._finish_charger_exit('failed', 'Liaison perdue')
            return
        # Cliff protection is off while leaving the charger: stay strict.
        if self.state_at is None or now - self.state_at > 0.5:
            self._finish_charger_exit('failed', 'Télémétrie trop ancienne')
            return
        if c.robot_status & (0x8 | 0x20):
            self._finish_charger_exit('failed', 'Robot soulevé ou en chute')
            return
        pose = self._navigation_pose()
        if pose is None or pose.origin_id != run['origin']:
            self._finish_charger_exit('failed', 'Repère de position changé')
            return
        run['distance_mm'] = math.hypot(pose.x_mm - run['x'], pose.y_mm - run['y'])
        on_charger = bool(c.robot_status & 0x1000)
        if not on_charger and run['off_at_mm'] is None:
            run['off_at_mm'] = run['distance_mm']
        if run['off_at_mm'] is not None and run['distance_mm'] >= min(
                self.CHARGER_EXIT_MAX_MM, run['off_at_mm'] + self.CHARGER_EXIT_EXTRA_MM):
            self._finish_charger_exit('completed', 'Chargeur quitté')
        elif on_charger and run['distance_mm'] >= self.CHARGER_EXIT_CONTACT_MM:
            self._finish_charger_exit('failed', 'Toujours sur le chargeur')
        elif run['distance_mm'] >= self.CHARGER_EXIT_MAX_MM:
            self._finish_charger_exit('failed', 'Distance maximale atteinte')
        elif now - run['started'] > self.CHARGER_EXIT_TIMEOUT:
            self._finish_charger_exit('failed', 'Délai dépassé')
        else:
            c.drive_wheels(self.CHARGER_EXIT_SPEED, self.CHARGER_EXIT_SPEED)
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

    def _go_home(self, c, now, keep_companion=False, visual=False):
        """Back to the charger: by odometry when it was left without being lifted
        (the app also trusts the remembered pose), otherwise find it by sight and mount."""
        if not visual and self._valid_home() is not None and self.charger_home_source == 'odometry':
            self._start_docking(c, now, keep_companion=keep_companion)
        else:
            self._start_charger_search(c, now, keep_companion=keep_companion)

    def _start_charger_search(self, c, now, keep_companion=False):
        if c.robot_status & 0x1000:
            raise RobotError('Cozmo est déjà sur son chargeur.')
        if c.robot_status & (0x8 | 0x20):
            raise RobotError('Pose Cozmo à plat avant de chercher le chargeur.')
        if self._marker_catalog_loaded() is None:
            raise RobotError('Catalogue de marqueurs indisponible : lancez la console avec --resources.')
        pose = self._navigation_pose()
        if pose is None:
            raise RobotError('Position du robot indisponible.')
        if not keep_companion:
            self._stop_companion('Recherche du chargeur')
        self._stop_search('Recherche du chargeur')
        self.autonomy = False
        c.stop_all_motors()
        c.cancel_anim()
        c.set_head_angle(math.radians(-5))
        # A raised lift hides the top of the image (seen 2026-11-13 after a reaction).
        c.set_lift_height(32)
        c.enable_camera(True)
        self.camera_enabled = True
        self.charger_search = {'client': c, 'origin': pose.origin_id, 'phase': 'settle', 'step': 0,
                               'step_heading': pose.heading_rad, 'step_started': now, 'settle_until': now + 1.2,
                               'looks': 0, 'sightings': [], 'worker': None, 'keep_companion': keep_companion}
        self.charger_search_result = {'state': 'running', 'reason': None, 'sightings': 0}
        self._event('Recherche du chargeur')

    def _finish_charger_search(self, state, reason):
        run = self.charger_search
        if run is None:
            return
        self.charger_search = None
        self.drive_deadline = 0
        self.charger_search_result = {'state': state, 'reason': reason, 'sightings': len(run['sightings'])}
        try:
            run['client'].stop_all_motors()
        except Exception:
            pass
        self._event('Recherche du chargeur : ' + reason)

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
            self._finish_charger_search('failed', 'Liaison perdue')
            return
        if self.state_at is None or now - self.state_at > self.MOTION_TELEMETRY_MAX_AGE:
            self._finish_charger_search('failed', 'Télémétrie trop ancienne')
            return
        if c.robot_status & (0x8 | 0x20):
            self._finish_charger_search('failed', 'Robot soulevé')
            return
        if c.robot_status & 0x1000 and run['phase'] not in ('backup', 'seat', 'seated'):
            self._finish_charger_search('completed', 'Cozmo est sur son chargeur')
            return
        pose = self._navigation_pose()
        if pose is None or pose.origin_id != run['origin']:
            self._finish_charger_search('failed', 'Repère de position changé')
            return
        self.charger_search_result['sightings'] = len(run['sightings'])
        if run['phase'] == 'turn':
            turned = abs(angle(pose.heading_rad - run['step_heading']))
            if turned >= self.SEARCH_STEP_RAD:
                c.drive_wheels(0, 0)
                self.drive_deadline = 0
                run.update(phase='settle', settle_until=now + self.SEARCH_SETTLE_S, looks=0)
            elif now - run['step_started'] > 6.0:
                self._finish_charger_search('failed', 'Rotation bloquée')
            else:
                c.drive_wheels(-self.SEARCH_TURN_MMPS, self.SEARCH_TURN_MMPS)
                self.drive_deadline = now + 0.6
        elif run['phase'] == 'settle' and now >= run['settle_until']:
            run.update(phase='look', look_after=now, last_found=0)
            run['worker'] = threading.Thread(target=self._look_for_charger, args=(run, c, self.brain_generation),
                                             daemon=True)
            run['worker'].start()
        elif run['phase'] == 'center':
            error = angle(run['target_heading'] - pose.heading_rad)
            if abs(error) <= .05 or now - run['step_started'] > 5.0:
                c.drive_wheels(0, 0)
                self.drive_deadline = 0
                run.update(phase='settle', settle_until=now + self.SEARCH_SETTLE_S)
            else:
                speed = math.copysign(max(10.0, min(self.SEARCH_TURN_MMPS, 60 * abs(error))), error)
                c.drive_wheels(-speed, speed)
                self.drive_deadline = now + 0.6
        elif run['phase'] == 'approach':
            travelled = math.hypot(pose.x_mm - run['approach_from'][0], pose.y_mm - run['approach_from'][1])
            if travelled >= run['approach_mm'] or now - run['step_started'] > 8.0 or c.robot_status & 0x4000:
                c.drive_wheels(0, 0)
                self.drive_deadline = 0
                run.update(phase='settle', settle_until=now + self.SEARCH_SETTLE_S)
            else:
                c.drive_wheels(25.0, 25.0)
                self.drive_deadline = now + 0.6
        elif run['phase'] in ('mount_nav', 'turn_away'):
            if self.navigation.state == 'completed':
                if run['phase'] == 'turn_away' and run.get('after_turn') == 'look':
                    self._mount_look_again(run, now)
                elif run['phase'] == 'turn_away':
                    # The app raises the lift to 45 mm here; on this robot the treads then
                    # slipped at the charger edge, while with the lift down it climbed on
                    # (2026-11-13). Keep it down.
                    c.set_lift_height(self.MOUNT_LIFT_MM)
                    run.update(phase='lift', settle_until=now + .8)
                else:
                    self._mount_look_again(run, now)
            elif not self.navigation.active:
                self._mount_failed(run, c, now, 'Trajet vers le chargeur bloqué')
        elif run['phase'] == 'lift' and now >= run['settle_until']:
            run.update(phase='backup', backup_from=(pose.x_mm, pose.y_mm), step_started=now)
        elif run['phase'] == 'seat':
            # First contact happens at the platform edge and flickers: push on a little.
            if now - run['seat_started'] >= self.MOUNT_SEAT_S:
                c.drive_wheels(0, 0)
                self.drive_deadline = 0
                run.update(phase='seated', settle_until=now + self.MOUNT_SEATED_S)
            else:
                c.drive_wheels(-self.MOUNT_BACKUP_MMPS, -self.MOUNT_BACKUP_MMPS)
                self.drive_deadline = now + 0.6
        elif run['phase'] == 'seated' and now >= run['settle_until']:
            if c.robot_status & 0x1000:
                self._finish_charger_search('completed', 'Cozmo est sur son chargeur')
            else:
                self._mount_failed(run, c, now, 'Contact du chargeur perdu')
        elif run['phase'] == 'backup' and c.robot_status & 0x1000:
            run.update(phase='seat', seat_started=now)
        elif run['phase'] == 'backup':
            travelled = math.hypot(pose.x_mm - run['backup_from'][0], pose.y_mm - run['backup_from'][1])
            pitch = getattr(getattr(c, 'pose_pitch', None), 'radians', 0.0) or 0.0
            if pitch < self.MOUNT_PITCH_LIMIT_RAD:
                self._mount_failed(run, c, now, 'Cozmo penche en reculant')
            elif travelled > run['backup_mm'] or now - run['step_started'] > run['backup_mm'] / self.MOUNT_BACKUP_MMPS + 6:
                self._mount_failed(run, c, now, 'Chargeur non atteint en reculant')
            else:
                # Back up converging onto the charger axis (the controller of the odometry
                # return): a straight backup that arrives a few degrees off catches the ramp
                # edge and stalls there (seen by the user 2026-11-13).
                c.drive_wheels(*dock_reverse_command(pose, run['dock']))
                self.drive_deadline = now + 0.6
        elif run['phase'] in ('retry_drive', 'relocate'):
            travelled = math.hypot(pose.x_mm - run['drive_from'][0], pose.y_mm - run['drive_from'][1])
            if travelled >= run['drive_mm'] or now - run['step_started'] > 8.0 or c.robot_status & 0x4000:
                c.drive_wheels(0, 0)
                self.drive_deadline = 0
                if run['phase'] == 'retry_drive':
                    # The backup left the robot facing away from the charger: face the
                    # marker again before looking.
                    c.set_lift_height(32)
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
                c.drive_wheels(self.MOUNT_DRIVE_MMPS, self.MOUNT_DRIVE_MMPS)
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
                # Rough estimate, possibly from far or obliquely: go in front of it, then
                # align from closer and closer views before backing on (like the app).
                self._event('Chargeur repéré vers (%.0f, %.0f) mm, %.0f° : approche'
                            % (dock[0], dock[1], math.degrees(dock[2])))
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
                elif distance > 300 and not run.get('approached'):
                    run.update(phase='approach', approach_from=(pose.x_mm, pose.y_mm),
                               approach_mm=min(150.0, distance - 260), step_started=now, approached=True)
                else:
                    run.update(phase='settle', settle_until=now + 0.3)
            elif run['looks'] < 1:
                run.update(phase='settle', settle_until=now + 0.3)
            elif run['sightings']:
                self._finish_charger_search('failed', 'Chargeur entrevu mais pas confirmé')
            elif run['step'] + 1 >= self.SEARCH_MAX_STEPS:
                if run.get('relocations', 0) < self.SEARCH_MAX_RELOCATIONS:
                    # Nothing in a full turn (hidden, or seen too obliquely): move and look again.
                    self._event('Chargeur introuvable ici : déplacement puis nouveau tour')
                    run.update(phase='relocate', relocations=run.get('relocations', 0) + 1,
                               drive_from=(pose.x_mm, pose.y_mm), drive_mm=self.SEARCH_RELOCATE_MM, step_started=now)
                else:
                    self._finish_charger_search('failed', 'Chargeur introuvable autour de Cozmo')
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
            self._mount_failed(run, c, now, 'Approche impossible : ' + str(exc))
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
                self._mount_failed(run, c, now, 'Marqueur du chargeur perdu de vue')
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
            self._event('Chargeur localisé à (%.0f, %.0f) mm, %.0f° : marche arrière'
                        % (dock[0], dock[1], math.degrees(dock[2])))
            away = math.atan2(pose.y_mm - dock[1], pose.x_mm - dock[0])
            run.update(backup_heading=away,
                       backup_mm=math.hypot(pose.x_mm - dock[0], pose.y_mm - dock[1]) + self.MOUNT_BACKUP_EXTRA_MM)
            self._mount_turn(run, c, now, away)
            return
        run['align_steps'] = run.get('align_steps', 0) + 1
        if run['align_steps'] > self.MOUNT_MAX_ALIGN_STEPS:
            self._mount_failed(run, c, now, 'Alignement sur le chargeur impossible')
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
            self._mount_failed(run, c, now, 'Demi-tour impossible : ' + str(exc))
            return
        run.update(phase='turn_away', step_started=now, after_turn=then)

    def _mount_failed(self, run, c, now, reason):
        c.drive_wheels(0, 0)
        self.drive_deadline = 0
        retries = run.get('mount_retries', 0)
        if retries >= self.MOUNT_MAX_RETRIES:
            self._finish_charger_search('failed', reason)
            return
        self._event(reason + ' : nouvel essai')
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
        if c.robot_status & 0x1000:
            raise RobotError('Cozmo est déjà sur son chargeur.')
        if c.robot_status & (0x8 | 0x20 | 0x4000):
            raise RobotError('Posez Cozmo à plat, loin des bords.')
        home = self._valid_home()
        if home is None:
            raise RobotError('Position du chargeur inconnue : Cozmo doit être parti du chargeur sans être soulevé.')
        pose = self._navigation_pose()
        along, lateral = charger_frame((pose.x_mm, pose.y_mm), home)
        if along < 40:
            raise RobotError('Cozmo doit se trouver devant son chargeur.')
        goal = predock_goal(home)
        self.docking = {'client': c, 'home': home, 'origin': pose.origin_id, 'phase': 'approach',
                        'started': now, 'reverse_started': None}
        self.docking_result = {'state': 'running', 'phase': 'approach', 'reason': None}
        self._event('Retour au chargeur demandé')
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
            self.docking_result = {'state': 'failed', 'phase': 'approach', 'reason': 'Trajet d’approche impossible'}
            raise

    def _begin_dock_reverse(self, now):
        self.docking['phase'], self.docking['reverse_started'] = 'reverse', now
        self.docking_result = {'state': 'running', 'phase': 'reverse', 'reason': None}
        self._event('Marche arrière vers le chargeur')

    def _finish_docking(self, state, reason):
        run = self.docking
        if run is None:
            return
        self.docking = None
        self.docking_result = {'state': state, 'phase': run['phase'], 'reason': reason}
        if run['phase'] == 'approach':
            self._stop_navigation('requested_stop' if state == 'stopped' else 'new_navigation')
        self.drive_deadline = 0
        try:
            run['client'].stop_all_motors()
        except Exception:
            pass
        self._event('Retour au chargeur : ' + reason)

    def _docking_tick(self, now):
        run = self.docking
        if run is None:
            return
        c = self.client
        if c is not run['client'] or self.phase != 'connected' or c.conn.state != c.conn.CONNECTED:
            self._finish_docking('failed', 'Liaison perdue')
            return
        if run['phase'] == 'approach':
            if self.navigation.state == 'completed':
                self._begin_dock_reverse(now)
            elif not self.navigation.active:
                self._mood_event('retour_chargeur_rate')
                self._finish_docking('failed', 'Approche interrompue : ' + (reason_message(self.navigation.reason) or ''))
            return
        if c.robot_status & 0x1000:
            self._mood_event('retour_chargeur_reussi', data=self._return_data(now))
            self._finish_docking('completed', 'Cozmo est sur son chargeur')
            return
        if self.state_at is None or now - self.state_at > self.MOTION_TELEMETRY_MAX_AGE:
            self._finish_docking('failed', 'Télémétrie trop ancienne')
            return
        pose = self._navigation_pose()
        if pose is None or pose.origin_id != run['origin']:
            self._finish_docking('failed', 'Repère de position changé')
            return
        along, _ = charger_frame((pose.x_mm, pose.y_mm), run['home'])
        # The front cliff sensor crosses the platform edge while climbing on
        # (hardware 2026-11-12: bit at 10 mm). Backing up moves away from it,
        # so near the charger only pickup and falling abort.
        unsafe = 0x8 | 0x20 | (0x4000 if along >= self.DOCK_CLIFF_IGNORE_MM else 0)
        if c.robot_status & unsafe:
            self._finish_docking('failed', 'Robot soulevé ou bord détecté')
            return
        if along < -self.DOCK_EXTRA_MM:
            self._mood_event('retour_chargeur_rate')
            self._finish_docking('failed', 'Chargeur non détecté à la position prévue')
        elif now - run['reverse_started'] > self.DOCK_TIMEOUT:
            self._mood_event('retour_chargeur_rate')
            self._finish_docking('failed', 'Délai dépassé')
        else:
            c.drive_wheels(*dock_reverse_command(pose, run['home']))
            self.drive_deadline = now + 0.6

    def _charge_tick(self, now):
        if self.charger_exit is not None or self.docking is not None or self.charger_search is not None:
            return
        if (self.phase != 'connected' or self.charger_present is None
                or self.charger_candidate is None or self.charger_candidate == self.charger_present
                or self.state_at is None or now - self.state_at >= self.TELEMETRY_TIMEOUT
                or now - self.charger_changed_at < 1.0):
            return
        self.charger_present = self.charger_candidate
        if self.brain.enabled:
            # Companion mode handles the charger itself: reacts (PlacedOnCharger), sleeps
            # while charging and wakes up (_companion_sleep_tick).
            if self.charger_present:
                self._stop_search('Cozmo rejoint son chargeur')
            return
        if self.charger_present:
            self._stop_search('Cozmo rejoint son chargeur')
            self._stop_companion('Cozmo rejoint son chargeur')
            self.autonomy = False
            self.client.stop_all_motors()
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
                self._event('Objet Bluetooth détecté : ' + object_type)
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
            if packet.connected:
                if (int(packet.object_id) == self.game.object_id and self.game.active
                        and self.cube_connections.get(int(packet.object_id), {}).get('factory_id') != factory_id):
                    self._stop_game('Le cube a changé.')
                if self.cube_connections.get(int(packet.object_id), {}).get('factory_id') != factory_id:
                    if self.program.active and self.program.cube and self.program.cube[0] == int(packet.object_id):
                        self._stop_program('Le cube de la séquence a changé.')
                    self.cube_tap_timestamps.pop(int(packet.object_id), None)
                    self.cube_moved_at.pop(int(packet.object_id), None)
                color = self.cube_slot_colors.get(int(packet.object_id), 'off')
                self.cube_connections[int(packet.object_id)] = {'factory_id': factory_id,
                                                                'type': str(packet.object_type.name),
                                                                'battery_raw': None, 'color': color}
                try:
                    self._cube_light(int(packet.object_id), color)
                except Exception:
                    pass
                if (name := self._cube_name(packet.object_type.name)) is not None:
                    self.world.connection(name, True)
                self._event('Cube connecté')
            else:
                current = self.cube_connections.get(int(packet.object_id))
                if current and current['factory_id'] != factory_id:
                    return
                if self.program.active and self.program.cube and self.program.cube[0] == int(packet.object_id):
                    self._stop_program('Cube de la séquence déconnecté.')
                if int(packet.object_id) == self.game.object_id:
                    self._stop_game('Cube déconnecté.')
                if current and (name := self._cube_name(current['type'])) is not None:
                    self.world.connection(name, False)
                self.cube_connections.pop(int(packet.object_id), None)
                self.cube_moved_at.pop(int(packet.object_id), None)
                self.cube_blinks.pop(int(packet.object_id), None)
                self.cube_tap_timestamps.pop(int(packet.object_id), None)
                self._event('Cube déconnecté')

    def _on_cube_signal(self, client, packet):
        with self.lock:
            if not self._owns_packet_source(client) or int(packet.object_id) not in self.cube_connections:
                return
            now = time.monotonic()
            if now - self.cube_signal_at > 2:
                self._event('Cube manipulé')
            self.cube_signal_at = now
            from pycozmo.protocol_encoder import ObjectTapped, ObjectMoved
            if isinstance(packet, ObjectMoved):
                self.cube_moved_at[int(packet.object_id)] = now
                self._world_cube_moved(int(packet.object_id), now)
                if (int(packet.object_id) == self._target_cube_id() and self.cube_play is None
                        and self.fw_dock is None and self.put_down_run is None):
                    self.cube_seen = None
            if isinstance(packet, ObjectTapped):
                ident, timestamp = int(packet.object_id), int(packet.timestamp)
                previous = self.cube_tap_timestamps.get(ident)
                # uint32 serial arithmetic: reject duplicates, older messages
                # and the ambiguous half-range; accept normal counter wrap.
                if previous is None or 0 < (timestamp - previous) % 2**32 < 2**31:
                    self.cube_tap_timestamps[ident] = timestamp
                    if self.game.active:
                        self._game_tick(now, advance=False)
                        before = self.game.state
                        self.game.tap(ident, now)
                        if self.game.state != before:
                            self._apply_game_light()
                    if self.program.active:
                        self._program_tick(now, advance=False)
                        if (self.program.active and self.program.current
                                and self.program.current['op'] == 'wait_tap'
                                and ident == self.program.cube[0]):
                            self._complete_program_step('tap_received')
            if self.brain.enabled and self.searching:
                self._stop_search('Cube manipulé')

    def _on_cube_radio_fact(self, client, packet):
        """A cube at rest or with another face up: kept in the world model only, no reaction (see monde.py)."""
        with self.lock:
            if not self._owns_packet_source(client):
                return
            name = self._cube_name(self.cube_connections.get(int(packet.object_id), {}).get('type'))
            if name is None:
                return
            if hasattr(packet, 'axis'):
                self.world.up_axis(name, getattr(packet.axis, 'name', None), time.monotonic())
            else:
                self.world.stopped(name, time.monotonic())

    # --- Measurement bench of the cube signals (banc_cubes.py) ---------------

    BENCH_SIGNALS = ('ObjectMoved', 'ObjectStoppedMoving', 'ObjectUpAxisChanged', 'ObjectAccel', 'ObjectTapped',
                     'ObjectTapFiltered', 'ObjectConnectionState')

    def _on_bench_signal(self, client, packet):
        if not self.bench.recording:
            return
        now = time.monotonic()
        with self.lock:
            if not self._owns_packet_source(client):
                return
            if (type(packet).__name__ == 'ObjectConnectionState' and packet.connected
                    and getattr(packet.object_type, 'value', None) in (1, 2, 3)):
                self._bench_stream(self.client, int(packet.object_id), True)
        self.bench.record(packet, now)

    def _bench_stream(self, c, object_id, enable):
        """Ask a cube to start or stop streaming its raw accelerometer (ObjectAccel, every 30 ms)."""
        if enable and not self.bench.streaming(object_id):
            return
        from pycozmo.protocol_encoder import StreamObjectAccel
        try:
            c.conn.send(StreamObjectAccel(object_id=object_id, enable=enable))
        except Exception:
            pass

    def bench_view(self):
        with self.lock:
            c = self.client
            ready = bool(self.phase == 'connected' and c and c.conn.state == c.conn.CONNECTED and self.cube_connections)
        return {**self.bench.snapshot(), 'pret': ready}

    def bench_start(self, data):
        code = self._bench_code
        with self.lock:
            c = self.client
            if self.phase != 'connected' or not c or c.conn.state != c.conn.CONNECTED:
                raise RobotError('Robot non connecté.')
            if not self.cube_connections:
                raise RobotError('Connecte un cube avant de mesurer.')
            cubes = {object_id: {'type': cube['type'], 'factory_id': cube['factory_id']}
                     for object_id, cube in self.cube_connections.items()}
            firmware = self._firmware_details()
            context = {'code': code,
                       'firmware': {'version': firmware.get('version'), 'build': firmware.get('build')}}
            try:
                number = self.bench.start(data.get('geste'), data.get('personne'), data.get('note'),
                                          data.get('accel', True), cubes, context)
            except BenchError as exc:
                raise RobotError(str(exc)) from None
            for object_id in cubes:
                self._bench_stream(c, object_id, True)
        return {'numero': number}

    def bench_stop(self, reason='termine'):
        with self.lock:
            self._bench_end(reason)
        self.bench.save()
        return self.bench_view()

    def _bench_end(self, reason):
        """End the running trial (quick; the file is written by bench.save)."""
        streamed = self.bench.end(reason)
        c = self.client
        if streamed and c is not None and c.conn.state == c.conn.CONNECTED:
            for object_id in streamed:
                self._bench_stream(c, object_id, False)
        return streamed is not None

    def bench_reject(self):
        try:
            number = self.bench.reject_last()
        except BenchError as exc:
            raise RobotError(str(exc)) from None
        self.bench.save()
        return {'numero': number}

    def bench_new_session(self):
        try:
            self.bench.new_session()
        except BenchError as exc:
            raise RobotError(str(exc)) from None
        return self.bench_view()

    def bench_export(self):
        try:
            return self.bench.export()
        except BenchError as exc:
            raise RobotError(str(exc)) from None

    @property
    def _bench_code(self):
        if not hasattr(self, '_bench_code_value'):
            from .banc_cubes import code_version
            self._bench_code_value = code_version()
        return self._bench_code_value

    def _cube_light(self, object_id, color):
        from .cube_lights import cube_light_state
        self.client.set_cube_lights(object_id, (cube_light_state(color),) * 4)
        self.cube_blinks.pop(object_id, None)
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
        try:
            self._cube_light(self.game.object_id, self.game.color)
        except Exception:
            if self.game.active:
                self._stop_game('Envoi des lumières impossible.')
            else:
                self.game_light_error = 'Extinction du cube non envoyée.'
                self.game.reason += ' ' + self.game_light_error

    def _stop_game(self, reason):
        if not self.game.active:
            return
        self.game.cancel(reason)
        self._event('Feu vert : ' + reason)
        if (self.client and self.client.conn.state == self.client.conn.CONNECTED
                and self.game.object_id in self.cube_connections):
            try:
                self._cube_light(self.game.object_id, 'off')
            except Exception:
                self.game_light_error = 'Extinction du cube non envoyée.'
                self.game.reason += ' ' + self.game_light_error

    def _game_problem(self, now, object_id=None):
        c = self.client
        if (not c or self.phase != 'connected' or c.conn.state != c.conn.CONNECTED
                or self.state_at is None or now - self.state_at >= self.TELEMETRY_TIMEOUT):
            return 'Liaison ou télémétrie perdue.'
        if (self.game.object_id if object_id is None else object_id) not in self.cube_connections:
            return 'Cube déconnecté.'
        # Feu vert only drives cube lights: the charger is fine, a pickup or edge is not.
        if self.lifecycle != 'awake' or c.robot_status & (0x8 | 0x20 | 0x4000):
            return 'Partie interrompue : robot soulevé ou bord détecté.'
        if 0 < c.battery_voltage < self.low_battery_voltage:
            return 'Batterie basse : partie arrêtée.'
        return None

    def _game_tick(self, now, advance=True):
        if not self.game.active:
            return
        problem = self._game_problem(now)
        if problem:
            self._stop_game(problem)
            return
        before = self.game.state
        if advance:
            self.game.tick(now)
        if self.game.state != before:
            self._apply_game_light()
            if self.game.state == 'finished':
                self._event('Feu vert terminé : ' + str(self.game.snapshot()['score']) + '/6')
                if len(self.game.results) == self.game.ROUNDS:
                    self.progress.record(self.game.level, self.game.results, self.game.automatic)
                    score = self.game.snapshot()['score']
                    self._mood_event('jeu_gagne' if score >= 4 else 'jeu_perdu')
                    # Who played (B1): the person as subject when one was recognized, their number, never names.
                    people = self.game_people | self._people_present(now)
                    data = {'jeu': 'feu_vert', 'score': score, 'manches': self.game.ROUNDS, 'niveau': self.game.level}
                    if people:
                        data['personnes_reconnues'] = len(people)
                    self._remember('jeu_fini', subject=next(iter(people)) if len(people) == 1 else None, data=data)

    def _program_problem(self, now, plan, cube, camera_start=False):
        c = self.client
        if (not c or self.phase != 'connected' or c.conn.state != c.conn.CONNECTED
                or self.state_at is None or now - self.state_at >= self.TELEMETRY_TIMEOUT):
            return 'Séquence interrompue : liaison ou télémétrie perdue.'
        # Head, lift, lights, sounds and cube steps are safe on the charger (the
        # desk robot lives there); only wheel steps need it off the charger.
        unsafe = self.SEARCH_UNSAFE_FLAGS if plan.drives else self.SEARCH_UNSAFE_FLAGS & ~(0x1000 | 0x2000)
        if self.lifecycle != 'awake' or c.robot_status & unsafe:
            return 'Séquence interrompue : pose, bord ou chargeur.'
        if 0 < c.battery_voltage < self.low_battery_voltage:
            return 'Séquence interrompue : batterie basse.'
        if plan.cube_required and (not cube or self.cube_connections.get(cube[0], {}).get('factory_id') != cube[1]):
            return 'Cube de la séquence indisponible.'
        if plan.face_required and not camera_start and (not self.vision or not self.camera_enabled
                                   or not self.face_time or now - self.face_time >= 2):
            return 'Activez la détection et attendez une image récente avant cette séquence.'
        return None

    def _cleanup_program(self):
        c = self.client
        self.drive_deadline = 0
        if not c:
            self.program.cleanup_errors.append('Robot indisponible pour les commandes de fin.')
            return
        from pycozmo import lights
        actions = [('moteurs', lambda: c.stop_all_motors()),
                   ('animation', lambda: c.cancel_anim()),
                   ('yeux', lambda: c.enable_procedural_face(True)),
                   ('lumières du dos', lambda: c.set_all_backpack_lights(lights.off_light))]
        cube = self.program.cube
        if cube and self.cube_connections.get(cube[0], {}).get('factory_id') == cube[1]:
            actions.append(('cube', lambda: self._cube_light(cube[0], 'off')))
        for label, action in actions:
            try:
                action()
            except Exception as exc:
                self.program.cleanup_errors.append(label + ' : ' + str(exc)[:160])

    def _stop_program(self, reason, failed=False):
        if self.program.active:
            self.program.stop(reason, failed)
            self._cleanup_program()
            self._event(reason)

    def _complete_program_step(self, evidence):
        self.program.complete_step(evidence)
        if not self.program.active:
            self._cleanup_program()
            self._event('Séquence terminée : ' + self.program.plan.name)

    def _program_speech(self, step, voice):
        # Synthesis must never block the watchdog or the emergency stop lock.
        try:
            audio = self.media.synthesize(step['text'], voice)
            if not audio or len(audio) > 450:
                raise ValueError('Phrase trop longue à prononcer : raccourcis le texte.')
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
                    self._stop_program('Parole impossible : ' + str(exc)[:160], failed=True)

    def _program_tick(self, now, advance=True):
        if not self.program.active:
            return
        camera_start = (self.program.plan.uses('search_face')
                        and now - self.program.started_at < 2)
        problem = self._program_problem(now, self.program.plan, self.program.cube, camera_start)
        if problem:
            self._stop_program(problem)
            return
        if now - self.program.started_at >= MAX_SECONDS:
            self._stop_program('Durée maximale de la séquence atteinte.', failed=True)
            return
        try:
            current = self.program.current
            if current and (current['op'] in ('wait_tap', 'wait_face', 'search_face', 'head', 'lift')
                            or self.program.current_detail.get('synthesizing')) and now >= self.program.deadline:
                self._stop_program('Délai dépassé pour ' + current['op'] + '.', failed=True)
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
                            c.drive_wheels(0, 0)
                            self.drive_deadline = 0
                        self._complete_program_step('face_observed')
                    elif op == 'search_face':
                        elapsed = now - self.program.step_at
                        # Alternate slow rotations and head positions, with a short wheel lease.
                        direction = 1 if int(elapsed / 2) % 2 == 0 else -1
                        if self._turn_safe(now):          # near a known edge: head only
                            c.drive_wheels(-20 * direction, 20 * direction)
                            self.drive_deadline = now + .35
                        head = 30 if int(elapsed) % 2 == 0 else -10
                        if self.program.current_detail.get('search_head') != head:
                            c.set_head_angle(math.radians(head))
                            self.program.current_detail['search_head'] = head
                elif op == 'speech' and self.program.current_detail.get('synthesizing'):
                    pass
                elif op != 'wait_tap' and now >= self.program.deadline:
                    if op == 'drive':
                        c.drive_wheels(0, 0)
                        self.drive_deadline = 0
                    if op == 'face':
                        c.enable_procedural_face(True)
                    self._complete_program_step('elapsed')
                return
            step = self.program.begin_step(now)
            op = step['op']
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
                c.drive_wheels(step['left'], step['right'])
                self.drive_deadline = self.program.deadline
            elif op == 'head':
                c.set_head_angle(math.radians(step['degrees']))
            elif op == 'lift':
                c.set_lift_height(step['mm'])
            elif op == 'face':
                c.enable_animations(True)
                c.enable_procedural_face(False)
                self.media.play_animation(c, step['name'])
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
            self._stop_program('Échec de la séquence : ' + (str(exc) or type(exc).__name__)[:160], failed=True)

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
                    self._event('Choc en roulant')
                else:
                    self.poked_at = now
                    self._event('Contact détecté')
                    self._mood_event('touche')

    def _on_image(self, client, image):
        with self.lock:
            # Docking needs every image quickly: no face detection meanwhile.
            detector = self.vision if client is self.client and self.fw_dock is None else None
        if detector:
            detector.submit(image)
        out = io.BytesIO()
        image.save(out, format='JPEG', quality=75)
        with self.lock:
            # Frames still in flight when the camera is switched off must not
            # resurrect a stale image (hardware 2026-11-12: 2 of 3 off cycles).
            if client is self.client and self.camera_enabled:
                self.image = out.getvalue()
                self.raw_image, self.raw_image_at = image, time.monotonic()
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
                    'limitations': ['Métadonnées déclarées, sans preuve d’authenticité ou de compatibilité matérielle.',
                                    'La version du paquet et les empreintes de six sources ne prouvent ni la révision complète ni le code effectivement exécuté.']}

    def status(self):
        with self.lock:
            c = self.client
            now = time.monotonic()
            result = {'phase': self.phase, 'error': self.error, 'telemetry': None,
                      'navigation': self.navigation.snapshot(),
                      'lifecycle': self.lifecycle,
                      'lifecycle_variant': self.lifecycle_variant if self.lifecycle == 'waking' else None,
                      'life': self._life_status(),
                      'voice_variant': self.voice_variant,
                      'volume_percent': self.volume_percent,
                      'game': {**self.game.snapshot(), 'light_error': self.game_light_error},
                      'progress': self.progress.snapshot(),
                      'memory': self.memoire.snapshot(),
                      'program': self.program.snapshot(),
                      'firmware_details': self._firmware_details(),
                      'companion': {'enabled': self.brain.enabled, 'state': self.brain.state,
                                    'mood': {name: round(value, 3) for name, value in self.humeurs.values().items()},
                                    'mood_cause': {name: self.humeurs.cause(name) for name in MOODS},
                                    'reason': self.brain.reason, 'low_battery_voltage': self.low_battery_voltage,
                                    'wheels': self.companion_wheels, 'orientation': self.companion_orientation,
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
                      'events': self.event_journal.records()[-10:],
                      'motion': bool(self.motion_at and now - self.motion_at < 1.5),
                      'objects': [{'factory_id': ident, 'type': o['type'], 'type_value': o['type_value'],
                                   'rssi': o['rssi'], 'age_s': round(now-o['seen_at'], 1),
                                   'saved': ident in self.saved_cubes,
                                   'connected': any(cube['factory_id'] == ident for cube in self.cube_connections.values())}
                                  for ident, o in self.objects.items() if now-o['seen_at'] < 30],
                      'saved_cubes': {'state': self.saved_cubes_state, 'count': len(self.saved_cubes)},
                      'world': {name[-5:].lower(): self.world.where(name, now) for name in CUBES},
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
                        'pitch_rad': getattr(getattr(c, 'pose_pitch', None), 'radians', None),
                    }
                result['firmware'] = result['firmware_details']['version']
                result['camera'] = self.camera_enabled
                result['vision'] = {'enabled': self.vision is not None,
                                    'faces': len(self.faces) if time.monotonic() - self.face_time < 2 else 0,
                                    'name': self.face_name if time.monotonic() - self.face_time < 2 else None,
                                    'autonomy': self.autonomy,
                                    'searching': self.searching,
                                    'search_reason': self.search_reason}
            return result

    def _on_detection(self, faces, width, height, detected_at, identity=None, motion=0.0, names=None):
        with self.lock:
            if not self.vision or self.phase != 'connected':
                return
            previously_visible = bool(self.faces) and detected_at - self.face_time < 2
            self.faces, self.face_time, self.face_name = faces, detected_at, identity
            self.face_count = len(faces)
            names = list(names) if names and len(names) == len(faces) else None
            for name in (names or [identity]) if faces else ():
                if name:
                    self.people_seen[name] = detected_at
            if faces:
                self.last_face_seen_at = detected_at
                self._note_face_size(max(face[2] for face in faces) / max(width, 1), detected_at)
            if faces and not previously_visible and (not self.last_face_event_at or detected_at - self.last_face_event_at >= 5):
                self._event('Visage détecté')
                self.last_face_event_at = detected_at
            c = self.client
            if (c and motion > .10 and not self.searching and not (c.robot_status & (0x1 | 0x8000))
                    and c.robot_status & 0x200 and detected_at - self.last_auto_move > 1):
                if not self.motion_at or detected_at - self.motion_at > 8:
                    self._event('Mouvement visible')
                self.motion_at = detected_at
            if faces and self.searching and c:
                self._stop_search('Visage trouvé')
            if (self.autonomy and self.lifecycle == 'awake' and faces and c and c.conn.state == c.conn.CONNECTED and self.state_at is not None
                    and not c.robot_status & (0x8 | 0x20 | 0x4000)
                    and (not self.brain.enabled or self.brain.state != 'resting')
                    and detected_at - self.state_at < self.TELEMETRY_TIMEOUT
                    and detected_at - self.last_auto_move >= .35
                    and detected_at >= self.cube_glance_until):
                x, y, w, h = self._focus_face(faces, names)
                self._follow_face_with_body(c, (x + w / 2) / width - .5, detected_at)
                error = (y + h / 2) / height - .5
                if abs(error) > .10:
                    current = math.degrees(c.head_angle.radians)
                    desired = min(35, max(-20, current - max(-8, min(8, error * 25))))
                    c.set_head_angle(math.radians(desired))
                    self.last_auto_move = detected_at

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

    def _edge_note(self, message, now):
        if now - self.edge_note_at >= 5.0:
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
            self.client.drive_wheels(0, 0)

    def _edge_tick(self, now):
        c = self.client
        if c is None or self.phase != 'connected' or self.state_at is None or now - self.state_at > self.TELEMETRY_TIMEOUT:
            return
        flags = c.robot_status if type(c.robot_status) is int else 0
        pose = self._navigation_pose()
        if pose is not None and not flags & (0x8 | 0x20):
            self.table.note_pose(pose.x_mm, pose.y_mm, pose.heading_rad, pose.origin_id)
        if flags & (0x8 | 0x20):
            # Lifted: the cliff sensor already saw "a drop" before the lift was reported, and sees
            # one again while being put down. None of that is a table edge.
            if now >= self.edge_grace_until:
                self.table.forget_edges_since(now - self.LIFT_EDGE_LEAD_S)
            self.edge_grace_until = now + self.PUT_DOWN_GRACE_S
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
                self._halt_companion_motion('Bord détecté')
            if flags & 0x40:
                c.cancel_anim()            # no lift or head swing with the front over a drop
            if pose is None or not self.companion_wheels or self.edge_stuck:
                self._edge_note('Au bord : je ne bouge plus', now)
                return
            self.cliff_retreat = CliffRetreat(pose.x_mm, pose.y_mm, pose.heading_rad, now,
                                              self._backup_room(CliffRetreat.BACKUP_MM))
            self._event('Bord détecté : je recule')
            self._run_retreat_commands(c, self.cliff_retreat.first(), now)
            return
        if pose is None or now < self.edge_quiet_until:
            return
        # Moves already under way: stop a blind one that leaves known floor or nears an edge.
        # Measured speeds: one tread starting before the other is neither a backup nor a turn yet.
        left, right = pose.left_mmps, pose.right_mmps
        if left < -5 and right < -5 and self._backup_room(15.0) < 10.0:
            message = 'Recul arrêté (%s) : sol inconnu derrière' % self._moving_activity(now)
        elif left * right < -25 and not self._turn_safe(now):
            message = 'Rotation arrêtée (%s) : bord trop près' % self._moving_activity(now)
        else:
            return
        self._halt_companion_motion(message)
        self._edge_note(message, now)

    def _moving_activity(self, now):
        for name, active in (('exploration', self.explore is not None), ('jeu de cube', self.cube_play is not None),
                             ('dépose', self.put_down_run is not None), ('recherche de cube', self.cube_search is not None),
                             ('trajet', self.navigation.active), ('recherche de visage', self.searching),
                             ('suivi du visage', now < self.face_follow_until)):
            if active:
                return name
        return 'recul ou rotation'

    def _cliff_retreat_tick(self, c, pose, flags, now):
        run = self.cliff_retreat
        if (flags & (0x8 | 0x20 | 0x1000) or not self.brain.enabled or self.lifecycle != 'awake'
                or not self.companion_wheels or pose is None):
            self.cliff_retreat = None
            c.drive_wheels(0, 0)
            self.drive_deadline = 0
            return
        can_turn = self.table.can_turn(pose.x_mm, pose.y_mm, pose.origin_id, now)
        self._run_retreat_commands(c, run.step(pose.x_mm, pose.y_mm, pose.heading_rad, bool(flags & 0x4000),
                                               now, can_turn), now)

    def _run_retreat_commands(self, c, commands, now):
        for command in commands:
            kind = command[0]
            if kind == 'wheels':
                c.drive_wheels(command[1], command[2])
                self.search_wheels_active = True
                self.drive_deadline = now + 0.6
            elif kind == 'stop':
                c.drive_wheels(0, 0)
                self.drive_deadline = 0
            elif kind == 'react':
                self._companion_react(command[1], c, now)
            elif kind == 'done':
                self.cliff_retreat = None
                self.drive_deadline = 0
                self.search_wheels_active = False
                self.edge_stuck = command[1] == 'stuck'
                self.edge_quiet_until = now + 0.8
                self._event({'safe': 'Loin du bord', 'backed': 'Reculé du bord (pas la place de tourner)',
                             'stuck': 'Toujours au bord : je ne bouge plus'}[command[1]])

    def _back_away(self, c, now):
        flags = c.robot_status if type(c.robot_status) is int else 0
        if (not self.companion_wheels or flags & (0x8 | 0x20 | 0x1000 | 0x2000) or self.navigation.active
                or self.docking is not None or self.charger_search is not None):
            return
        # Blind (the cliff sensor looks forward): at most ~6 cm, onto floor already stood on.
        room = self._backup_room(60.0)
        if room < 20.0 or self.cliff_retreat is not None:
            return
        self._stop_search('Recul')
        c.drive_wheels(-40.0, -40.0)
        self.search_wheels_active = True
        self.drive_deadline = now + room / 40.0

    FACE_TURN_MMPS = 22.0
    FACE_TURN_DEADBAND = .12           # fraction of the image width off-center

    def _follow_face_with_body(self, c, error, now):
        """Small in-place turns toward a face, while greeting or tracking it (not on the charger)."""
        flags = c.robot_status if type(c.robot_status) is int else 0
        if (now >= self.face_follow_until or not self.brain.enabled or not self.companion_wheels
                or flags & (0x8 | 0x20 | 0x1000 | 0x2000 | 0x4000) or self.explore is not None or self.searching
                or self.docking is not None or self.charger_search is not None or self.charger_exit is not None
                or self.navigation.active or self.cliff_retreat is not None or abs(error) <= self.FACE_TURN_DEADBAND
                or not self._turn_safe(now)):
            return
        # Face to the right of the image (error > 0): turn right (clockwise).
        sign = -1.0 if error > 0 else 1.0
        c.drive_wheels(-self.FACE_TURN_MMPS * sign, self.FACE_TURN_MMPS * sign)
        self.search_wheels_active = True
        self.drive_deadline = time.monotonic() + .25

    # --- Cubes seen by the camera, and playing with them -------------------
    CUBE_WATCH_PERIOD = 1.5
    CUBE_GLANCE_PERIOD = 12.0
    CUBE_SIDE_FACES = ('_FRONT', '_BACK', '_LEFT', '_RIGHT')
    CUBE_HALF_MM = 22.0

    def _cube_watch_tick(self, now):
        c = self.client
        if (c is None or not self.brain.enabled or self.lifecycle != 'awake' or not self.camera_enabled
                or self.docking is not None or self.charger_search is not None or self.charger_exit is not None
                or self.fw_dock is not None
                or (self.cube_watch_worker is not None and self.cube_watch_worker.is_alive())
                or (now < self.cube_watch_next and not self.cube_look_wanted)):
            return
        if self._marker_catalog_loaded() is None or self.raw_image is None:
            return
        pose = self._navigation_pose()
        if pose is None:
            return
        # Head raised (following a face): cubes on the table are out of view. Glance down now and then.
        head_deg = math.degrees(c.head_angle.radians)
        if (head_deg > 8 and now >= self.cube_glance_next and self.cube_play is None and self.explore is None
                and (self.cube_seen is None or now - self.cube_seen['at'] > 12)):
            self.cube_glance_next = now + (self.CUBE_TIGHT_PERIOD if now < self.cube_tight_until
                                           else self.CUBE_GLANCE_PERIOD)
            self.cube_glance_until = now + 2.5
            c.set_head_angle(math.radians(-5))
            self.cube_watch_next = now + 1.0         # look once the head is down
            return
        self.cube_watch_next = now + self.CUBE_WATCH_PERIOD
        wanted, self.cube_look_wanted = self.cube_look_wanted, False
        image, head = self.raw_image, math.degrees(c.head_angle.radians)
        still = not self.drive_deadline and abs(pose.left_mmps) < 1 and abs(pose.right_mmps) < 1
        worker = threading.Thread(target=self._watch_cubes, daemon=True,
                                  args=(image, (pose.x_mm, pose.y_mm, pose.heading_rad), head, wanted),
                                  kwargs={'origin': pose.origin_id, 'still': still})
        self.cube_watch_worker = worker
        worker.start()

    def _watch_cubes(self, image, pose, head, wanted, origin=None, still=False):
        from .perception import detect_markers, sightings
        try:
            markers = [s for s in sightings(detect_markers(self._marker_catalog, image), pose, head, time.monotonic())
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
            now = time.monotonic()
            self.cube_look_at = now
            self.cube_looks += 1
            self.cube_look_error = error
            if error is None and origin is not None:
                self._world_look(markers, found, pose, origin, head, still, now)
            if not found:
                return
            nearest = min(found, key=lambda s: s.distance_mm)
            # The cube centre sits behind its face marker, along the marker normal.
            n = nearest.normals[0]
            xy = (nearest.x_mm - self.CUBE_HALF_MM * math.cos(n), nearest.y_mm - self.CUBE_HALF_MM * math.sin(n))
            first = self.cube_seen is None or now - self.cube_seen['at'] > 10
            self.cube_seen = {'at': now, 'xy': xy, 'name': nearest.name, 'distance': nearest.distance_mm,
                              'normals': tuple(nearest.normals)}
            if first:
                self._event('Cube vu à %.0f cm' % (nearest.distance_mm / 10))

    def _world_look(self, markers, found, pose, origin, head, still, now):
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
        if still and self.cube_play is None and self.fw_dock is None and self.put_down_run is None:
            seen = {self._marker_cube(s.name) for s in markers}
            for name in self.world.looked(seen, pose, origin, head, now):
                self._event('Cube absent : ' + self.world.where(name, now)['phrase'])

    CUBE_SEARCH_STEP_RAD = math.radians(45)
    CUBE_SEARCH_STEPS = 8

    def _start_cube_search(self, c, now):
        flags = c.robot_status if type(c.robot_status) is int else 0
        pose = self._navigation_pose()
        if (pose is None or not self.companion_wheels or flags & (0x8 | 0x20 | 0x1000 | 0x2000 | 0x4000)
                or self.cube_play is not None or self.cube_search is not None or self.cliff_retreat is not None):
            return
        if not self._turn_safe(now):
            self._edge_note('Pas de recherche du cube : bord trop près pour tourner', now)
            return
        self._stop_search('Recherche du cube')
        c.set_head_angle(math.radians(-5))
        self.cube_glance_until = now + 60.0          # keep the head down: no face following meanwhile
        self.cube_search = {'step': 0, 'phase': 'settle', 'until': now + 1.2, 'from': pose.heading_rad,
                            'looked': self.cube_looks, 'started': now}
        aim = self._cube_search_aim(pose)
        if aim is not None:
            self.cube_search.update(phase='aim', heading=aim, until=now + 6.0)
            self._event('Je cherche le cube, d’abord là où je l’ai vu')
        else:
            self._event('Je cherche le cube')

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
        self.cube_search = None
        self.cube_glance_until = 0.0
        self.drive_deadline = 0
        if self.client:
            try:
                self.client.drive_wheels(0, 0)
            except Exception:
                pass
        if reason:
            self._event(reason)

    def _cube_search_tick(self, now):
        run, c = self.cube_search, self.client
        if run is None:
            return
        flags = c.robot_status if c is not None and type(c.robot_status) is int else 0
        if (c is None or not self.brain.enabled or self.lifecycle != 'awake' or flags & (0x8 | 0x20 | 0x1000)
                or self.state_at is None or now - self.state_at > self.TELEMETRY_TIMEOUT or now - run['started'] > 60):
            self._stop_cube_search('Recherche du cube interrompue')
            return
        if self.cube_seen and now - self.cube_seen['at'] < 2:
            self._mood_event('cube_retrouve')
            self._world_record('cube_retrouve')
            self._stop_cube_search('Cube trouvé')
            return
        pose = self._navigation_pose()
        if pose is None:
            return
        if run['phase'] == 'aim':
            left = angle(run['heading'] - pose.heading_rad)
            if flags & 0x4000 or not self._turn_safe(now):
                self._stop_cube_search('Recherche du cube arrêtée : bord trop près pour tourner')
            elif abs(left) <= self.CUBE_AIM_TOLERANCE_RAD or now >= run['until']:
                c.drive_wheels(0, 0)
                self.drive_deadline = 0
                run.update(phase='settle', until=now + 0.8)
            else:
                speed = math.copysign(22.0, left)
                c.drive_wheels(-speed, speed)
                self.drive_deadline = now + 0.6
        elif run['phase'] == 'settle' and now >= run['until']:
            run.update(phase='look', looked=self.cube_looks, until=now + 2.5)
            self.cube_look_wanted = True
        elif run['phase'] == 'look' and (self.cube_looks > run['looked'] or now >= run['until']):
            if run['step'] + 1 >= self.CUBE_SEARCH_STEPS:
                self._mood_event('cube_perdu')
                self._world_record('cube_perdu')
                self._stop_cube_search('Cube introuvable')
                return
            run.update(phase='turn', step=run['step'] + 1, from_heading=pose.heading_rad, until=now + 4.0)
        elif run['phase'] == 'turn':
            turned = abs(angle(pose.heading_rad - run['from_heading']))
            if flags & 0x4000 or not self._turn_safe(now):
                self._stop_cube_search('Recherche du cube arrêtée : bord trop près pour tourner')
                return
            if turned >= self.CUBE_SEARCH_STEP_RAD or now >= run['until']:
                c.drive_wheels(0, 0)
                self.drive_deadline = 0
                run.update(phase='settle', until=now + 0.8)
            else:
                c.drive_wheels(-22.0, 22.0)
                self.drive_deadline = now + 0.6

    def _start_cube_play(self, c, now, game=None):
        """Start a game, or return its refusal reason for an explicit command."""
        from .cube_play import CubePlay, CubeSnapshot
        if not self.brain.enabled:
            return 'Active le mode compagnon pour jouer avec un cube.'
        if self.lifecycle != 'awake':
            return 'Réveille Cozmo pour jouer avec un cube.'
        if self.cube_play is not None:
            return 'Un jeu avec un cube est déjà en cours.'
        if self.cube_seen is None or now - self.cube_seen['at'] > 8:
            return 'Montre un cube à Cozmo d’abord.'
        if not self.companion_wheels:
            return 'Autorise les roues du mode compagnon pour jouer avec un cube.'
        flags = c.robot_status if type(c.robot_status) is int else 0
        if flags & (0x8 | 0x20):
            return 'Repose Cozmo pour jouer avec un cube.'
        if flags & (0x1000 | 0x2000):
            return 'Retire Cozmo du chargeur pour jouer avec un cube.'
        if flags & 0x4000 or self.cliff_retreat is not None:
            return 'Éloigne Cozmo du bord pour jouer avec un cube.'
        pose = self._navigation_pose()
        if pose is None:
            return 'Position de Cozmo indisponible pour jouer avec un cube.'
        play = CubePlay(CubeSnapshot(now, pose.x_mm, pose.y_mm, pose.heading_rad),
                        self.cube_seen['xy'], last_game=self.cube_play_last_game, game=game)
        self._stop_search('Jeu avec un cube')
        self._stop_cube_search()
        self.cube_play = play
        self.cube_play_last_game = self.cube_play.game
        self.cube_play_nav = None
        self.cube_play_tap_seen = self.cube_signal_at
        self.cube_play_pickup_at = None
        self._event('Jeu avec un cube : ' + {'pounce': 'coup de bras', 'push': 'pousser', 'tap': 'tape le cube',
                                              'inspect': 'inspection', 'carry': 'transporter',
                                              'roll': 'rouler'}[self.cube_play.game])

    def _stop_cube_play(self, reason):
        if self.cube_play is None:
            return
        self.cube_play = None
        self.cube_play_pickup_at = None
        self._stop_put_down()
        self._stop_fw_dock('jeu interrompu')
        if self.cube_play_nav is not None and self.navigation.active and self.navigation.run_id == self.cube_play_nav:
            self._stop_navigation('requested_stop')
        self.cube_play_nav = None
        self.drive_deadline = 0
        if self.client:
            try:
                self.client.drive_wheels(0, 0)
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
            self._stop_cube_play('Jeu avec le cube interrompu')
            return
        flags = c.robot_status if type(c.robot_status) is int else 0
        if flags & (0x8 | 0x20 | 0x1000):
            self._stop_cube_play('Jeu avec le cube interrompu : soulevé')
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
                c.drive_wheels(command[1], command[2])
                self.drive_deadline = now + 0.6
            elif kind == 'stop':
                c.drive_wheels(0, 0)
                self.drive_deadline = 0
            elif kind == 'lift':
                c.set_lift_height(command[1])
            elif kind == 'light':
                try:
                    self._cube_play_light(command[1])
                except Exception:
                    pass
            elif kind == 'react':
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
                except (ValueError, RobotError) as exc:
                    self._event('Prise du cube impossible : ' + str(exc))
            elif kind == 'put_down':
                self._start_put_down(c)
            elif kind == 'note':
                self._event(command[1])
            elif kind == 'done':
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
            self._event('Accostage robot : %s %s' % (name, fields))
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
                    self.fw_dock['done'] = 'Résultat reçu'

    def _start_fw_dock(self, c, data, keep_companion=False):
        from pycozmo import protocol_encoder as pe
        if not hasattr(pe, 'DockWithObject'):
            raise RobotError('PyCozmo sans messages d’accostage.')
        if c.robot_status & (0x8 | 0x20 | 0x1000):
            raise RobotError('Posez Cozmo hors du chargeur, à plat.')
        if self._marker_catalog_loaded() is None:
            raise RobotError('Catalogue de marqueurs indisponible.')
        action = data.get('action', 'pickup_low')
        if action not in self.FW_DOCK_ACTIONS:
            raise ValueError('Action d’accostage inconnue.')
        method = data.get('method', 2)
        if type(method) is not int or not 0 <= method <= 3:
            raise ValueError('Méthode d’accostage invalide.')
        self._stop_search('Accostage du cube')
        if not keep_companion:
            self._stop_companion('Accostage du cube')
            self.autonomy = False
        c.stop_all_motors()
        c.set_lift_height(32)
        c.set_head_angle(math.radians(-15))
        c.enable_camera(True)
        self.camera_enabled = True
        from .firmware_dock import DISTANCE_SCALE
        try:
            c.conn.send(pe.SetCarryState(state=pe.CarryState.CARRY_NONE))
        except AttributeError:
            pass
        run = {'client': c, 'action': self.FW_DOCK_ACTIONS[action], 'method': method, 'sent': False,
               'started': time.monotonic(), 'done': None, 'frames': 0, 'signals': 0, 'tracked': 0, 'detected': 0,
               'speed': float(data.get('speed', 60.0)), 'scale': float(data.get('scale', DISTANCE_SCALE)),
               'x_offset': float(data.get('x_offset', 0.0)), 'load_check': bool(data.get('load_check', False)),
               # The marker's yaw from a single small marker is too noisy: the controller then swings
               # out to square up and loses the cube (hardware 2026-11-14). With 0 it drives straight
               # at the marker, correcting only sideways; the first real pickup came that way.
               'angle_sign': 1.0 if data.get('angle') == 'measured' else 0.0}
        self.fw_dock = run
        self.fw_dock_log = []
        self._event('Accostage du cube par le robot (essai)')
        threading.Thread(target=self._fw_dock_worker, args=(run,), daemon=True).start()

    def _stop_fw_dock(self, reason, abort=True):
        run = self.fw_dock
        if run is None:
            return
        self.fw_dock = None
        if abort:
            try:
                from pycozmo import protocol_encoder as pe
                run['client'].conn.send(pe.AbortDocking())
                run['client'].stop_all_motors()
            except Exception:
                pass
        self._fw_log({'end': reason, 'frames': run['frames'], 'signals': run['signals'],
                      'tracked': run['tracked'], 'detected': run['detected']})
        self._event('Accostage du cube : ' + reason)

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
            self._event('Bras levé à vide : prise ratée')
        return verdict

    def _start_put_down(self, c):
        """Lower the lift to the floor, tell the robot it no longer carries anything, back off."""
        from pycozmo import protocol_encoder as pe
        c.set_lift_height(32)
        self.put_down_run = {'client': c, 'phase': 'lowering', 'until': time.monotonic() + 1.2, 'from': None}
        self._event('Je pose le cube')

    def _lift_check_tick(self, now):
        due, c = self.lift_check_due, self.client
        if due is None or c is None or now < due:
            return
        flags = c.robot_status if type(c.robot_status) is int else 0
        if flags & 0x100 or now > due + 2.0:        # lift in position (or give up waiting)
            self.lift_check_due = None
            try:
                from pycozmo import protocol_encoder as pe
                c.conn.send(pe.CheckLiftLoad())
            except Exception:
                pass

    def _stop_put_down(self):
        run, self.put_down_run = self.put_down_run, None
        if run is not None and run['phase'] == 'backing' and run['client'] is self.client and self.client:
            self.client.drive_wheels(0, 0)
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
        flags = c.robot_status if type(c.robot_status) is int else 0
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
                c.drive_wheels(0, 0)
                self.drive_deadline = 0
                self.put_down_run = None
                self._event('Cube posé')
            else:
                c.drive_wheels(-30.0, -30.0)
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
                if time.monotonic() - run['started'] > self.FW_DOCK_TIMEOUT:
                    self._stop_fw_dock('délai dépassé')
                    return
                image, ts, arrived, c = self.raw_image, self.raw_image_ts, self.raw_image_at, run['client']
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
                if not run['sent']:
                    c.conn.send(pe.DockWithObject(speed_mmps=run['speed'], accel_mmps2=200.0, decel_mmps2=500.0,
                                                  action=run['action'], do_lift_load_check=run['load_check'],
                                                  num_retries=0,
                                                  docking_method=run['method'], back_up_while_lifting_cube=False))
                    run['sent'] = True
                    self._fw_log({'sent': 'DockWithObject', 'action': run['action'], 'method': run['method']})
                c.conn.send(pe.DockingErrorSignal(timestamp=ts, x_dist_err_mm=signal.x_mm, y_hor_err_mm=signal.y_mm,
                                                  z_height_mm=signal.z_mm,
                                                  angle_err_rad=run['angle_sign'] * signal.angle_rad,
                                                  is_approximate=False, did_tracking_succeed=True))
                run['signals'] += 1
                if run['signals'] % 3 == 1:
                    self._fw_log({'signal': [round(signal.x_mm), round(signal.y_mm), round(math.degrees(signal.angle_rad), 1)],
                                  'ts': ts})

    def _stop_companion(self, reason, keep_wanted=False):
        # keep_wanted: a link problem, not a user decision; resume once connected again.
        if not keep_wanted:
            self.companion_wanted = False
        self._stop_explore(reason)
        self._stop_cube_play(reason)
        self._stop_cube_search()
        self._stop_put_down()
        self.cliff_retreat = None
        if self.brain.enabled:
            self.brain.stop(reason)
            self.brain_generation += 1
            self._event(reason)

    def _enable_companion(self, c, resumed=False):
        self.companion_wanted = True
        if self.lifecycle == 'asleep' or (self.lifecycle == 'awake' and self.newborn and self.memoire.is_open):
            # Asleep: wake up. Never born in this memory: companion mode starts with the birth (the wake decides).
            self._start_lifecycle('wake', c)
        if not self.vision:
            try:
                from .vision import FaceVision
                self.vision = FaceVision(self._on_detection)
            except Exception:
                self._event('Détection de visage indisponible : réactions sans caméra')
        if self.vision:
            c.enable_camera(True)
            self.camera_enabled = True
        self._stop_search('Préparation du mode compagnon')
        c.stop_all_motors()
        self.drive_deadline = 0
        self.autonomy = True
        self.brain_generation += 1
        self.brain.start(time.monotonic())
        self._event('Mode compagnon repris après la reconnexion' if resumed else 'Mode compagnon activé')

    # Asleep on the charger in companion mode: what wakes Cozmo up.
    COMPANION_WAKE_FULL_FOR = 30.0      # charging stopped this long: battery full
    COMPANION_MAX_SLEEP = 3600.0

    def _companion_sleep_tick(self, now):
        c = self.client
        if not self.brain.enabled or self.lifecycle != 'asleep' or c is None or self.phase != 'connected':
            return
        if self.state_at is None or now - self.state_at > self.TELEMETRY_TIMEOUT:
            return
        flags = c.robot_status if type(c.robot_status) is int else 0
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
            reason = 'Réveillé : soulevé'
        elif not flags & 0x1000 and self.companion_off_charger_since is not None \
                and now - self.companion_off_charger_since >= 1.5:
            # The charger contact flickers now and then: only a lasting absence counts.
            reason = 'Réveillé : plus sur le chargeur'
        elif self.poked_at and now - self.poked_at < 1.0:
            reason = 'Réveillé : touché'
            self.brain.called(now)
        elif self.cube_signal_at and now - self.cube_signal_at < 1.0:
            reason = 'Réveillé : cube manipulé'
            self.brain.called(now)
        elif self.companion_sleep_full_since is not None and now - self.companion_sleep_full_since >= self.COMPANION_WAKE_FULL_FOR:
            reason = 'Réveillé : charge terminée'
        elif self.companion_slept_at is not None and now - self.companion_slept_at >= self.COMPANION_MAX_SLEEP:
            reason = 'Réveillé : longue charge terminée'
        if reason:
            self._event(reason)
            self.brain.woke(now)
            self._start_lifecycle('wake', c)

    def _companion_resume_tick(self, now):
        """Turn companion mode back on after a link loss or an automatic reconnection."""
        c = self.client
        if (not self.companion_wanted or self.brain.enabled or c is None or self.phase != 'connected'
                or c.conn.state != c.conn.CONNECTED or self.lifecycle != 'awake'
                or self.state_at is None or now - self.state_at > 1.0
                or self.program.active or self.game.active or self.navigation.active
                or self.docking is not None or self.charger_exit is not None):
            return
        self._enable_companion(c, resumed=True)

    def _detect_tap(self, client, now):
        flags = client.robot_status if type(client.robot_status) is int else 0
        try:
            wheels = abs(client.left_wheel_speed.mmps) + abs(client.right_wheel_speed.mmps)
        except (AttributeError, TypeError):
            wheels = 0.0
        # Still: head and lift in position, no animation, no wheel motion, not held or falling.
        still = (flags & 0x300 == 0x300 and not flags & (0x8 | 0x20 | 0x40) and wheels < 1.0
                 and now >= self.companion_busy_until and not self.searching and not self.drive_deadline)
        if self.tap_detector.update(now, self._accel(client), self._gyro(client), still):
            self.poked_at = now
            self._event('Contact détecté')
            self._mood_event('touche')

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
        link_ok = (self.phase == 'connected' and c.conn.state == c.conn.CONNECTED
                   and self.state_at is not None and now - self.state_at < self.TELEMETRY_TIMEOUT)
        flags = c.robot_status if type(c.robot_status) is int else 0
        head = getattr(getattr(c, 'head_angle', None), 'radians', 0.0)
        self.companion_orientation = orientation(self._accel(c), math.degrees(head),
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
        return Observation(
            now=now, link_ok=link_ok,
            camera_ok=bool(self.vision and self.camera_enabled and self.face_time and now - self.face_time < 2),
            picked_up=bool(flags & 0x8), falling=bool(flags & 0x20), cliff=bool(flags & 0x4000),
            orientation=self.companion_orientation, on_charger=on_charger,
            battery_voltage=voltage if type(voltage) in (int, float) else 0.0,
            poked=bool(self.poked_at and now - self.poked_at < 1.0),
            cube_tapped=bool(self.cube_signal_at and now - self.cube_signal_at < 1.0),
            face=face,
            face_close=bool(self.face_close_at and now - self.face_close_at < 1.0),
            # Kept 8 s: a reaction playing when the cube shows up must not make it forgotten.
            cube_seen=bool(self.cube_seen and now - self.cube_seen['at'] < 8 and self.cube_seen['distance'] < 600),
            cube_playing=self.cube_play is not None or self.cube_search is not None,
            cube_taken=(self.world_taken['count']
                        if self.world_taken and now - self.world_taken['at'] < self.CUBE_TAKEN_FOR else 0),
            cube_recently_seen=bool(self.cube_seen and now - self.cube_seen['at'] < 10),
            motion=bool(self.motion_at and now - self.motion_at < 1.0),
            searching=self.searching, search_reason=self.search_reason, exploring=self.explore is not None,
            busy=now < self.companion_busy_until, charger_known=charger_known,
            docking=self.docking is not None or self.charger_search is not None,
            charging=bool(flags & 0x2000), wheels_allowed=self.companion_wheels,
            charger_for=now - self.charger_since if self.charger_since is not None else None,
            charge_seen=self.charge_seen and self.charger_since is not None,
            charge_ended_for=(now - self.charge_ended_at if self.charge_ended_at is not None
                              and self.charger_since is not None else None),
            weak_stay=self.weak_stay,
            battery_filtered=None if on_charger else self._filtered_battery(),
            off_charger_for=None if on_charger else self._off_charger_for(now),
            can_explore=self.companion_explore and self.companion_wheels,
            can_find_charger=self.media.originals() is not None,
            mood=self.humeurs.values(), mood_cause={name: self.humeurs.cause(name) for name in MOODS},
            first_face=self.first_face_pending,
            faces=self.face_count if face else 0, known_people=self._known_people(),
            people=self._people_in_view(now, face),
            reunion_days=self.reunion['days'] if self.reunion else 0.0,
            reunion_known=bool(self.reunion and self.face_name and now - self.face_time < 2
                               and self._person(self.face_name) in self.reunion['people']))

    def _face_in_view(self, now):
        return bool(self.last_face_seen_at and now - self.last_face_seen_at < 1.2)

    def _brain_tick(self, now):
        c = self.client
        if not self.brain.enabled or c is None or self.lifecycle != 'awake':
            return
        # The visit first: the people met are then known to the brain with their past visits.
        self._memory_presence(self._face_in_view(now), now)
        observation = self._brain_observation(c, now)
        self._mood_presence(observation.face, now)
        actions = self.brain.step(observation)
        if self.brain.enabled and observation.link_ok and observation.orientation == 'upright' \
                and not observation.picked_up:
            self._connect_available_cube(c, now)
        if self.brain.state != self.last_brain_state:
            self.last_brain_state = self.brain.state
            self._event(self.brain.reason)
        for action in actions:
            kind = action[0]
            if kind == 'halt':
                self.brain_generation += 1
                self.autonomy = False
                self._stop_search(self.brain.reason)
                c.stop_all_motors()
            elif kind == 'stop_search':
                self._stop_search(self.brain.reason)
            elif kind == 'search':
                try:
                    self.command('search', {'enabled': True})
                except (ValueError, RobotError):
                    self._event('Recherche impossible pour le moment')
            elif kind == 'look_for_cube':
                self._start_cube_search(c, now)
            elif kind == 'play_cube':
                self._start_cube_play(c, now)
            elif kind == 'back_away':
                self._back_away(c, now)
            elif kind == 'turn_to_face':
                self.face_follow_until = now + 3.0
            elif kind == 'track_face':
                self.face_follow_until = now + float(action[1])
            elif kind == 'explore':
                try:
                    self._start_explore(c, now)
                except (ValueError, RobotError) as exc:
                    self._event(str(exc))
            elif kind == 'find_charger':
                self._low_battery_return(now)
                try:
                    self._go_home(c, now, keep_companion=True)
                except (ValueError, RobotError) as exc:
                    self._event('Recherche du chargeur impossible : ' + str(exc))
            elif kind == 'sleep':
                self._mood_event('repos')
                self._stop_search('Cozmo s’endort sur son chargeur')
                self.companion_sleep_full_since = None
                self.companion_slept_at = now
                self._start_lifecycle('sleep', c)
                return
            elif kind == 'leave_charger':
                try:
                    self._start_charger_exit(c, now)
                except (ValueError, RobotError) as exc:
                    self._event('Descente du chargeur impossible : ' + str(exc))
            elif kind == 'recharge':
                self._low_battery_return(now)
                try:
                    self._go_home(c, now, keep_companion=True)
                    self._event('Batterie basse : retour au chargeur')
                except (ValueError, RobotError) as exc:
                    self._event('Retour au chargeur impossible : ' + str(exc))
            elif kind == 'react':
                self._companion_react(action[1], c, now, *action[2:])

    # Physical situations interrupt a reaction in progress; others wait for it.
    URGENT_REACTIONS = frozenset({'falling', 'picked_up', 'upside_down', 'on_back', 'on_face', 'on_left', 'on_right'})

    def _companion_react(self, situation, client, now, words=None):
        from .reactions import choose
        if situation in self.REACTION_MOODS:
            self._mood_event(self.REACTION_MOODS[situation])
        flags = client.robot_status if type(client.robot_status) is int else 0
        if flags & 0x4000 and situation not in self.URGENT_REACTIONS and not flags & 0x1000:
            return
        head = math.degrees(getattr(getattr(client, 'head_angle', None), 'radians', 0.0))
        name, fallback, phrase = choose(situation, self._trigger_lib(), head)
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
        self.companion_busy_until = now + 1.0       # until the clip is ready
        generation = self.brain_generation
        urgent = situation in self.URGENT_REACTIONS
        threading.Thread(target=self._play_companion_clip, daemon=True,
                         args=(name or fallback, phrase, generation, client, urgent, situation,
                               not self._turn_safe(now))).start()

    def _play_companion_clip(self, name, phrase, generation, client, urgent, situation, still=False):
        try:
            # Near a known edge: eyes and sound only, no head or lift swing to shift the weight.
            clip = self.media.build_animation(name, motion=False, still=still)
        except Exception as exc:
            with self.lock:
                self._event('Réaction indisponible : ' + (str(exc) or type(exc).__name__))
            return
        audio = None
        if phrase and self.media.speech_available():
            try:
                audio = self.media.synthesize(phrase, self.voice_variant)
            except Exception:
                audio = None
        with self.lock:
            if not self.brain.enabled or self.brain_generation != generation or self.client is not client:
                return
            if self.state_at is None or time.monotonic() - self.state_at >= self.TELEMETRY_TIMEOUT:
                return
            if self.program.active or self.game.active or self.navigation.active:
                return
            if urgent:
                client.cancel_anim()
            duration = (max(clip.keyframes) / 1000.0 if clip.keyframes else 1.0) + .5
            if audio:
                duration = max(duration, len(audio) / 30.0 + .5)
            self.companion_busy_until = time.monotonic() + duration
            client.enable_animations(True)
            client.play_anim_ppclip(clip)
            if audio:
                client.anim_controller.play_audio(audio)
            self._event('Réaction : ' + SITUATION_LABELS.get(situation, situation))

    def _connect_available_cube(self, client, now):
        # This robot reports a single active object slot (object_id=1).
        # Connecting another cube replaces the previous connection; do not
        # repeatedly switch between cubes in companion mode.
        if self.cube_connections or any(now - at < 8 for at in self.cube_attempts.values()):
            return
        connected_ids = {cube['factory_id'] for cube in self.cube_connections.values()}
        # Saved cubes first, as the original app's manual cube pool; others remain a fallback.
        candidates = sorted(self.objects.items(), key=lambda item: item[0] not in self.saved_cubes)
        for factory_id, obj in candidates:
            if (obj.get('type_value') in (1, 2, 3) and factory_id not in connected_ids
                    and now - obj['seen_at'] < 15 and now - self.cube_attempts.get(factory_id, -1e9) >= 30):
                from pycozmo.protocol_encoder import ObjectConnect
                client.conn.send(ObjectConnect(factory_id=factory_id, connect=True))
                self.cube_attempts[factory_id] = now
                self._event('Connexion à un cube enregistré demandée' if factory_id in self.saved_cubes
                            else 'Connexion à un cube demandée')
                return

    def _stop_search(self, reason):
        self._stop_explore(reason)
        self.searching = False
        self.search_reason = reason
        if self.search_wheels_active and self.client:
            self.client.drive_wheels(0, 0)
            self.search_wheels_active = False
            self.drive_deadline = 0

    # --- Free exploration (companion) ------------------------------------
    def _start_explore(self, c, now):
        from .explore import ExploreRun, Snapshot
        if c.robot_status & (0x8 | 0x20 | 0x1000 | 0x2000 | 0x4000):
            raise RobotError('Exploration impossible : robot soulevé, sur le chargeur ou au bord.')
        pose = self._navigation_pose()
        if pose is None:
            raise RobotError('Position du robot indisponible.')
        home = self._valid_home()
        anchor = (home[0], home[1]) if home is not None else None
        c.cancel_anim()
        c.set_lift_height(32)
        if self.vision:
            c.enable_camera(True)
            self.camera_enabled = True
        origin = pose.origin_id
        self.explore = ExploreRun(Snapshot(now, pose.x_mm, pose.y_mm, pose.heading_rad), anchor=anchor,
                                  clear=lambda x, y, h: self.table.clear_ahead(x, y, h, origin, time.monotonic()),
                                  back_room=lambda x, y, h: self.table.backup_room(x, y, h, origin, ExploreRun.BACKUP_MM))
        self.bumped_at = None
        self._event('Exploration')

    def _stop_explore(self, reason):
        if self.explore is None:
            return
        self.explore = None
        self.drive_deadline = 0
        if self.client:
            try:
                self.client.drive_wheels(0, 0)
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
            self._stop_explore('Exploration interrompue')
            return
        flags = c.robot_status if type(c.robot_status) is int else 0
        if flags & (0x8 | 0x20 | 0x1000):
            self._stop_explore('Exploration interrompue : soulevé ou sur le chargeur')
            return
        pose = self._navigation_pose()
        if pose is None:
            self._stop_explore('Position indisponible')
            return
        bumped = self.bumped_at is not None and now - self.bumped_at < 0.5
        self.bumped_at = None if bumped else self.bumped_at
        commands = run.step(Snapshot(now, pose.x_mm, pose.y_mm, pose.heading_rad,
                                     cliff=bool(flags & 0x4000), bumped=bumped))
        for command in commands:
            kind = command[0]
            if kind == 'wheels':
                c.drive_wheels(command[1], command[2])
                self.drive_deadline = now + 0.6
            elif kind == 'stop':
                c.drive_wheels(0, 0)
                self.drive_deadline = 0
            elif kind == 'head':
                c.set_head_angle(math.radians(command[1]))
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
            self._stop_search('Caméra ou télémétrie indisponible')
            return
        if c.robot_status & self.SEARCH_UNSAFE_FLAGS:
            self._stop_search('Recherche arrêtée : robot soulevé, sur chargeur ou bord détecté')
            return
        if now - self.search_started >= self.SEARCH_LIMIT:
            self._mood_event('recherche_visage_vaine')
            self._stop_search('Recherche terminée sans visage')
            return
        if self.faces and now - self.face_time < 2:
            self._stop_search('Visage trouvé')
            return
        if now >= self.search_next_head:
            target = (30, -15)[self.search_head_step % 2]
            c.set_head_angle(math.radians(target))
            self.search_head_step += 1
            self.search_next_head = now + 1.0
        if (now >= self.search_next_wheels and not self.search_wheels_active
                and not (self.brain.enabled and not self._turn_safe(now))):     # near an edge: head only
            # Sweep left, then right, return towards the start and change position.
            movements = ([(-35, 35)] * 2 + [(35, -35)] * 4
                         + [(-35, 35)] * 2 + [(35, 35), (-35, -35)])
            if self.brain.enabled:
                # The supervisor has no obstacle map, so it may only turn in place.
                movements = [(-25, 25)] * 2 + [(25, -25)] * 4 + [(-25, 25)] * 2
            left, right = movements[self.search_step % len(movements)]
            c.drive_wheels(left, right)
            self.search_wheels_active = True
            self.drive_deadline = now + .6
            self.search_step += 1
            self.search_next_wheels = now + 1.25

    def command(self, action, data):
        if action == 'navigate':
            return self._start_navigation(data)
        enrolling = None
        plan = compile_program(data.get('program')) if action == 'program_start' else None
        audio = self.media.decode_voice(data.get('id')) if action == 'voice' else None
        if action == 'speech':
            audio = self.media.synthesize(data.get('text'), self.voice_variant)
        clip = None
        if action == 'animation':
            name = data.get('name')
            if not isinstance(name, str) or name not in self.media.animation_names():
                raise ValueError('Animation inconnue.')
            if 'motion' in data and type(data['motion']) is not bool:
                raise ValueError('Valeur de déplacement invalide.')
            clip = self.media.build_animation(name, motion=data.get('motion', False))
        with self.lock:
            c = self.client
            if action == 'navigation_stop':
                self._stop_navigation('requested_stop')
                return
            if action == 'program_stop':
                self._stop_program('Séquence arrêtée.')
                return
            if action == 'game_stop':
                self._stop_game('Partie arrêtée.')
                return
            if action == 'stop':
                self._finish_charger_exit('stopped', 'Arrêt demandé')
                self._finish_docking('stopped', 'Arrêt demandé')
                self._finish_charger_search('stopped', 'Arrêt demandé')
                self._stop_navigation('requested_stop')
                self._stop_program('Arrêt demandé.')
                self._stop_game('Arrêt demandé.')
            if self.charger_exit is not None and action != 'stop':
                raise RobotError('Cozmo descend de son chargeur : attendez ou arrêtez.')
            # Settings and switching the companion off stay available while it moves.
            companion_off = action == 'companion_settings' or (action == 'companion' and data.get('enabled') is False)
            if self.charger_search is not None and action != 'stop' and not companion_off:
                raise RobotError('Cozmo cherche son chargeur : attendez ou arrêtez.')
            if self.docking is not None and action != 'stop' and not companion_off:
                raise RobotError('Cozmo rejoint son chargeur : attendez ou arrêtez.')
            if self.program.active and action != 'stop':
                raise RobotError('Arrêtez la séquence avant une autre commande.')
            if self.game.active and action not in ('stop',):
                raise RobotError('Arrêtez la partie avant une autre commande.')
            if self.navigation.active and action not in ('drive', 'stop') and not companion_off:
                raise RobotError('Arrêtez la navigation avant une autre commande.')
            if action == 'stop' and self.phase == 'disconnecting' and c:
                self._cancel_lifecycle('Endormissement interrompu')
                try:
                    c.stop_all_motors()
                finally:
                    threading.Thread(target=self._disconnect_now, daemon=True).start()
                return
            if self.phase != 'connected' or not c or c.conn.state != c.conn.CONNECTED:
                raise RobotError('Robot non connecté.')
            if action != 'stop' and (self.state_at is None or time.monotonic() - self.state_at > self.TELEMETRY_TIMEOUT):
                raise RobotError('Télémétrie indisponible : reconnectez le robot.')
            if action in ('drive', 'stop', 'head', 'lift', 'animation', 'speech', 'voice', 'search', 'drive_off_charger', 'return_to_charger', 'find_charger'):
                self.pending_wake_after_put_down = False
                self.pending_sleep_after_put_down = False
            if (self.lifecycle != 'awake' and action in ('drive', 'stop', 'head', 'lift', 'animation', 'speech', 'voice', 'search', 'drive_off_charger', 'return_to_charger', 'find_charger')):
                self._cancel_lifecycle('Transition interrompue par une commande')
            if action == 'drive':
                left = self._number(data, 'left', -80, 80)
                right = self._number(data, 'right', -80, 80)
                self._stop_navigation('manual_drive')
                self._stop_search('Pilotage manuel')
                self._stop_companion('Mode compagnon interrompu par le pilotage')
                self.autonomy = False
                c.drive_wheels(left, right)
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
                reason = self._start_cube_play(c, time.monotonic(), game=data.get('game'))
                if reason is not None:
                    raise RobotError(reason)
            elif action == 'put_down_cube':
                self._stop_companion('Dépose du cube')
                self._start_put_down(c)
            elif action == 'stop':
                self._stop_fw_dock('arrêt demandé')
                self._stop_game('Arrêt demandé.')
                self._stop_search('Arrêt demandé')
                self._stop_companion('Mode compagnon arrêté')
                self.autonomy = False
                if hasattr(c, 'cancel_anim'):
                    c.cancel_anim()
                c.stop_all_motors()
                self.drive_deadline = 0
                if self._bench_end('arret'):
                    threading.Thread(target=self.bench.save, daemon=True).start()
            elif action == 'head':
                self._stop_search('Pilotage manuel')
                self._stop_companion('Mode compagnon interrompu par le pilotage')
                self.autonomy = False
                c.set_head_angle(math.radians(self._number(data, 'degrees', -25, 44)))
            elif action == 'lift':
                self._stop_search('Pilotage manuel')
                self._stop_companion('Mode compagnon interrompu par le pilotage')
                c.set_lift_height(self._number(data, 'mm', 32, 92))
            elif action == 'camera':
                if type(data.get('enabled')) is not bool:
                    raise ValueError('Valeur caméra invalide.')
                c.enable_camera(data['enabled'])
                self.camera_enabled = data['enabled']
                if not data['enabled']:
                    self._stop_search('Caméra désactivée')
                    self._stop_companion('Caméra désactivée')
                    self.autonomy = False
                    if self.vision:
                        self.vision.closed.set()
                        self.vision = None
                    self.faces = []
                    self.image = None
            elif action == 'vision':
                if type(data.get('enabled')) is not bool:
                    raise ValueError('Valeur vision invalide.')
                if data['enabled'] and self.vision is None:
                    from .vision import FaceVision
                    self.vision = FaceVision(self._on_detection)
                    c.enable_camera(True)
                    self.camera_enabled = True
                elif not data['enabled'] and self.vision:
                    self._stop_search('Détection désactivée')
                    self._stop_companion('Détection désactivée')
                    self.autonomy = False
                    self.vision.closed.set()
                    self.vision = None
                    self.faces = []
            elif action == 'autonomy':
                if type(data.get('enabled')) is not bool or (data['enabled'] and not self.vision):
                    raise ValueError('Activer la détection de visage avant le suivi.')
                self.autonomy = data['enabled']
                if not self.autonomy:
                    self._stop_search('Suivi désactivé')
                    self._stop_companion('Suivi désactivé')
                else:
                    self.search_reason = None
            elif action == 'search':
                if type(data.get('enabled')) is not bool:
                    raise ValueError('Valeur de recherche invalide.')
                if data['enabled']:
                    now = time.monotonic()
                    if not self.autonomy or not self.vision or not self.camera_enabled:
                        raise RobotError('Activez le suivi et la caméra avant la recherche.')
                    if not self.face_time or now - self.face_time > 2:
                        raise RobotError('Attendez une image de la caméra avant la recherche.')
                    if c.robot_status & self.SEARCH_UNSAFE_FLAGS:
                        raise RobotError('Placez le robot au sol, hors du chargeur et loin des bords.')
                    c.stop_all_motors()
                    self.drive_deadline = 0
                    self.search_wheels_active = False
                    self.searching = True
                    self.search_started = now
                    self.search_next_head = now
                    self.search_next_wheels = now
                    self.search_step = self.search_head_step = 0
                    self.search_reason = None
                else:
                    self._stop_search('Recherche arrêtée')
                    self._stop_companion('Recherche arrêtée')
            elif action == 'companion':
                if type(data.get('enabled')) is not bool:
                    raise ValueError('Valeur du mode compagnon invalide.')
                if data['enabled']:
                    self._enable_companion(c)
                else:
                    self._stop_companion('Mode compagnon arrêté')
                    self._stop_search('Mode compagnon arrêté')
                    self.autonomy = False
                    c.stop_all_motors()
            elif action == 'companion_settings':
                if set(data) - {'wheels', 'explore', 'battery_low', 'battery_critical'} or not data:
                    raise ValueError('Réglage du compagnon inconnu.')
                low = self._number(data, 'battery_low', 3.3, 4.5) if 'battery_low' in data else self.brain.battery_low
                critical = (self._number(data, 'battery_critical', 3.3, 4.5) if 'battery_critical' in data
                            else self.brain.battery_critical)
                if critical > low:
                    raise ValueError('Le seuil critique doit être inférieur ou égal au seuil bas.')
                self.brain.battery_low, self.brain.battery_critical = float(low), float(critical)
                if 'wheels' in data:
                    wheels = data['wheels']
                    if type(wheels) is not bool:
                        raise ValueError('Réglage de déplacement invalide.')
                    self.companion_wheels = wheels
                    if not wheels:
                        self._stop_search('Déplacements du compagnon désactivés')
                        if self.docking is not None:
                            self._finish_docking('stopped', 'Déplacements du compagnon désactivés')
                    self._event('Compagnon : déplacements ' + ('autorisés' if wheels else 'désactivés'))
                if 'explore' in data:
                    explore = data['explore']
                    if type(explore) is not bool:
                        raise ValueError('Réglage d’exploration invalide.')
                    self.companion_explore = explore
                    if not explore:
                        self._stop_explore('Exploration désactivée')
                    self._event('Compagnon : exploration ' + ('autorisée' if explore else 'désactivée'))
            elif action == 'enroll_face':
                if not self.vision:
                    raise ValueError('Activez la détection de visage.')
                from .face_registry import FaceRegistry
                FaceRegistry.check_name(data.get('name'))
                if self.enrolling:
                    raise RobotError('Cozmo apprend déjà un visage : attends un instant.')
                enrolling = (self.vision, self.connection_generation, self.face_registry_generation,
                             *self._start_study(c, time.monotonic()))
                self.enrolling = True
            elif action == 'clear_faces':
                if not self.vision:
                    raise ValueError('Activez la détection de visage.')
                self.face_registry_generation += 1
                self.vision.registry.clear()
                self.face_name = None
                self.people_seen.clear()
                if self.presence is not None:
                    self.presence['familiar'] = {}
                # Deleting the faces deletes what the memory knows of these people (docs/specs/memoire.md).
                if self.memoire.is_open:
                    try:
                        self.memoire.erase('personnes', wait=False)
                    except MemoryClosed:
                        pass
            elif action in ('voice', 'speech'):
                c.enable_animations(True)
                c.anim_controller.play_audio(audio)
                # Any clip started meanwhile would cut the sound (it clears the queue): the
                # companion waits for its end before its next reaction.
                self.companion_busy_until = max(self.companion_busy_until,
                                                time.monotonic() + len(audio) / 30 + .3)
            elif action == 'volume':
                percent = data.get('percent')
                if isinstance(percent, bool) or not isinstance(percent, int) or not 0 <= percent <= 100:
                    raise ValueError('Le volume doit être un entier entre 0 et 100.')
                c.set_volume((percent * 65535 + 50) // 100)
                self.volume_percent = percent
            elif action == 'voice_variant':
                variant = data.get('voice')
                self.media.speech.parse(variant)            # ValueError : voix inconnue
                if not self.media.voice_usable(variant):
                    raise ValueError('Cette voix n’est pas installée : télécharge-la dans les réglages.')
                self.voice_variant = variant
                from .voice import save_choice
                save_choice(variant)
            elif action == 'cube_connect':
                factory_id = data.get('factory_id')
                if isinstance(factory_id, bool) or not isinstance(factory_id, int):
                    raise ValueError('Identifiant de cube invalide.')
                obj = self.objects.get(factory_id)
                if not obj or obj.get('type_value') not in (1, 2, 3) or time.monotonic() - obj['seen_at'] > 30:
                    raise RobotError('Cube non disponible.')
                if any(cube['factory_id'] == factory_id for cube in self.cube_connections.values()):
                    raise RobotError('Cube déjà connecté.')
                from pycozmo.protocol_encoder import ObjectConnect
                c.conn.send(ObjectConnect(factory_id=factory_id, connect=True))
                self.cube_attempts[factory_id] = time.monotonic()
                self._event('Connexion à un cube demandée')
            elif action == 'program_start':
                cube = None
                if plan.cube_required:
                    ident = data.get('object_id')
                    if isinstance(ident, bool) or not isinstance(ident, int) or ident not in self.cube_connections:
                        raise RobotError('Choisissez un cube connecté pour cette séquence.')
                    cube = (ident, self.cube_connections[ident]['factory_id'])
                now = time.monotonic()
                search_face = plan.uses('search_face')
                if plan.uses('speech') and not self.media.speech_available():
                    raise RobotError('Installe eSpeak NG ou une voix Piper (Réglages, onglet Voix) pour les séquences qui font parler Cozmo.')
                problem = self._program_problem(now, plan, cube, camera_start=search_face)
                if problem:
                    raise RobotError(problem)
                if search_face:
                    if self.vision is None:
                        from .vision import FaceVision
                        self.vision = FaceVision(self._on_detection)
                    if not self.camera_enabled:
                        c.enable_camera(True)
                        self.camera_enabled = True
                self._stop_search('Séquence programmée')
                self._stop_companion('Séquence programmée')
                self.autonomy = False
                c.cancel_anim()
                c.stop_all_motors()
                self.drive_deadline = 0
                self.program.start(plan, time.monotonic(), cube)
                self._event('Séquence démarrée : ' + plan.name)
                self._program_tick(time.monotonic())
                if self.program.state == 'failed':
                    raise RobotError(self.program.reason)
            elif action == 'game_start':
                ident = data.get('object_id')
                if isinstance(ident, bool) or not isinstance(ident, int):
                    raise ValueError('Choisissez un cube connecté.')
                requested = data.get('level', 'auto')
                automatic = requested == 'auto'
                level = self.progress.snapshot()['level'] if automatic else requested
                if type(level) is not int or not 0 <= level <= 3:
                    raise ValueError('Choisissez une difficulté de 0 à 3 ou automatique.')
                now = time.monotonic()
                problem = self._game_problem(now, object_id=ident)
                if problem:
                    raise RobotError(problem)
                self.game_people = self._people_present(now)
                self._stop_search('Partie Feu vert')
                self._stop_companion('Partie Feu vert')
                self.autonomy = False
                self.drive_deadline = 0
                c.cancel_anim()
                c.stop_all_motors()
                self.game_light_error = None
                self.game.start(ident, time.monotonic(), level=level, automatic=automatic)
                self._apply_game_light()
                if not self.game.active:
                    raise RobotError(self.game.reason)
                self._event('Feu vert : partie démarrée')
            elif action == 'cube_lights':
                object_id = data.get('object_id')
                if isinstance(object_id, bool) or not isinstance(object_id, int) or object_id not in self.cube_connections:
                    raise RobotError('Cube non connecté.')
                from .cube_lights import COLORS
                if not isinstance(data.get('color'), str) or data['color'] not in COLORS:
                    raise ValueError('Couleur inconnue.')
                self._cube_light(object_id, data['color'])
            elif action == 'cube_blink':
                object_id = data.get('object_id')
                if isinstance(object_id, bool) or not isinstance(object_id, int) or object_id not in self.cube_connections:
                    raise RobotError('Cube non connecté.')
                self._cube_blink(object_id, time.monotonic())
            elif action == 'animation':
                self._stop_search('Animation lancée')
                self._stop_companion('Mode compagnon interrompu par une animation')
                self.autonomy = False
                c.stop_all_motors()
                self.drive_deadline = 0
                c.enable_animations(True)
                c.play_anim_ppclip(clip)
            elif action == 'lights':
                from pycozmo import lights
                light = {'red': lights.red_light, 'green': lights.green_light,
                         'blue': lights.blue_light, 'white': lights.white_light,
                         'off': lights.off_light}.get(data.get('color'))
                if light is None:
                    raise ValueError('Couleur inconnue.')
                c.set_all_backpack_lights(light)
            else:
                raise ValueError('Commande inconnue.')
        if enrolling is not None:
            try:
                self._finish_enrollment(data['name'].strip(), *enrolling)
            finally:
                with self.lock:
                    self.enrolling = False

    # --- Making acquaintance (B3) ---------------------------------------------
    # A few samples of the face, taken a little apart while Cozmo studies it (head nudged by ENROLL_NUDGE degrees).
    ENROLL_SAMPLES = 3
    ENROLL_SPACING = .6
    ENROLL_TIMEOUT = 4.0
    ENROLL_STUDY = 3.5
    ENROLL_NUDGE = 3.0

    def _start_study(self, c, now):
        """In companion mode, Cozmo looks attentively while it learns the face: (staged, brain generation)."""
        staged = self.brain.enabled and self.lifecycle == 'awake'
        if staged:
            self.brain.studying(now)
            self._companion_react('acquaintance_study', c, now)
            self.companion_busy_until = max(self.companion_busy_until, now + self.ENROLL_STUDY)
        return staged, self.brain_generation

    def _still_studying(self, generation):
        c = self.client
        return (c is not None and self.brain.enabled and self.brain_generation == generation
                and self.lifecycle == 'awake' and self.phase == 'connected')

    def _study_nudge(self, count, generation):
        """A small movement of the head around where it looks, as it would to see better; never near an edge
        nor while held."""
        now = time.monotonic()
        with self.lock:
            c = self.client
            if not self._still_studying(generation) or not self._turn_safe(now):
                return
            flags = c.robot_status if type(c.robot_status) is int else 0
            if flags & (0x8 | 0x20 | 0x4000):
                return
            current = math.degrees(c.head_angle.radians)
            nudge = self.ENROLL_NUDGE if count % 2 else -self.ENROLL_NUDGE
            c.set_head_angle(math.radians(min(35, max(-20, current + nudge))))
            self.last_auto_move = now

    def _check_enrollment(self, vision, connection_generation, face_generation):
        """Under the robot lock: the request may only write to the vision and connection it started on."""
        if (self.vision is not vision or self.connection_generation != connection_generation
                or self.face_registry_generation != face_generation or self.phase != 'connected'):
            raise RobotError('Apprentissage du visage annulé : les visages ou la connexion ont changé.')

    def _finish_enrollment(self, name, vision, connection_generation, face_generation, staged, generation):
        """Outside the robot lock: take the samples, then record the face, remember the person and show joy."""
        crops, started = [], time.monotonic()
        latest = getattr(vision, 'latest_face', None)
        if callable(latest):
            seen_at, deadline = None, time.monotonic() + self.ENROLL_TIMEOUT
            while len(crops) < self.ENROLL_SAMPLES and time.monotonic() < deadline:
                with self.lock:
                    self._check_enrollment(vision, connection_generation, face_generation)
                face = latest(1.0)
                if face is not None and (seen_at is None or face[1] - seen_at >= self.ENROLL_SPACING):
                    crops.append(face[0])
                    seen_at = face[1]
                    if staged and len(crops) < self.ENROLL_SAMPLES:
                        self._study_nudge(len(crops), generation)
                else:
                    time.sleep(.05)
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
                    self.memoire.add_milestone('personne', 'Fait connaissance avec ' + name, subject=person)
                except (MemoryClosed, ValueError):
                    pass
            now = time.monotonic()
            if crops:
                self.people_seen[name] = now
            self._event('Visage appris : ' + name)
            if staged and self._still_studying(generation):
                self.brain.acquainted(now, name)
                self._companion_react('acquainted', self.client, now, {'nom': name})

    def select_voice(self, variant):
        """Choisit la voix de synthèse (utilisable sans robot connecté) et la mémorise."""
        self.media.speech.parse(variant)                    # ValueError : voix inconnue
        if not self.media.voice_usable(variant):
            raise ValueError('Cette voix n’est pas installée : télécharge-la dans les réglages.')
        self.voice_variant = variant
        from .voice import save_choice
        save_choice(variant)

    def delete_voice(self, ident):
        """Supprime une voix Piper téléchargée ; si c'était la voix en cours, retour à eSpeak NG."""
        self.media.speech.remove(ident)
        if not self.media.voice_usable(self.voice_variant):
            from .voice import save_choice
            self.voice_variant = 'espeak:fr'
            save_choice(self.voice_variant)

    @staticmethod
    def _number(data, name, low, high):
        value = data.get(name)
        if isinstance(value, bool) or not isinstance(value, (float, int)) or not low <= value <= high or not math.isfinite(value):
            raise ValueError(f'{name} doit être compris entre {low} et {high}.')
        return value

    def _watchdog(self):
        while not self.closed.wait(.1):
            if self.bench.recording and self.bench.overdue(time.monotonic()):
                self.bench_stop('duree_max')
            with self.lock:
                if (self.phase == 'connected' and self.client and self.state_at is not None
                        and time.monotonic() - self.state_at > self.TELEMETRY_TIMEOUT
                        and not self.loss_handled):
                    self.loss_handled = True
                    self.autonomy = False
                    self._stop_companion('Télémétrie perdue', keep_wanted=True)
                    self.explore = None
                    if self.lifecycle != 'awake':
                        self._cancel_lifecycle('Transition interrompue : télémétrie perdue')
                    self.searching = False
                    self.search_wheels_active = False
                    self.search_reason = 'Télémétrie perdue'
                    try:
                        self.client.cancel_anim()
                        self.client.stop_all_motors()
                    except Exception:
                        pass
                if self.drive_deadline and time.monotonic() >= self.drive_deadline:
                    self._stop_navigation('command_lease_expired', failed=True)
                    self.drive_deadline = 0
                    if self.client:
                        try:
                            if self.search_wheels_active:
                                self.client.drive_wheels(0, 0)
                            else:
                                self.client.stop_all_motors()
                        except Exception:
                            pass
                    self.search_wheels_active = False
                if self.phase == 'connected':
                    self._save_moods()
                    self._save_world()
                try:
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
                    self._brain_tick(time.monotonic())
                except Exception:
                    self._finish_charger_exit('failed', 'Erreur interne')
                    self._finish_docking('failed', 'Erreur interne')
                    self._finish_charger_search('failed', 'Erreur interne')
                    self._stop_navigation('navigation_update_failed', failed=True)
                    self._stop_program('Erreur pendant la séquence.', failed=True)
                    self._stop_game('Erreur pendant la partie.')
                    self._stop_companion('Erreur du mode compagnon')
                    self.explore = None
                    self.cube_play = None
                    self.cube_search = None
                    self.searching = False
                    self.search_wheels_active = False
                    self.search_reason = 'Erreur pendant la recherche'
                    if self.client:
                        try:
                            self.client.stop_all_motors()
                        except Exception:
                            pass

    def disconnect(self):
        with self.connection_lock:
            self._request_disconnection()

    def _request_disconnection(self):
        with self.lock:
            c = self.client
            self._stop_navigation('disconnected')
            self._stop_program('Déconnexion demandée.')
            self._stop_game('Déconnexion demandée.')
            self._finish_charger_exit('stopped', 'Déconnexion demandée')
            self._finish_docking('stopped', 'Déconnexion demandée')
            self._finish_charger_search('stopped', 'Déconnexion demandée')
            if self.phase == 'disconnecting':
                return
            can_animate = (c is not None and self.phase == 'connected'
                           and c.conn.state == c.conn.CONNECTED
                           and hasattr(c, 'play_anim_ppclip')
                           and self.state_at is not None
                           and time.monotonic() - self.state_at < self.TELEMETRY_TIMEOUT)
            if can_animate and self.lifecycle != 'asleep':
                self._stop_search('Déconnexion demandée')
                self._stop_companion('Robot en cours de déconnexion')
                self.autonomy = False
                self.drive_deadline = 0
                self.phase = 'disconnecting'
                try:
                    c.stop_all_motors()
                except Exception:
                    pass
                self._start_lifecycle('sleep', c, disconnect_after=True)
                return
        self._disconnect_now()

    def _disconnect_now(self):
        with self.connection_lock:
            self._close_connection()

    def _close_connection(self):
        with self.lock:
            c = self.client
            self._finish_charger_exit('failed', 'Robot déconnecté')
            self._finish_docking('failed', 'Robot déconnecté')
            self._finish_charger_search('failed', 'Robot déconnecté')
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
            self._stop_program('Robot déconnecté.')
            self._stop_game('Robot déconnecté.')
            bench_ended = self.bench.end('deconnexion') is not None
            self.lifecycle_generation += 1
            self.connection_generation += 1
            self.connection_ip = None
            self.client = None
            self._save_moods(force=True)
            self._save_world(force=True)
            self.memoire.close(wait=False)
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
            self.camera_enabled = False
            self.volume_percent = None
            self.autonomy = False
            self._stop_companion('Robot déconnecté', keep_wanted=True)
            self.searching = False
            self.search_wheels_active = False
            if self.vision:
                self.vision.closed.set()
                self.vision = None
            self.faces = []
            self.objects.clear()
            self.cube_connections.clear()
            self.cube_moved_at.clear()
            self.presence = None
            self._reset_world()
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
            self.face_count = 0
            self.game_people = set()
            self.motion_at = self.poked_at = 0
            self.memory_opening = False
            self.life, self.newborn, self.first_face_pending, self.reunion = None, False, False, None
            self.lifecycle_variant = None
        if bench_ended:
            self.bench.save()
        if c:
            try:
                if c.conn.state == c.conn.CONNECTED:
                    c.stop_all_motors()
                    c.disconnect()
                    time.sleep(.3)
                c.stop()
            except Exception:
                pass

    def close(self):
        self.disconnect()
        worker = self.lifecycle_worker
        if worker and worker.is_alive() and worker is not threading.current_thread():
            worker.join(timeout=12)
        if self.phase != 'disconnected':
            self._disconnect_now()
        self.closed.set()
        self.watchdog.join(timeout=1)
        self.bench.save()
        self.progress.close()
        self.memoire.close()
        worker = self.navigation_worker
        if worker and worker is not threading.current_thread() and worker.is_alive():
            worker.join(timeout=1)
        self.event_journal.close()
