"""Hand perception: camera frames, hand models, gestures, signs and colours.

Part of RobotSession; conventions in cozmonaute/session/__init__.py.
"""

import threading
import time
from collections import deque
from ..memory import MemoryClosed
from ..event_journal import Level
from .. import hand_gestures, sign_recognition, colors
from ..i18n import _
from .limits import (PROVISIONAL_HAND_FPS, PROVISIONAL_HAND_ENROLL_FPS, PROVISIONAL_HAND_FRESH_S,
                     PROVISIONAL_HAND_ACTIVITY_S, PROVISIONAL_HAND_CAMERA_SETTLE_S, PROVISIONAL_HAND_REST_MM,
                     PROVISIONAL_COLOUR_CAMERA_SETTLE_S, PROVISIONAL_HAND_CONFIDENCE, PROVISIONAL_HAND_CURIOSITY,
                     PROVISIONAL_HAND_ABORT_SPEED, PROVISIONAL_HAND_COOLDOWN_S, PROVISIONAL_HAND_HABITUATION,
                     PROVISIONAL_HAND_SHAKEN_S, PROVISIONAL_COLOUR_COOLDOWN_S, PROVISIONAL_COLOUR_SCAN_S,
                     PROVISIONAL_COLOUR_MIN_CAMERA_FPS, PROVISIONAL_COLOUR_CAMERA_WINDOW_S,
                     PROVISIONAL_COLOUR_RATE_MIN_SPAN_S, PROVISIONAL_CAMERA_GAP_S, PROVISIONAL_COLOUR_HAND_REGION,
                     PROVISIONAL_HAND_FRAME_WAIT_S, PROVISIONAL_ENROLL_MAX_FRAMES)


