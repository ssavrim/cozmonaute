"""Handlers of the final command dispatch of RobotSession._command.

RobotSession._command runs an ordered pipeline (early routes, voice tick, lock-free Stop, resume, stop-latch
refusals, planner stop, hands routes, game aliases, navigate, unlocked preparation, then under self.lock the
activity guards and the lifecycle cancel). Only its last step is a flat dispatch: it looks the action up in
COMMAND_HANDLERS and calls the handler with the session lock held, after every guard. The guards stay in
_command, in their order: tests/integration/test_command_contract.py pins their outcomes.

Handlers raise ValueError for bad input and RobotError for state refusals (the HTTP layer maps both). They
return None, except _cmd_enroll_face, which returns the enrollment tuple _command finishes outside the lock.

Part of RobotSession; conventions in cozmonaute/session/__init__.py.
"""

from typing import NamedTuple
import math
import time
from ..cube_game import CubeReactionGame
from ..cube_slots import free_slot
from .. import speech_development
from ..memory import MemoryClosed
from ..event_journal import Level
from ..i18n import _
from .common import RobotError


class CommandContext(NamedTuple):
    """Values _command prepared before dispatch (some outside the session lock)."""
    user: bool                           # an explicit user request (False for the companion and internal calls)
    plan: object = None                  # compiled program for program_start
    audio: object = None                 # PCM for voice/speech
    clip: object = None                  # prepared clip for animation (and creation_play, played as animation)
    early_stop_confirmed: object = None  # Stop only
    stop_confirmed: object = None        # Stop only


