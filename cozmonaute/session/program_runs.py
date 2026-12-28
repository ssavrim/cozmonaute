"""Programmed sequences: checks, steps, speech, media recovery, cleanup.

Part of RobotSession; conventions in cozmonaute/session/__init__.py.
"""

import math
import threading
import time
from ..programs import ProgramRun, MAX_SECONDS
from ..event_journal import Level
from ..i18n import _


class ProgramRunsMixin:
    """Programmed sequences: checks, steps, speech, media recovery, cleanup."""

    PROGRAM_MEDIA_QUIET_S = 2.0  # Conservative idle confirmation, not a measured hardware latency.

    def _init_program_runs_state(self):
        self.program = ProgramRun()
        self.program_media_quiet_since = None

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
        if self.program.state == 'finished' and self.motion.speaking(c):
            # A normal end lets the robot finish the sentence; Stop and failures still cut it.
            return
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
            from ..studio_cubes import restore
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
                    if self.motion.audio('sequence', self.client, audio) is not None:
                        self._stop_program(_('Stop requested.'))
                        return
                    self.program.current_detail['synthesizing'] = False
                    # The step ends when the robot has played the sentence (motion.speaking); this
                    # deadline only bounds a robot that never reports it.
                    self.program.deadline = time.monotonic() + len(audio) / 30 * 1.25 + 3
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
            from ..studio_cubes import tick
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
                elif op == 'speech':
                    if not self.motion.speaking(c):
                        self._complete_program_step('audio_played' if self.motion.speech_ended == 'played'
                                                    else 'elapsed')
                    elif now >= self.program.deadline:
                        self._complete_program_step('elapsed')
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
                clip = self.media.build_animation(step['name'], motion=False, **self.media.measured_pose(c))
                self._require_motion(self.motion.play_clip('sequence', c, self._charger_calm_clip(c, clip)))
                self.program.deadline = now + 2.5
            elif op == 'sound':
                c.enable_animations(True)
                self._require_motion(self.motion.audio('sequence', c, self.media.decode_voice(step['name'])))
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