class HandsMixin:
    """Hand perception: camera frames, hand models, gestures, signs and colours."""

    CAMERA_BURST_S = 4.0
    CAMERA_PAUSE_S = 12.0
    CAMERA_VIEW_COLOUR_S = 4.0          # keep the colour stream while someone is watching the image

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
        self.hand_stop_hold = hand_gestures.StillPalmStop()
        self.hand_tracker = hand_gestures.GestureTracker()
        self.hand_debounce = hand_gestures.HoldDebouncer(hand_gestures.PROVISIONAL_GESTURE_HOLD_S)
        self.sign_segmenter = sign_recognition.SigningSegmenter()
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
        self.hand_stop_hold = hand_gestures.StillPalmStop()
        self.hand_tracker = hand_gestures.GestureTracker()
        self.hand_debounce = hand_gestures.HoldDebouncer(hand_gestures.PROVISIONAL_GESTURE_HOLD_S)
        self.sign_segmenter = sign_recognition.SigningSegmenter()
        self._end_goal('high_five', 'stopped', 'hand_activity_cleared')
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
            self.colour_books = {r['owner']: colors.ColourVocabulary.from_dict(r['statistiques'])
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
        from ..hand_landmarks import HandDetector
        import cv2
        cv2.setNumThreads(1)
        return HandDetector(tracking=True, min_interval=0.0)

    def _camera_activity(self):
        """Under the session lock, only undo a pause we initiated."""
        self.camera_idle_since = None
        if (self.camera_paused_until is not None and self.lifecycle == 'awake'
                and self.phase == 'connected' and self.client is not None
                and 'camera' not in self.companion_disabled_controls):
            # Restore the pre-pause stream independently of companion or motion permission.
            self._restore_camera(self.client)

    def _camera_can_rest(self, now):
        # Reuse the companion's ownership, playback, link and transition checks.
        return (self.companion_wanted and not self.motion.stop_latched
                and self.brain.enabled and self.brain.state in ('observing', 'idle')
                and not self.camera_continuous and not self.life_paused
                and now - self.camera_viewed_at >= self.CAMERA_VIEW_COLOUR_S
                and not self.camera_colour and not self._hand_owns_motion()
                and now >= self.hand_active_until and not self.hand_seen
                and not self.hand_worker_lock.locked()
                and not self._face_in_view(now) and not self._current_gaze_follower(now)
                and self.sign_pending is None and self.sign_question is None
                and now >= max(self.name_look_until, self.name_focus_until, self._companion_body_until)
                and self.follow_lease is None and now >= self.object_follow_until
                and now - self.motion_at >= self.CAMERA_BURST_S
                and not (self.gaze_motion and now - self.gaze_motion[1] < self.CAMERA_BURST_S)
                and not (self.gaze_cube and now - self.gaze_cube[1] < self.CAMERA_BURST_S)
                and not (self.cube_seen and now - self.cube_seen['at'] < self.CAMERA_BURST_S)
                and self.explore is None and self.cube_search is None and self.cube_play is None
                # Original freeplay is camera-driven: never sleep through a
                # pending/active reaction or a connected cube not yet seen,
                # unless the battery is low. Ordinary queued freeplay does
                # not hold the camera awake on its own.
                and not (self.moteur is not None
                         and not 0 < self.client.battery_voltage < self.low_battery_voltage
                         and (self.moteur.active or self._moteur_build or self._moteur_cube
                              or any(event.rank >= 40 for event in self.moteur.pending)
                              or self.cube_connections and not (
                                  self.cube_seen and now - self.cube_seen['at'] < 8)))
                and not self.cube_look_wanted and now >= self.cube_glance_until
                and self.meeting_channel is None and self.motion.active is None
                and not self.client.robot_status & (0x8 | 0x20)
                and not self._companion_resume_blockers(now, include_running=True))

    def _camera_duty_tick(self, now):
        if (self.phase != 'connected' or self.client is None or self.lifecycle != 'awake'
                or 'camera' in self.companion_disabled_controls
                or (not self.camera_enabled and self.camera_paused_until is None)):
            self.camera_idle_since = None
            return
        if not self._camera_can_rest(now):
            self._camera_activity()
        elif self.camera_paused_until is not None:
            if now >= self.camera_paused_until:
                self._camera_activity()
                if self.camera_enabled:
                    self.camera_idle_since = now
        elif self.camera_idle_since is None:
            self.camera_idle_since = now
        elif now - self.camera_idle_since >= self.CAMERA_BURST_S:
            try:
                self._set_camera(self.client, False)
            except Exception:
                # A failed power saving attempt must not cancel companion activity.
                self.camera_idle_since = now
                return
            self.camera_paused_until = now + self.CAMERA_PAUSE_S
            self.image = self.raw_image = self.gaze_previous = None

    def _wake_camera(self, client):
        if (self.companion_wanted and not self.motion.stop_latched
                and 'camera' not in self.companion_disabled_controls):
            self._restore_camera(client)

    def _restore_camera(self, client):
        self.camera_paused_until = None
        try:
            self._set_camera(client, True)
        except Exception:
            self._event(_('Camera unavailable after waking'), level=Level.WARN)

    def _set_camera(self, c, enabled, *, color=False):
        """Keep the requested wire mode and its measurement window in one place."""
        enabled = bool(enabled and self.lifecycle != 'asleep' and 'camera' not in self.companion_disabled_controls)
        colour = bool(enabled and color)
        changed = self.camera_enabled != enabled or self.camera_colour != colour
        if colour:
            c.enable_camera(enabled, color=True)
        else:
            c.enable_camera(enabled)
        self.camera_enabled, self.camera_colour = enabled, colour
        self.camera_idle_since = self.camera_paused_until = None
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
            books = {person: colors.ColourVocabulary.from_dict(book.to_dict())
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
            frame = sign_recognition.SignFrame(tuple(hands), box, frontal, at, people_count=self.face_count)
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
            classifier = hand_gestures.GestureClassifier.from_dict(gesture_model)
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
            sign_result = sign_recognition.SignClassifier.from_dict(combined).recognize(burst)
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
            if (region[2] - region[0]) * (region[3] - region[1]) < colors.PROVISIONAL_MIN_PIXELS:
                region = None
        sample = colors.sample_region(rgb, region) if rgb is not None and (pending_colour or (scan and books)) else None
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
                self.command('stop', {}, _stop_source='gesture')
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
                    if buffer and at - buffer[-1].captured_at > sign_recognition.PROVISIONAL_MAX_FRAME_GAP_S:
                        buffer.clear()
                    buffer.append(frame if enrollment['kind'] == 'sign' else hand)
                    # UI latency must not retain an overlong first burst forever.
                    while buffer and (len(buffer) > PROVISIONAL_ENROLL_MAX_FRAMES
                            or at - buffer[0].captured_at > sign_recognition.PROVISIONAL_MAX_BURST_S):
                        buffer.pop(0)
                return
            if pending_colour and sample is not None and pending_colour is self.colour_pending:
                target = self.colour_books.get(pending_colour['owner'], colors.ColourVocabulary())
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
            addressed = sign_recognition.addressed_to_cozmo(frame)
            offer = state.approaching or state.high_five_ready or (
                hand and (state.static or hand_gestures.static_gesture(hand)) in ('open_palm', 'fist')
                and hand_gestures.PROVISIONAL_LIFT_REGION[1] <= (hand.box[1] + hand.box[3]) / 2
                    <= hand_gestures.PROVISIONAL_LIFT_REGION[3])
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
            self._end_goal('hand_move_until', 'stopped', 'move_cancelled')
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
            if now >= self.hand_move_until:
                self._end_goal('hand_move_until', 'completed', 'movement_window_elapsed')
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