class CommandsMixin:
    """Handlers of the final command dispatch of RobotSession._command.

    To add a command:
    1. write _cmd_<action>(self, action, c, data, ctx) below: c is the robot client, data the request payload
       and ctx the CommandContext; it runs under self.lock, connected, with fresh telemetry, after every guard;
    2. map the action to the method name in COMMAND_HANDLERS;
    3. decide whether Stop must refuse it while latched (STOP_LATCHED_ACTIONS) and whether it interrupts a wake
       or sleep transition (INTERRUPTING_ACTIONS); actions that need preparation outside the lock (like plan,
       audio or clip) get it in _command and a CommandContext field;
    4. add the action to the golden master in tests/integration/test_command_contract.py.
    """
    # Method names (not functions) so patch.object(session, '_cmd_x') and subclass overrides work.
    COMMAND_HANDLERS = {
        'called_by_name': '_cmd_called_by_name', 'drive': '_cmd_drive', 'drive_off_charger': '_cmd_drive_off_charger',
        'return_to_charger': '_cmd_return_to_charger', 'find_charger': '_cmd_find_charger',
        'dock_cube': '_cmd_dock_cube', 'cube_play': '_cmd_cube_play', 'put_down_cube': '_cmd_put_down_cube',
        'stop': '_cmd_stop', 'head': '_cmd_head', 'lift': '_cmd_lift', 'camera': '_cmd_camera', 'vision': '_cmd_vision',
        'autonomy': '_cmd_autonomy', 'search': '_cmd_search', 'companion': '_cmd_companion',
        'companion_settings': '_cmd_companion_settings', 'enroll_face': '_cmd_enroll_face',
        'clear_faces': '_cmd_clear_faces', 'voice': '_cmd_voice_or_speech', 'speech': '_cmd_voice_or_speech',
        'volume': '_cmd_volume', 'voice_variant': '_cmd_voice_variant', 'cubes_diagnostic': '_cmd_cubes_diagnostic',
        'cube_connect': '_cmd_cube_connect', 'program_start': '_cmd_program_start', 'game_play': '_cmd_game_play',
        'game_start': '_cmd_game_start', 'cube_lights': '_cmd_cube_colour', 'cube_color': '_cmd_cube_colour',
        'cube_blink': '_cmd_cube_blink', 'animation': '_cmd_animation', 'lights': '_cmd_lights',
        'fist_bump_ack': '_cmd_fist_bump_ack',
    }
    # Refused while Stop is latched (with any action ending in _start, _enroll_sample or _enroll_finish,
    # and companion/autonomy/search unless they switch it off).
    STOP_LATCHED_ACTIONS = ('drive', 'head', 'lift', 'animation', 'creation_play', 'navigate', 'called_by_name',
                            'drive_off_charger', 'return_to_charger', 'find_charger', 'dock_cube', 'cube_play',
                            'put_down_cube', 'game_play', 'game_ready', 'game_color', 'enroll_face', 'cubes_diagnostic',
                            'colour_learn', 'fist_bump_ack')
    # Interrupt a wake or sleep transition (and cancel a pending wake or sleep after a put-down).
    INTERRUPTING_ACTIONS = ('drive', 'stop', 'head', 'lift', 'animation', 'speech', 'voice', 'search',
                            'drive_off_charger', 'return_to_charger', 'find_charger')

    def _cmd_called_by_name(self, action, c, data, ctx):
        if not self.brain.enabled:
            raise RobotError(_('Wait for the companion to resume to call Cozmo by his name.'))
        now = time.monotonic()
        self.name_called_at = now
        if self.lifecycle == 'asleep':
            self._start_lifecycle('wake', c)
        self._brain_tick(now)

    def _cmd_drive(self, action, c, data, ctx):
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

    def _cmd_drive_off_charger(self, action, c, data, ctx):
        self._start_charger_exit(c, time.monotonic())

    def _cmd_return_to_charger(self, action, c, data, ctx):
        self._go_home(c, time.monotonic())

    def _cmd_find_charger(self, action, c, data, ctx):
        # ``visual`` forces the camera search even when odometry knows the charger.
        self._go_home(c, time.monotonic(), visual=bool((data or {}).get('visual')))

    def _cmd_dock_cube(self, action, c, data, ctx):
        self._start_fw_dock(c, data)

    def _cmd_cube_play(self, action, c, data, ctx):
        if self.enrolling:
            raise RobotError(_('Cozmo is learning a face: wait a moment.'))
        reason = self._start_cube_play(c, time.monotonic(), game=data.get('game'))
        if reason is not None:
            raise RobotError(reason)

    def _cmd_put_down_cube(self, action, c, data, ctx):
        self._stop_companion(_('Putting the cube down'))
        self._start_put_down(c)

    def _cmd_stop(self, action, c, data, ctx):
        self._stop_fw_dock(_('stop requested'))
        self._stop_game(_('Stop requested.'))
        self._stop_search(_('Stop requested'))
        self._stop_companion(_('Stop requested'), keep_wanted=False, restore_hand_lift=False)
        self.companion_busy_until = self.companion_resume_after = 0.0
        self.autonomy = False
        self.drive_deadline = 0
        if not ctx.early_stop_confirmed or not ctx.stop_confirmed:
            raise RobotError(_('Motor stop not confirmed.'))

    def _cmd_head(self, action, c, data, ctx):
        self._stop_search(_('Manual driving'))
        self._stop_companion(_('Manual driving'))
        self.companion_resume_after = time.monotonic() + 2.0
        self.autonomy = False
        self._require_motion(self.motion.head('interface', c, math.radians(self._number(data, 'degrees', -25, 44))))

    def _cmd_lift(self, action, c, data, ctx):
        self._stop_search(_('Manual driving'))
        self._stop_companion(_('Manual driving'))
        self.companion_resume_after = time.monotonic() + 2.0
        self._require_motion(self.motion.lift('interface', c, self._number(data, 'mm', 32, 92)))
        self.cube_carried = self.cube_put_down_due = False      # the user has taken over the lift

    def _cmd_camera(self, action, c, data, ctx):
        if type(data.get('enabled')) is not bool:
            raise ValueError(_('Invalid camera value.'))
        if ctx.user:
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

    def _cmd_vision(self, action, c, data, ctx):
        if type(data.get('enabled')) is not bool:
            raise ValueError(_('Invalid vision value.'))
        if ctx.user:
            self._companion_control_preference(action, data['enabled'])
        if data['enabled'] and self.vision is None:
            from ..vision import FaceVision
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

    def _cmd_autonomy(self, action, c, data, ctx):
        if type(data.get('enabled')) is not bool or (data['enabled'] and not self.vision):
            raise ValueError(_('Turn on face detection before following.'))
        if ctx.user:
            self._companion_control_preference(action, data['enabled'])
        self.autonomy = data['enabled']
        if not self.autonomy:
            self._stop_search(_('Following turned off'))
            self._stop_companion(_('Following turned off'))
        else:
            self.search_reason = None

    def _cmd_search(self, action, c, data, ctx):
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
            self._stop_explore(_('Exploration interrupted'))
            self.motion.halt(c)
            self.drive_deadline = 0
            self.search_wheels_active = False
            self.searching = True
            self.search_motion_origin = 'interface' if ctx.user else 'compagnon'
            self.search_started = now
            self.search_next_wheels = now
            self.search_step = 0
            self.search_head_raised = False
            self.search_reason = None
        else:
            if ctx.user:
                self._companion_control_preference(action, False)
            self._stop_search(_('Search stopped'))
            self._stop_companion(_('Search stopped'))
        if data['enabled'] and ctx.user:
            self._companion_control_preference(action, True)

    def _cmd_companion(self, action, c, data, ctx):
        # Legacy activation clients remain accepted; companion mode is automatic.
        if type(data.get('enabled')) is not bool:
            raise ValueError(_('Invalid companion mode value.'))
        if data['enabled']:
            self.companion_wanted = True
            if self.lifecycle == 'asleep':
                self._start_lifecycle('wake', c)
            else:
                self._companion_resume_tick(time.monotonic())

    def _cmd_companion_settings(self, action, c, data, ctx):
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

    def _cmd_enroll_face(self, action, c, data, ctx):
        if not self.vision:
            raise ValueError(_('Turn on face detection.'))
        from ..face_registry import FaceRegistry
        FaceRegistry.check_name(data.get('name'))
        if self.enrolling:
            raise RobotError(_('Cozmo is already learning a face: wait a moment.'))
        enrolling = (self.vision, self.connection_generation, self.face_registry_generation,
                     *self._start_study(c, time.monotonic()))
        self.enrolling = True
        return enrolling

    def _cmd_clear_faces(self, action, c, data, ctx):
        if self.vision:
            registry = self.vision.registry
        else:
            from ..face_registry import FaceRegistry
            import cv2
            registry = FaceRegistry(cv2)
        self.face_registry_generation += 1
        self._forget_hand_people()
        registry.clear()
        self.vocabulary = speech_development.Vocabulary(tuple(word for word in self.vocabulary.words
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

    def _cmd_voice_or_speech(self, action, c, data, ctx):
        c.enable_animations(True)
        self.motion.audio('interface' if ctx.user else 'compagnon', c, ctx.audio)
        # Any clip started meanwhile would cut the sound (it clears the queue): the
        # companion waits for its end before its next reaction.
        audio_until = time.monotonic() + len(ctx.audio) / 30 + .3
        self.companion_busy_until = max(self.companion_busy_until, audio_until)
        if ctx.user:
            self._moteur_user_audio_until = max(self._moteur_user_audio_until, audio_until)

    def _cmd_volume(self, action, c, data, ctx):
        percent = data.get('percent')
        if isinstance(percent, bool) or not isinstance(percent, int) or not 0 <= percent <= 100:
            raise ValueError(_('The volume must be a whole number between 0 and 100.'))
        c.set_volume((percent * 65535 + 50) // 100)
        self.volume_percent = percent

    def _cmd_voice_variant(self, action, c, data, ctx):
        variant = data.get('voice')
        self.media.speech.parse(variant)            # ValueError : voix inconnue
        refusal = self.media.voice_refusal(variant)
        if refusal:
            raise ValueError(refusal)
        self.voice_variant = variant
        from ..voice import save_choice
        save_choice(variant)

    def _cmd_cubes_diagnostic(self, action, c, data, ctx):
        if not ctx.user:
            raise RobotError(_('The three-cube check must be requested explicitly.'))
        self._start_cubes_diagnostic(time.monotonic())

    def _cmd_cube_connect(self, action, c, data, ctx):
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

    def _cmd_program_start(self, action, c, data, ctx):
        cube = None
        # Legacy API callers may still bind an unnumbered program to a slot.
        legacy_cube = data.get('object_id')
        if ctx.plan.cube_required and legacy_cube is not None and ctx.plan.cube_numbers == {None}:
            if type(legacy_cube) is not int or legacy_cube not in self.cube_connections:
                raise RobotError(_('Cube unavailable. Shake it, then run the sequence again.'))
            cube = (legacy_cube, self.cube_connections[legacy_cube]['factory_id'])
        now = time.monotonic()
        search_face = ctx.plan.uses('search_face')
        if ctx.plan.uses('speech') and not self.media.speech_available():
            raise RobotError(_('Install eSpeak NG or a Piper voice (Settings, Voice tab) for sequences that make Cozmo speak.'))
        problem = self._program_problem(now, ctx.plan, cube, camera_start=search_face,
                                        check_cube=bool(cube), starting=True)
        if problem:
            self.program.refuse(ctx.plan, problem)
            self._event(problem, level=Level.WARN)
            raise RobotError(problem)
        if search_face:
            if self.vision is None:
                from ..vision import FaceVision
                self.vision = FaceVision(self._on_detection)
            if not self.camera_enabled:
                self._set_camera(c, True)
        self._stop_search(_('Programmed sequence'))
        self._stop_companion(_('Programmed sequence'))
        self.autonomy = False
        c.cancel_anim()
        self.motion.halt(c)
        self.drive_deadline = 0
        self.program.start(ctx.plan, time.monotonic(), cube)
        if ctx.plan.cube_required and cube is None:
            self.cube_connect_pending = None
            self._release_cube_reservations()
            self.program.preparation = {'deadline': now + self.GAME_PREPARATION_S, 'lights': []}
        self._event(_('Sequence started: {name}', name=ctx.plan.name))
        self._program_tick(time.monotonic())
        if self.program.state == 'failed':
            raise RobotError(self.program.reason)

    def _cmd_game_play(self, action, c, data, ctx):
        self._prepare_game(data.get('name'), time.monotonic(), data.get('level', 'auto'))

    def _cmd_game_start(self, action, c, data, ctx):
        if not self.game_preparation or self.game_preparation['state'] != 'ready' or ctx.user:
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

    def _cmd_cube_colour(self, action, c, data, ctx):
        object_id = data.get('object_id')
        if isinstance(object_id, bool) or not isinstance(object_id, int) or object_id not in self.cube_connections:
            raise RobotError(_('Cube not connected.'))
        if self.cube_play is not None and object_id == self._target_cube_id():
            raise RobotError(_("This cube is used by the companion's game: stop it before changing its colour."))
        from ..cube_lights import COLORS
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

    def _cmd_cube_blink(self, action, c, data, ctx):
        object_id = data.get('object_id')
        if isinstance(object_id, bool) or not isinstance(object_id, int) or object_id not in self.cube_connections:
            raise RobotError(_('Cube not connected.'))
        self._cube_blink(object_id, time.monotonic())

    def _cmd_animation(self, action, c, data, ctx):
        self._stop_search(_('Animation started'))
        self._stop_companion(_('Companion mode interrupted by an animation'))
        self.autonomy = False
        self.motion.halt(c)
        self.drive_deadline = 0
        c.enable_animations(True)
        # Studio/interface playback is not the formal charger exit: on the
        # charger the wheel track is stripped, the rest plays whole.
        self._require_motion(self.motion.play_clip('interface', c, self._charger_calm_clip(c, ctx.clip)))
        self.companion_resume_after = time.monotonic() + max(ctx.clip.keyframes, default=0) / 1000.0 + .3

    def _cmd_lights(self, action, c, data, ctx):
        from pycozmo import lights
        light = {'red': lights.red_light, 'green': lights.green_light,
                 'blue': lights.blue_light, 'white': lights.white_light,
                 'off': lights.off_light}.get(data.get('color'))
        if light is None:
            raise ValueError(_('Unknown colour.'))
        c.set_all_backpack_lights(light)
