"""Cube activities: watching cubes, cube search and cube play.

Part of RobotSession; conventions in cozmonaute/session/__init__.py.
"""

from dataclasses import replace
import math
import os
import threading
import time
from ..protection import OBSERVATION_MAX_AGE_S
from ..games import CacheCacheGame
from .. import gaze_decisions
from ..i18n import _
from ..world_model import CUBES
from ..navigation import angle
from .common import RobotError


class CubeActivitiesMixin:
    """Cube activities: watching cubes, cube search and cube play."""

    # --- Cubes seen by the camera, and playing with them -------------------
    CUBE_WATCH_PERIOD = 1.5
    CUBE_GLANCE_PERIOD = 12.0
    # Original freeplay scans the table far more often than the legacy
    # companion: a cube sighting expires after 8 s, so the head must come
    # back down before that, low enough for a cube close to the lift.
    CUBE_GLANCE_PERIOD_ORIGINAL = 6.0
    CUBE_GLANCE_HEAD_DEG = -12.0
    CUBE_GLANCE_TOLERANCE_DEG = 4.0
    CUBE_GLANCE_HOLD_S = 3.4
    CUBE_GLANCE_SETTLE_S = .8          # head travel before a lowered look
    CUBE_FRAME_MAX_AGE_S = 1.0
    CUBE_SIDE_FACES = ('_FRONT', '_BACK', '_LEFT', '_RIGHT')
    CUBE_HALF_MM = 22.0

    def _init_cube_activities_state(self):
        self.cube_seen = None              # {'at', 'xy', 'name', 'distance'}: latest cube from the camera
        self.cube_look_at = 0.0            # when the latest cube look finished (seen or not)
        self.cube_look_capture_at = 0.0
        self.cube_watch_worker = None
        self.cube_watch_next = 0.0
        self.cube_look_wanted = False      # the cube game asks for a look now
        self.cube_look_not_before = 0.0    # a wanted look waits for a frame taken after this
        self.cube_play = None
        self.cube_play_target = None       # object id locked at start: lights, taps and pickups refer to it
        self.cube_play_verified = False    # the task succeeded on that very cube (radio proof)
        self.cube_play_tap_at = 0.0        # last tap of the locked cube (any cube while none is locked)
        self.cube_play_last_game = None
        self.cube_play_nav = None          # navigation run id started by the cube game
        self.cube_play_tap_seen = 0.0
        self.cube_play_pickup_at = None
        self.cube_carried = False          # a cube may be on the lift (original engine only)
        self.cube_put_down_due = False     # put it down once safe; never armed by Stop
        self.cube_glance_until = 0.0       # head lowered to look at the table for cubes
        self.cube_glance_next = 0.0
        self.cube_glance_from = None       # head angle (rad) before it was lowered for cubes
        from collections import Counter, deque
        self.look_counts = Counter()
        self.look_recent = deque(maxlen=20)
        self.cube_looks = 0
        self.cube_search = None            # turning in place looking for a cube
        self.cube_look_error = None
        self.cube_look_timing = None       # {'frame_age_s', 'detect_s'} of the latest detection

    def _look_code(self, code):
        self.look_counts[code] += 1
        self.look_recent.append(code)

    def _cube_watch_tick(self, now):
        c = self.client
        if (c is None or not (self.learning_mode or self.brain.enabled or self.game.active and self.game_name == 'cache_cache')
                or self.lifecycle != 'awake'
                or self.enrolling or self._hand_owns_motion()
                or self.docking is not None or self.charger_search is not None or self.charger_exit is not None
                or self.fw_dock is not None
                or (self.cube_watch_worker is not None and self.cube_watch_worker.is_alive())
                or (now < self.cube_watch_next and not self.cube_look_wanted)):
            return
        if not self.camera_enabled or self.raw_image is None or self._marker_catalog_loaded() is None:
            self.cube_watch_next = now + self.CUBE_WATCH_PERIOD
            self.cube_look_wanted = False
            # A live search also wakes a duty-cycle pause: that is transient, never a camera-off.
            woken = bool((self.cube_connections or self._episode_live('reacquire_cube'))
                         and self.camera_paused_until is not None)
            if woken:
                # A connected cube that was never seen is exactly what the
                # camera duty cycle must not sleep through; this only undoes
                # a pause we initiated, never a user camera-off.
                self._camera_activity()
            code = ('camera_paused' if not self.camera_enabled else
                    'no_image' if self.raw_image is None else 'catalog_unavailable')
            self._episode_look_unavailable(code, woken=woken)
            return self._look_code(code)
        pose = self._navigation_pose()
        if (pose is None
                or self.raw_image_reference is not None and self.raw_image_reference != self.pose_reference
                or self.raw_image_pose is not None and self.raw_image_pose.origin_id != pose.origin_id):
            self.cube_watch_next = now + self.CUBE_WATCH_PERIOD
            self.cube_look_wanted = False
            self._episode_look_unavailable('pose_mismatch')
            return self._look_code('pose_mismatch')
        # Head raised (following a face): cubes on the table are out of view. Glance down now and then.
        # At 8 degrees a cube closer than ~19 cm is already below the frame;
        # original freeplay therefore glances whenever the head is above the
        # glance target, every 6 s, and refreshes a sighting before its 8 s
        # freshness window closes.
        original = self.moteur is not None
        # With a face in view the glance stays occasional, as in Socialize;
        # alone, original freeplay scans the table at full cadence.
        social = original and self._face_in_view(now)
        head_deg = math.degrees(c.head_angle.radians)
        glance_due = now >= self.cube_glance_next
        # Original mode: anything clearly above the glance target is lowered;
        # at -6.6 degrees a cube by the lift stayed cut at the frame edge (2026-12-18).
        glance_above = self.CUBE_GLANCE_HEAD_DEG + self.CUBE_GLANCE_TOLERANCE_DEG if original and not social else 8
        if (self.learning_mode is None and head_deg > glance_above and glance_due
                and not self._episode_live('peekaboo')
                and self.cube_play is None and self.explore is None and self.episode_search is None
                and now >= self.object_follow_until
                and (self.cube_seen is None or now - self.cube_seen['at'] > (4 if original else 12))):
            result = self.motion.head('compagnon', c,
                                      math.radians(self.CUBE_GLANCE_HEAD_DEG if original else -5))
            if result is not None and not result:
                # A refused glance (clip lease, Stop) must not push the next
                # scan a full period away nor claim the head is down.
                self.cube_glance_next = now + self.CUBE_WATCH_PERIOD
                self.cube_watch_next = now + self.CUBE_WATCH_PERIOD
                return self._look_code('glance_refused')
            self.cube_glance_next = now + (self.CUBE_TIGHT_PERIOD if now < self.cube_tight_until
                                           else self.CUBE_GLANCE_PERIOD if social or not original
                                           else self.CUBE_GLANCE_PERIOD_ORIGINAL)
            self.cube_glance_until = now + (self.CUBE_GLANCE_HOLD_S if original else 2.5)
            self.cube_glance_from = c.head_angle.radians
            self.cube_watch_next = now + (0.8 if original else 1.0)  # look once the head is down
            return
        if (self.learning_mode is None and head_deg > 8 and self.cube_play is None and self.explore is None
                and not self.cube_look_wanted and not self.game.active):
            # Detecting markers with the head up only burns the small CPU and
            # inflates the look count; wait for the glance instead.
            self.cube_watch_next = max(now + 0.5, min(self.cube_glance_next, now + 3.0))
            self.cube_look_wanted = False
            return self._look_code('head_too_high')
        if self.cube_look_not_before and now >= self.cube_look_not_before + self.CUBE_GLANCE_HOLD_S:
            # Expired look_for_cube: disarm fully, never scan head-up later.
            self.cube_look_not_before = 0.0
            self.cube_look_wanted = False
            self.cube_watch_next = now + 1.0
            self._episode_look_missed('stale_image', now)
            return self._look_code('stale_image')
        if self.cube_look_wanted and self.cube_look_not_before:
            settle = self.cube_look_not_before
            search = self.episode_search
            limit = self.CUBE_GLANCE_HEAD_DEG if search is None else search['pitches'][search['index']]
            pitch_error = math.degrees(self.raw_image_head) - limit if self.raw_image_head is not None else math.inf
            lowered = (pitch_error <= self.CUBE_GLANCE_TOLERANCE_DEG if search is None
                       else abs(pitch_error) <= self.CUBE_GLANCE_TOLERANCE_DEG)
            if now < settle or not (self.raw_image_at and self.raw_image_at >= settle and lowered):
                if now < settle + self.CUBE_FRAME_MAX_AGE_S:
                    # look_for_cube: wait for the head to come down and for
                    # a frame captured after it did; the request stays armed.
                    return
                self.cube_look_not_before = 0.0
                self.cube_look_wanted = False
                self.cube_watch_next = now + 1.0
                self._camera_activity()
                # The episode hears why at once (no frame after settling, or
                # not at the viewpoint pitch) instead of waiting for expiry.
                fresh = bool(self.raw_image_at and self.raw_image_at >= settle)
                self._episode_look_missed('head_too_high' if fresh and not lowered else 'stale_image', now)
                return self._look_code('stale_image')
            self.cube_look_not_before = 0.0
        if self.raw_image_at and now - self.raw_image_at > self.CUBE_FRAME_MAX_AGE_S:
            # Never re-detect the same stale frame: its sighting would be
            # born expired. Wake the duty cycle and wait for a fresh frame.
            self._camera_activity()
            self.cube_watch_next = now + 1.0
            if self.cube_look_wanted:
                self._episode_look_missed('stale_image', now)
            self.cube_look_wanted = False
            return self._look_code('stale_image')
        self.cube_watch_next = now + (self.LEARNING_CUBE_LOOK_PERIOD_S if self.learning_mode else self.CUBE_WATCH_PERIOD)
        wanted, self.cube_look_wanted = self.cube_look_wanted, False
        if self.raw_image_pose is not None and self.raw_image_pose.origin_id == pose.origin_id:
            pose = self.raw_image_pose
        image, head = self.raw_image, math.degrees(self.raw_image_head if self.raw_image_head is not None else c.head_angle.radians)
        still = not self.drive_deadline and abs(pose.left_mmps) < 1 and abs(pose.right_mmps) < 1
        token, view = self._episode_search_token()
        if token is not None:
            self._episode_look_dispatched(view, self.raw_image_at)
        worker = threading.Thread(target=self._watch_cubes, daemon=True,
                                  args=(image, (pose.x_mm, pose.y_mm, pose.heading_rad), head, wanted),
                                  kwargs={'origin': pose.origin_id, 'still': still,
                                          'observed_at': self.raw_image_at, 'dispatched_at': now,
                                          'generation': self.connection_generation, 'client': c,
                                          'reference': self.pose_reference, 'episode_token': token,
                                          'episode_view': view})
        self.cube_watch_worker = worker
        worker.start()

    def _watch_cubes(self, image, pose, head, wanted, origin=None, still=False, generation=None, client=None,
                     observed_at=None, reference=None, dispatched_at=None, episode_token=None,
                     episode_view=None):
        from ..perception import detect_markers, sightings
        try:
            detection = detect_markers(self._marker_catalog, image)
            markers = [s for s in sightings(detection, pose, head, time.monotonic())
                       if s.kind == 'cube']
            side = [s for s in markers if s.name.endswith(self.CUBE_SIDE_FACES) and s.normals]
            top = [] if side else [s for s in markers if s.name.endswith('_TOP')]
            # A cube close under a lowered head shows its top marker first;
            # that still proves the cube is there, centred on the marker.
            # The world model only ever receives side faces: a top marker
            # has no side normal to offset the centre along.
            found = side or top
            error = None
        except Exception as exc:
            markers, side, found, top, error = [], [], [], [], type(exc).__name__ + ': ' + str(exc)[:80]
        debug = os.environ.get('COZMO_SEARCH_DEBUG')
        if debug:
            try:
                image.save(os.path.join(debug, f'cube-{time.time():.2f}-h{head:.0f}.png'))
            except (OSError, AttributeError):
                pass
        with self.lock:
            if generation is not None and (generation != self.connection_generation or client is not self.client):
                return
            # Generic perception is never gated on the episode: a token that no
            # longer resolves, an expired viewpoint or a latched Stop only
            # withhold the episode credit (_episode_cube_look). Under Stop the
            # sighting is still recorded; nothing here commands a motor.
            def credit(code, accepted=False):
                self._episode_cube_look(code, observed_at, accepted, episode_token, episode_view)

            if reference is not None and reference != self.pose_reference:
                credit('pose_mismatch')
                return self._look_code('pose_mismatch')
            now = time.monotonic()
            self.cube_look_at = now
            self.cube_look_capture_at = now if observed_at is None else observed_at
            self.cube_looks += 1
            self.cube_look_error = error
            rows = () if error or not isinstance(detection, dict) else detection.get('observations', ())
            matches = [r['match']['name'] for r in rows if (r.get('match') or {}).get('accepted')]
            # "Stale" describes the frame handed to the detector, not how long a
            # small CPU took to scan it: measured after detection, every look on
            # the robot host read stale while the image was 0.02 s old
            # (2026-12-18), hiding the real outcome (no marker in frame).
            started = dispatched_at if dispatched_at is not None else now
            frame_age = started - observed_at if observed_at is not None else None
            stale = frame_age is not None and frame_age >= self.GAZE_FRAME_MAX_AGE_S
            self.cube_look_timing = {'frame_age_s': None if frame_age is None else round(frame_age, 2),
                                     'detect_s': round(now - started, 2)}
            identified = {self._marker_cube(name) for name in matches}
            identified.update(self._marker_cube(s.name) for s in markers)
            moved = {name for name in identified if self._cube_moved_since(name, observed_at)}
            for name in moved:
                self.cube_stale_rejected[name] += 1
            if moved:
                markers = [s for s in markers if self._marker_cube(s.name) not in moved]
                side = [s for s in side if self._marker_cube(s.name) not in moved]
                top = [] if side else [s for s in markers if s.name.endswith('_TOP')]
                found = side or top
            if observed_at is not None and not 0 <= now - observed_at <= 8:
                credit('stale_image')
                return self._look_code('stale_image')
            for name in identified - moved - {None}:
                self.cube_marker_at[name] = max(self.cube_marker_at.get(name, -math.inf), observed_at or now)
            # A found cube must still read as seen in the diagnostics.
            code = ('detection_error' if error else
                    'seen_top' if top else 'seen' if found else
                    'stale_after_move' if moved else 'stale_image' if stale else
                    'head_too_high' if head > 8 else
                    'no_marker_candidate' if not rows else 'candidate_unmatched' if not matches else
                    'pose_rejected' if any('LIGHTCUBE' in name for name in matches) else 'matched_not_cube')
            self._look_code(code)
            self.gaze_cube = None
            if error is None and observed_at is not None and now - observed_at < self.GAZE_FRAME_MAX_AGE_S:
                rows = [row for row in detection.get('observations', ())
                        if (row.get('match') or {}).get('accepted')
                        and self._marker_cube(row['match'].get('name', '')) not in moved
                        and 'LIGHTCUBE' in row['match'].get('name', '')]
                if rows:
                    row = rows[0]
                    corners = row['corners_xy']
                    point = (sum(p[0] for p in corners) / len(corners) / image.width,
                             sum(p[1] for p in corners) / len(corners) / image.height)
                    self.gaze_cube = (gaze_decisions.Target('cube:' + row['match']['name'], 'cube', point), observed_at)
            if error is None and origin is not None:
                self._world_look(markers, side, pose, origin, head, still, now,
                                 observed_at=observed_at)
                self._world_geometry(detection, pose, origin, head, observed_at, now)
            episode = self.episodes.current
            target = (episode.target if episode_token is not None and episode is not None
                      and episode.live and episode.token == tuple(episode_token) else None)
            matching_pose = bool(found) if target is None else any(self._marker_cube(s.name) == target for s in found)
            search_code = code
            if target is not None and not matching_pose:
                # The searched cube moved after this frame: wait for a fresh one,
                # even when another cube is in view. Another cube alone is a
                # real look without the target.
                search_code = ('stale_after_move' if target in moved else
                               'pose_rejected' if target in identified else
                               'other_cube' if code in ('seen', 'seen_top', 'pose_rejected') else
                               # Another cube's move says nothing about the target: a plain look.
                               'no_marker_candidate' if code == 'stale_after_move' else code)
            if not found:
                credit(search_code)
                return
            nearest = min(found, key=lambda s: (target is not None and self._marker_cube(s.name) != target,
                                                s.distance_mm))
            if top:
                xy, normals = (nearest.x_mm, nearest.y_mm), ()
            else:
                # The cube centre sits behind its face marker, along the marker normal.
                n = nearest.normals[0]
                xy = (nearest.x_mm - self.CUBE_HALF_MM * math.cos(n),
                      nearest.y_mm - self.CUBE_HALF_MM * math.sin(n))
                normals = tuple(nearest.normals)
            first = self.cube_seen is None or now - self.cube_seen['at'] > 10
            self.cube_seen = {'at': observed_at if observed_at is not None else now, 'xy': xy, 'name': nearest.name, 'distance': nearest.distance_mm,
                              'normals': normals}
            if first:
                self._event(_('Cube seen at {distance} cm', distance='%.0f' % (nearest.distance_mm / 10)))
                self._remember('cube_retrouve')
                self._life_tick(force=True)
            credit(search_code, matching_pose)

    def _world_geometry(self, detection, pose, origin, head, observed_at, now):
        from ..cube_stacks import positions_from_detection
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
            pose[1] + p.center_mm[0] * sn + p.center_mm[1] * c, p.center_mm[2])) for p in positions
            if not self._cube_moved_since(p.cube, observed_at)], now)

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
                self.world.seen(name, xy, origin, s.distance_mm,
                                now if observed_at is None else observed_at, home=home)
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

    def _stack_snapshot(self, now, pose):
        from ..cube_play import CubeSnapshot
        frame = (self.pose_reference, pose.origin_id)
        cubes = tuple((name, position.center_mm[:2], position.at)
                      for name, position in self.world.camera_positions.items()
                      if position.frame_id == frame and not position.moving
                      and self.world.radio(name)['au_repos'] is not False
                      and self.world.cubes[name].camera_current
                      and not self.world.cubes[name].displaced)
        return CubeSnapshot(now, pose.x_mm, pose.y_mm, pose.heading_rad, stack_cubes=cubes)

    def _start_cube_play(self, c, now, game=None, autonomous=False):
        """Start a game, or return its refusal reason for an explicit command."""
        from ..cube_play import CubePlay, CubeSnapshot
        if not self.brain.enabled:
            return _('Wait for the companion to resume to play with a cube.')
        if self.lifecycle != 'awake':
            return _('Wake Cozmo to play with a cube.')
        if self.cube_play is not None:
            return _('A cube game is already running.')
        if game != 'stack' and (self.cube_seen is None or not 0 <= now - self.cube_seen['at'] <= 8):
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
        if game == 'stack':
            if CubePlay.stack_pair(self._stack_snapshot(now, pose)) is None:
                return _('Show Cozmo two separate cubes first.')
            # The firmware dock re-detects the nearest cube marker and clears the carry state when it
            # starts (fw_dock.py), so which cube is carried and placed is not guaranteed.
            from ..engine.activities import high_placement_refusal
            self._event(f'stack refused ({high_placement_refusal()})', category='robot.engine')
            return _('Cube stacking is refused: the firmware dock can pick another cube and clears the carry '
                     'state, so the identity of the cube placed high is not guaranteed.')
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
        self.cube_play_target = self._target_cube_id()
        self.cube_play = play
        self.cube_play_shared = bool(self._people_present(now) or self.faces and now - self.face_time < 2)
        self.cube_play_success = False
        self.cube_play_verified = False
        self.cube_play_tap_at = 0.0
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
        self._moteur_end_cube('cube_controller_stopped')
        self._moteur_absorb_own_cube()
        self.cube_put_down_due = self.cube_carried and not self.motion.stop_latched
        self.cube_play = None
        self.cube_play_target = None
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

    def _cube_play_sees_target(self):
        """The latest sighting is the locked cube (any cube while none is locked)."""
        target = self.cube_play_target
        if target is None:
            return True
        name = self._cube_name(self.cube_connections.get(target, {}).get('type'))
        return name is not None and self._marker_cube(self.cube_seen['name']) == name

    def _cube_play_carried_target(self):
        """The lifted cube is the locked one: it reported motion during this pickup."""
        target, started = self.cube_play_target, self.cube_play_pickup_at
        moved = self.cube_moved_at.get(target) if target is not None else None
        return started is not None and moved is not None and moved >= started

    def _target_cube_id(self):
        """Match the visible marker family to a connected cube."""
        target = self.cube_play_target
        if self.cube_play is not None and target is not None:
            return target if target in self.cube_connections else None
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
        from ..cube_play import CubeSnapshot
        play, c = self.cube_play, self.client
        if play is None:
            return
        if self._moteur_cube is not None and now >= self._moteur_cube_deadline:
            self._moteur_end_cube('play_deadline')
            self._stop_cube_play(_('Cube game interrupted'))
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
        if self._moteur_cube is not None and self.fw_dock and self.fw_dock['sent']:
            if self.fw_dock['lease'].active:
                self._moteur_cube_motion(self.fw_dock['lease'])
        if self.cube_play_nav is not None:
            if self.navigation.run_id == self.cube_play_nav:
                nav = 'active' if self.navigation.active else (
                    'completed' if self.navigation.state == 'completed' else 'failed')
            else:
                nav = 'failed'
        tapped = self.cube_play_tap_at > self.cube_play_tap_seen
        self.cube_play_tap_seen = max(self.cube_play_tap_seen, self.cube_play_tap_at)
        fresh = (self.cube_seen and self.cube_seen['at'] >= self.cube_look_capture_at
                 and self._cube_play_sees_target())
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
                result = self.motion.wheels('compagnon', c, command[1], command[2])
                self.drive_deadline = now + 0.6
                self._moteur_cube_motion(result)
                if self.cube_play is None:
                    return
            elif kind == 'stop':
                self.motion.wheels('compagnon', c, 0, 0)
                self.drive_deadline = 0
            elif kind == 'lift':
                result = self.motion.lift('compagnon', c, command[1])
                if (getattr(self, 'cube_play_dock_kind', None) == 'roll' and command[1] <= 32
                        and (result is None or result)):
                    self.cube_carried = False
            elif kind == 'light':
                try:
                    self._cube_play_light(command[1])
                except Exception:
                    pass
            elif kind == 'react':
                if command[1] == 'cube_win':
                    self.cube_play_success = True
                    if play.game == 'carry' and pickup == 'success' and self._cube_play_carried_target():
                        self.cube_play_verified = True
                    if self.cube_play_shared:
                        self._positive_social(now)
                self._companion_react(command[1], c, now)
            elif kind in ('pickup', 'roll'):
                self.cube_play_nav = None
                self.cube_play_pickup_at = now
                if self.cube_play_target is None:
                    self.cube_play_target = self._target_cube_id()
                self.cube_play_dock_kind = kind
                try:
                    # Pickups use hybrid docking, rolls blind docking, as the app does. Slower than
                    # the robot's default so the marker stays trackable from one image to the next.
                    self._start_fw_dock(c, {'action': 'pickup_low' if kind == 'pickup' else 'roll_low',
                                            'method': 2 if kind == 'pickup' else 0,
                                            'speed': self.CUBE_DOCK_MMPS}, keep_companion=True)
                    self.cube_play_pickup_attempted = True
                    self.cube_carried = True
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
                self.cube_play_target = None
                self.cube_play_nav = None
                self.drive_deadline = 0
                success = completed and self.cube_play_success
                verified = success and self.cube_play_verified
                if completed and self._moteur_cube is None:
                    if verified:
                        self._moteur_success('cube_task_verified', f'cube_play:{id(play)}:{now:.3f}')
                    elif success:
                        self._event('cube task succeeded unverified (cube identity not proven)',
                                    category='robot.engine')
                    else:
                        self.moteur.outcome(False)
                self._moteur_end_cube(success=success, clean=completed, verified=verified)
                self.cube_put_down_due = self.cube_carried and not self.motion.stop_latched
                self._event(command[1])
