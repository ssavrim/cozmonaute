"""Faces: detections, focus and learning a face.

Part of RobotSession; conventions in cozmonaute/session/__init__.py.
"""

import math
import time
from ..protection import Refusal
from ..memoire import MemoryClosed
from .. import i18n
from ..i18n import _, N_
from .common import RobotError


class FacesMixin:
    """Faces: detections, focus and learning a face."""

    def _init_faces_state(self):
        self.vision = None
        self.faces = []
        self.face_names = None
        self.face_width = 1
        self.face_time = 0.0
        self.face_capture_at = 0.0
        self.face_name = None
        self.last_face_seen_at = 0.0
        self.last_face_event_at = 0.0
        self.people_seen = {}               # face label -> last time recognized in view (RAM, this connection)
        self.face_count = 0                 # faces in the latest frame
        self.enrolling = False              # a face is being learned (B3)
        self.face_registry_generation = 0   # clearing faces invalidates any enrollment still collecting samples
        self.motion_at = 0.0
        self.face_follow_until = 0.0       # turn the body toward the face in view until then
        self.face_sizes = []               # (time, width fraction) of the largest face, recent
        self.face_close_at = None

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
                # Detection can stop the search before _search_tick sees the face.
                self._end_goal('searching', 'completed', 'face_detected')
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
