"""Hand actions: reaching a hand, high fives, signs and hand commands.

Part of RobotSession; conventions in cozmonaute/session/__init__.py.
"""

import math
import time
from .. import gaze_decisions
from .. import hand_gestures, sign_recognition, colors
from ..i18n import _
from .common import RobotError
from .limits import (PROVISIONAL_HAND_FRESH_S, PROVISIONAL_SIGN_HEAD_NUDGE_DEG, PROVISIONAL_SIGN_PAUSE_S,
                     PROVISIONAL_HAND_MOVE_MMPS, PROVISIONAL_HAND_MOVE_S, PROVISIONAL_HAND_TURN_S,
                     PROVISIONAL_HAND_LIFT_MM, PROVISIONAL_HAND_LIFT_SPEED, PROVISIONAL_HAND_LIFT_LEASE_S,
                     PROVISIONAL_HIGH_FIVE_TIMEOUT_S, PROVISIONAL_HIGH_FIVE_SETTLE_S, PROVISIONAL_HIGH_FIVE_ACCEL,
                     PROVISIONAL_HIGH_FIVE_GYRO, PROVISIONAL_ENROLL_TIMEOUT_S, PROVISIONAL_SIGN_CONFIRM_S)


class HandActionsMixin:
    """Hand actions: reaching a hand, high fives, signs and hand commands."""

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
        self._end_goal('high_five', 'completed' if happy else 'failed', 'contact' if happy else 'no_contact')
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
            from ..reactive_face import ReactiveFace
            self.reactive_face = ReactiveFace(c)
        if self.reactive_face is not None:
            self.reactive_face.set_gaze({'parameters': gaze_decisions.face_parameters((.5, .35))}, now)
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
                self.command('stop', {}, _stop_source='sign')
                self.brain.reason = _('Stop requested by a sign')
            elif self._hand_cooldown('sign:' + result.label, now):
                self.hand_events['sign'] = row['action']
        elif result.status == 'uncertain':
            self.sign_pending = {'label': result.candidate, 'action': row['action'],
                                 'owner': self._current_hand_owner(now), 'until': now + PROVISIONAL_SIGN_CONFIRM_S}
            self.mains_status['confirmation'] = result.confirmation

    def _sign_action(self, c, now, action):
        if action in ('STOP', 'FINI'):
            self.command('stop', {}, _stop_source='sign')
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
                self._social_reaction(self.hand_last_reaction, c, now)
        elif action in ('OUI', 'NON'):
            if self.sign_question is not None:
                self.sign_question = None
                self._companion_react('sign_yes' if action == 'OUI' else 'sign_no', c, now)
        else:
            reaction = {'BONJOUR': 'sign_greet', 'JOUER': 'sign_play', 'BRAVO': 'sign_praise'}.get(action)
            if reaction:
                self.hand_last_reaction = reaction
                self._social_reaction(reaction, c, now)
                if action == 'JOUER':
                    self.sign_question = 'jouer'
            else:
                self._event(_('Sign recognised'))

    def _enrollment_owner(self, data):
        name = data.get('person') or data.get('owner') or self.face_name
        if not isinstance(name, str) or not name.strip():
            raise ValueError(_('Name the person giving consent.'))
        from ..memory import person_subject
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
            label = colors._name(label)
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
                        sign_recognition.validate_demonstration(burst)
                    else:
                        hand_gestures.gesture_features(burst)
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
                    candidate = sign_recognition.SignClassifier()
                    try:
                        candidate.enroll(label, enrollment['samples'], consent=True)
                    except ValueError as exc:
                        raise ValueError(_('Sign demonstrations unusable: keep only one person facing the camera and do the learning again.')) from exc
                    combined = candidate.to_dict()
                    for row in self.hand_templates.values():
                        if row['kind'] == 'sign' and row['owner'] == owner and row['label'] != label:
                            combined['templates'].update(row['landmarks']['templates'])
                    enrollment['candidate'] = sign_recognition.SignClassifier.from_dict(combined)
            else:
                model = {'gesture': hand_gestures.GestureClassifier, 'sign': sign_recognition.SignClassifier}[kind]()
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
