"""Episodes: the session side of bounded goals (cube reacquisition, peekaboo, fist bump).

Part of RobotSession; conventions in cozmonaute/session/__init__.py.
The pure state machine and evidence rules live in cozmonaute/engine/episodes.py;
this mixin snapshots observations with their capture times, dispatches steps
through the existing gates (MotionGate, the engine queue and clip admission)
and processes acknowledgements. It is not a second planner: the original
engine still proposes every activity, an episode only gives it an end.
Contract: docs/specs/companion-episodes.md.
"""

import math
import time
from collections import Counter
from pathlib import Path

from ..i18n import _
from .common import RobotError


class EpisodesMixin:
    """Episodes: the session side of bounded goals (cube reacquisition, peekaboo, fist bump)."""

    EPISODE_SCAN_AFTER_LANDING_S = 15.0   # a post-landing scan not started by then is dropped
    EPISODE_CUE_RANK = 36                 # episode cues: above background, below greetings
    EPISODE_PROMPT_MARGIN_S = 2.0         # a prompt needs this much budget beyond one wait
    GAME_OFFER_DISPLAY_S = 18.0           # display-only invitation (no tap effect, spec FP0/FP4)

    def _init_episodes_state(self):
        from ..engine.episodes import EpisodeDriver, FaceStreak, SearchRest

        # Own rest ledger: the engine's per-event cooldowns (e.g. fist_bump 45 s)
        # must not read as a busy episode.
        self.episodes = EpisodeDriver(lambda: time.monotonic(), self._episode_journal)
        self.episode_face_streak = FaceStreak()
        self.episode_search_rest = SearchRest()
        self.episode_peekaboo = None       # PeekabooEvidence of the live peekaboo episode
        self.episode_search = None         # viewpoint state of the live reacquisition
        self.episode_scan_due = None       # (due, generation): one stationary scan after a landing
        self.game_offer = None             # {'game', 'until'}: a spoken invitation, display only
        self.cube_radio_at = {}            # object id -> last radio signal (tap or move)
        self.cube_marker_at = {}           # cube name -> capture time of its last matched marker
        self.cube_stale_rejected = Counter()   # cube name -> frames captured before its last move

    def _episode_journal(self, text):
        self._event(text, category='robot.engine')

    # -- ownership and status ------------------------------------------------
    def _control_owner(self, now):
        """Who controls the robot right now: one effective owner (FP0)."""
        c = self.client
        if self.motion.stop_latched:
            return 'stopped'
        if (c is None or self.phase != 'connected' or c.conn.state != c.conn.CONNECTED
                or self.state_at is None or now - self.state_at >= self.TELEMETRY_TIMEOUT):
            return 'disconnected'
        if self.lifecycle != 'awake':
            return 'lifecycle'
        if self.game.active or self._preparing_game():
            return 'game'
        if self.program.active:
            return 'program'
        if self.cube_play is not None and self._moteur_cube is None:
            return 'cube_play'
        if self.navigation.active:
            return 'navigation'
        if self.docking or self.charger_search or self.charger_exit or self.fw_dock or self.pending_home:
            return 'docking'
        if (self.self_righting.active or self.self_right_back or self.cliff_retreat
                or self.escape_lease or self.escape.steps):
            return 'safety'
        if self._hand_owns_motion() or self.enrolling or self.hand_enrollment:
            return 'hands'
        lease = self.motion.active
        if (lease is not None and lease.origin == 'interface') or now < self.companion_resume_after:
            return 'manual'
        if not self.brain.enabled:
            return 'off'
        return 'companion'

    def _engine_status(self, now):
        """companion.engine: effective engine, flags, controller owner and resources."""
        try:
            original = self.media.originals()
            catalog = original is not None
        except (OSError, ValueError):
            original = None
            catalog = False
        root = getattr(original, 'root', None)
        marker_catalog = self._marker_catalog is not None or (
            isinstance(root, Path) and (root / 'marker-catalog-local.json').is_file())
        lease = self.motion.active
        return {'effective': 'original', 'episodes': True,
                'flags': {'sparks': self.moteur.sparks.enabled, 'wheels': bool(self.companion_wheels),
                          'explore': bool(self.companion_explore)},
                'owner': self._control_owner(now),
                'motion_owner': lease.origin if lease is not None else None,
                'resources': {'animation_catalog': catalog,
                              'animation_library_loaded': self._trigger_library is not None,
                              'marker_catalog': marker_catalog,
                              'marker_catalog_loaded': self._marker_catalog is not None,
                              'camera': bool(self.camera_enabled),
                              'vision': self.vision is not None,
                              'cubes_connected': len(self.cube_connections)}}

    def _episode_status(self, now):
        snapshot = self.episodes.snapshot(now, owner=self._control_owner(now))
        offer = self.game_offer
        offer = ({'game': offer['game'], 'remaining_ms': max(0, round((offer['until'] - now) * 1000)),
                  'display_only': True, 'accept': 'interface'}
                 if offer and now < offer['until'] else None)
        if snapshot is None:
            return {'id': None, 'live': False, 'offer': offer} if offer else None
        snapshot['offer'] = offer
        episode = self.episodes.current
        snapshot['can_ack'] = bool(episode is not None and episode.phase == 'await_ack'
                                   and episode.data.get('cue_ends', math.inf) <= now
                                   and self.episodes.expiry(now) is None
                                   and snapshot['owner'] == 'companion' and self._fist_bump_safe()
                                   and self._face_in_view(now))
        return snapshot

    def _cube_perception_status(self, now):
        """Radio, marker and pose kept apart per connected cube; ages from capture time."""
        rows = []
        seen = self.cube_seen
        seen_name = self._marker_cube(seen.get('name', '')) if seen else None
        cubes = [(ident, self._cube_name(conn.get('type')))
                 for ident, conn in sorted(self.cube_connections.items())]
        connected_names = {name for _, name in cubes}
        cubes.extend((None, name) for name in sorted(self.cube_marker_at.keys() - connected_names))
        def age(at):
            # Never negative: a capture time a hair ahead of this clock reads as now.
            return None if at is None else max(0.0, now - at)

        for ident, name in cubes:
            radio = age(self.cube_radio_at.get(ident))
            cube = self.world.cubes.get(name)
            moved = age(cube.radio_moved_at if cube is not None else self.cube_moved_at.get(ident))
            marker = age(self.cube_marker_at.get(name))
            if seen and seen_name == name:
                pose_age = age(seen['at'])
            elif cube is not None and cube.valid and cube.camera_current:
                pose_age = age(cube.seen_at)
            else:
                pose_age = None
            rows.append({'object_id': ident, 'cube': name,
                         'radio': {'connected': ident is not None,
                                   'signal_age_s': round(radio, 1) if radio is not None else None},
                         'marker': {'seen': marker is not None and marker <= 8,
                                    'age_s': round(marker, 1) if marker is not None else None},
                         'pose': {'usable': pose_age is not None and pose_age <= 8,
                                  'age_s': round(pose_age, 1) if pose_age is not None else None},
                         'moved_age_s': round(moved, 1) if moved is not None else None,
                         'stale_frames_rejected': self.cube_stale_rejected.get(name, 0)})
        return rows

    # -- lifecycle -----------------------------------------------------------
    def _episode_live(self, goal=None):
        episode = self.episodes.current
        return episode is not None and episode.live and (goal is None or episode.goal == goal)

    def _episode_cleanup(self, episode):
        """Release what the episode owned: look request, lowered-head hold, evidence, bound clip."""
        if episode.goal == 'reacquire_cube' and self.episode_search is not None:
            self.episode_search = None
            self.cube_look_wanted = False
            self.cube_look_not_before = 0.0
            self.cube_glance_until = 0.0
        if episode.goal == 'peekaboo':
            self.episode_peekaboo = None
        event = episode.data.pop('event', None)
        if event is not None and self._moteur_build is event:
            self._moteur_build = None
        bound = self.moteur.active
        if bound is not None and bound.episode == episode.token:
            self.moteur.finish(None if episode.result == 'succeeded' else 'episode_' + episode.result)
        elif event is not None and event.state in ('pending', 'reserved'):
            if event in self.moteur.pending:
                self.moteur.pending.remove(event)
            self.moteur.refuse(event, 'episode_' + (episode.result or 'ended'))

    def _episode_finish(self, episode, result, cause):
        if not self.episodes.finish(episode, result, cause):
            return False
        self._episode_cleanup(episode)
        if episode.goal == 'reacquire_cube':
            key = episode.data.get('evidence_key')
            if result == 'succeeded':
                self.episode_search_rest.succeeded(key)
            elif result in ('failed', 'expired'):
                self.episode_search_rest.failed(key, time.monotonic())
        return True

    def _episode_cancel(self, cause, result='cancelled', *, revoke=False):
        """Stop, disconnect, manual takeover or unsafe state: invalidate the epoch, end the episode.

        The display-only game offer goes with any cancellation or interruption."""
        episode = self.episodes.cancel(cause, result, revoke=revoke)
        if episode is not None:
            self._episode_cleanup(episode)
        self.game_offer = None
        if result == 'cancelled':
            self.episode_scan_due = None
        if cause in ('reconnect', 'companion_unavailable'):
            from ..engine.episodes import FaceStreak

            self.episode_face_streak = FaceStreak()
            self.cube_radio_at.clear()
            self.cube_marker_at.clear()

    # -- engine event hooks ----------------------------------------------------
    def _episode_event_current(self, event, now):
        if event.episode is None:
            return True
        episode = self.episodes.resolve(event.episode)
        if (episode is not None and episode.data.get('event') is event
                and now < episode.deadline):
            return (episode.goal != 'peekaboo' or episode.committed
                    or self.episode_face_streak.stable(now)
                    and self.episode_peekaboo.track.matches(self.episode_face_streak.face))
        if episode is not None:
            self.episodes.counters['stale_callbacks'] += 1
        return False

    def _episode_event_admitted(self, event, ends):
        """Clip admission of an engine event: the step's first accepted effect."""
        from ..engine.episodes import FIST_BUMP_ACK_S, PEEKABOO_OCCLUSION_SETTLE_S, PEEKABOO_WAIT_S

        now = time.monotonic()
        if event.episode is None:
            return
        episode = self.episodes.accepted(event.episode, phase='cue')
        if episode is None:
            return
        episode.data.pop('event', None)
        if episode.goal == 'peekaboo' and self.episode_peekaboo is not None:
            # Our own lift and head mask the camera until the clip ends.
            clear = max(ends, now) + PEEKABOO_OCCLUSION_SETTLE_S
            self.episode_peekaboo.occlude_until(clear)
            self.episodes.wait(episode, 'await_hide', clear - now + PEEKABOO_WAIT_S)
        elif episode.goal == 'fist_bump':
            episode.data['cue_ends'] = max(ends, now)
            self._episode_journal('fist_bump contact unsupported (interface acknowledgement only)')
            self.episodes.wait(episode, 'await_ack', max(ends, now) - now + FIST_BUMP_ACK_S)

    def _episode_event_refused(self, event, reason):
        """A step bound to an episode was refused before admission: retry once, else end refused."""
        if event.episode is None:
            return
        verdict = self.episodes.refused_step(event.episode, reason)
        if verdict == 'retry':
            episode = self.episodes.resolve(event.episode)
            retry = self.moteur.receive(event.kind, situation=event.situation, rank=event.rank,
                                        family=event.family, words=event.words, episode=event.episode)
            retry.retry_at = time.monotonic() + .5
            episode.data['event'] = retry
            self.episodes.step(episode, f'clip:{retry.id}')
        elif verdict in ('refused', 'unanswered'):
            episode = self.episodes.last
            if episode is not None and episode.token == tuple(event.episode):
                self._episode_cleanup(episode)

    def _episode_step_watch(self):
        """A bound step that the engine ended without admission (expiry, supersession, charger)."""
        episode = self.episodes.current
        if episode is None or not episode.live:
            return
        event = episode.data.get('event')
        if event is not None and event.state in ('refused', 'expired', 'merged', 'interrupted', 'done'):
            episode.data.pop('event', None)
            if event.admitted_at is None:
                self._episode_event_refused(event, 'step_' + event.state)

    # -- FP2: cube reacquisition ---------------------------------------------
    def _episode_cube_ident(self, name):
        return next((ident for ident, conn in self.cube_connections.items()
                     if self._cube_name(conn.get('type')) == name), None)

    def _episode_start_search(self, c, now, reason, *, target=None, event=None, single_view=False):
        """Head-only search for a cube: up to three viewpoints within 12 s, never a pivot.

        ``target`` is a cube name (radio hint) or None. ``event`` is the engine
        event this search answers (objects family), admitted with the first
        accepted head move and finished with the episode. True when started."""
        from ..engine.episodes import search_viewpoints

        def refuse(cause):
            if event is not None:
                self.moteur.refuse(event, cause)
            else:
                self._event(f'episode reacquire_cube refused ({cause})', category='robot.engine')
            return False

        if not self.camera_enabled and self.camera_paused_until is not None:
            # A duty-cycle pause is transient: wake it, the viewpoint waits for frames.
            self._camera_activity()
        if not self.camera_enabled and self.camera_paused_until is None:
            return refuse('unavailable:camera')
        if (self.motion.stop_latched or c is not self.client
                or self._edge_flags(c, now) & (0x8 | 0x20 | 0x3000 | 0x4000)
                or self.companion_orientation != 'upright' or self.cube_carried):
            return refuse('unavailable:posture')
        self._episode_sync_generation()
        try:
            catalog = self._marker_catalog_loaded()
        except (OSError, ValueError):
            catalog = None
        if catalog is None:
            return refuse('unavailable:catalog_unavailable')
        if target is None and len(self.cube_connections) == 1:
            target = self._cube_name(next(iter(self.cube_connections.values())).get('type'))
        ident = self._episode_cube_ident(target) if target else None
        # Rest key: only the target's own radio signal counts as new evidence,
        # and a marker sighting only while it is fresh.
        radio = self.cube_radio_at.get(ident) if ident is not None else None
        marker = (self._episode_marker_fresh(target, now) if target
                  else any(self._episode_marker_fresh(name, now) for name in self.cube_marker_at))
        hint = (radio, marker)
        key = (target, hint)
        if not self.episode_search_rest.allowed(key, now):
            return refuse('search_rest')
        episode = self.episodes.propose('reacquire_cube', reason=reason, target=target)
        if episode is None:
            return refuse('episode_' + (self.episodes.refusal or 'busy'))
        distance = None
        pose = self._navigation_pose()
        cube = self.world.cubes.get(target) if target else None
        if cube is not None and cube.xy and cube.valid and pose is not None and cube.origin == pose.origin_id:
            distance = math.hypot(cube.xy[0] - pose.x_mm, cube.xy[1] - pose.y_mm)
        episode.data['evidence_key'] = key
        episode.data['rank'] = event.rank if event is not None else self.EPISODE_CUE_RANK
        episode.evidence = {'radio': ident is not None or bool(self.cube_connections), 'marker': False,
                            'pose': False, 'viewpoints': 0, 'unmatched': 0, 'starved': 0}
        self.episodes.reserve(episode)
        pitches = search_viewpoints(distance)
        self.episode_search = {'pitches': pitches[:1] if single_view else pitches, 'index': 0, 'settle': None,
                               'settles': {}, 'inflight': None, 'retry_at': None, 'missed': 0,
                               'consumed': None, 'looked': 0, 'starved': 0, 'unmatched': 0,
                               'other_cube': 0, 'stale_after_move': 0,
                               'view_looked': False, 'unlocalized': False}
        head = getattr(getattr(c, 'head_angle', None), 'radians', None)
        self.cube_glance_from = head
        code = self._episode_search_view(c, now)
        if code is not None:
            self._episode_finish(episode, 'refused', 'unavailable:motion_gate:' + code)
            return refuse('motion_gate:' + code) if event is not None else False
        self.episodes.accepted(episode.token, phase='orient')
        self._episode_search_wait(episode)
        if event is not None:
            # Bound like peekaboo and fist bump steps: cleanup finishes or refuses it.
            event.episode = episode.token
            episode.data['event'] = event
            self.moteur.admit(event, episode.deadline)
        return True

    def _episode_marker_fresh(self, name, now):
        from ..engine.episodes import SEARCH_HINT_FRESH_S

        at = self.cube_marker_at.get(name)
        return at is not None and now - at <= SEARCH_HINT_FRESH_S

    def _episode_cube_hint(self, now):
        """A reason to look for a cube: a connected cube, or a fresh marker or sighting.

        An old sighting is no hint: the objects family does not stay eligible forever on it."""
        from ..engine.episodes import SEARCH_HINT_FRESH_S

        return bool(self.cube_connections
                    or any(self._episode_marker_fresh(name, now) for name in self.cube_marker_at)
                    or self.cube_seen and now - self.cube_seen['at'] <= SEARCH_HINT_FRESH_S)

    def _episode_search_view(self, c, now):
        """Point the head at the current viewpoint; the refusal code, or None."""
        from ..engine.episodes import SEARCH_FRAME_WAIT_S, SEARCH_SETTLE_S

        search = self.episode_search
        pitch = search['pitches'][search['index']]
        self.episodes.step(self.episodes.current, 'head')
        result = self.motion.head('compagnon', c, math.radians(pitch))
        if result is not None and not result:
            return result.code
        settle = now + SEARCH_SETTLE_S
        search.update(settle=settle, view_looked=False, retry_at=None)
        search['settles'][search['index']] = settle
        # Hold the head: face following and the periodic glance stay out meanwhile.
        self.cube_glance_until = settle + SEARCH_FRAME_WAIT_S + .5
        self.cube_watch_next = settle
        self.cube_look_not_before = settle
        self.cube_look_wanted = True
        return None

    def _episode_search_wait(self, episode):
        from ..engine.episodes import SEARCH_FRAME_WAIT_S, SEARCH_SETTLE_S

        episode.evidence['viewpoints'] = self.episode_search['index'] + 1
        self.episodes.wait(episode, 'await_new_frame', SEARCH_SETTLE_S + SEARCH_FRAME_WAIT_S)

    def _episode_search_next(self, now):
        """Next viewpoint, or the search outcome once they are exhausted."""
        from ..engine.episodes import SEARCH_SETTLE_S, search_outcome

        episode, search, c = self.episodes.current, self.episode_search, self.client
        if not search['view_looked']:
            search['starved'] += 1
            episode.evidence['starved'] = search['starved']
        search['index'] += 1
        if search['index'] < len(search['pitches']) and now + SEARCH_SETTLE_S + .5 < episode.deadline and c:
            code = self._episode_search_view(c, now)
            if code is None:
                self._episode_search_wait(episode)
                return
            self._episode_finish(episode, 'refused', 'unavailable:motion_gate:' + code)
            return
        result, cause = (('failed', 'unlocalized') if search['unlocalized']
                         else search_outcome(search['looked'], search['starved']))
        self._episode_finish(episode, result, cause)

    def _episode_search_token(self):
        """(token, viewpoint) of the live reacquisition, or (None, None)."""
        if not self._episode_live('reacquire_cube') or self.episode_search is None:
            return None, None
        return self.episodes.current.token, self.episode_search['index']

    def _episode_look_dispatched(self, view, observed_at):
        """The cube watch handed a frame of this viewpoint to its worker."""
        search = self.episode_search
        settle = search['settles'].get(view) if search is not None else None
        if settle is not None and observed_at is not None and observed_at >= settle:
            search['inflight'] = view
            search['retry_at'] = None

    def _episode_look_inflight(self):
        """A frame captured after this viewpoint settled is still being judged."""
        search = self.episode_search
        if search is None or search['inflight'] is None:
            return False
        worker = self.cube_watch_worker
        if search['inflight'] != search['index'] or worker is None or not worker.is_alive():
            search['inflight'] = None    # the worker ended without a verdict (generation, reference)
            return False
        return True

    def _episode_cube_look(self, code, observed_at, accepted, token=None, view=None):
        """A cube-watch detection finished (worker thread, under the lock).

        Only the episode credit is gated here; generic perception was already
        recorded by the caller. A frame captured after its viewpoint settled
        still counts when its detection finishes after the viewpoint's own
        wait (the tick defers the next viewpoint meanwhile), as long as the
        episode deadline has not passed. A late sighting from an earlier
        viewpoint still ends the search as found."""
        from ..engine.episodes import NON_CONSUMING_LOOKS, classify_look

        if token is None:
            return
        episode = self.episodes.resolve(token)
        search = self.episode_search
        if episode is None or search is None:
            return
        now = time.monotonic()
        index = search['index'] if view is None else view
        if search['inflight'] == index:
            search['inflight'] = None
        if self._control_owner(now) != 'companion' or now >= episode.deadline:
            return   # the tick ends the episode (owner change or deadline)
        evidence = classify_look(code, accepted)
        settle = search['settles'].get(index)
        if observed_at is None or settle is None or observed_at < settle:
            if index == search['index']:
                self._episode_look_missed(code if evidence == 'no_frame' else 'pre_settle', now)
            return
        if index != search['index']:
            if evidence == 'found':
                self._episode_found(episode, 'found_late_view')
            else:
                self.episodes.observe(episode, f'late_look:{evidence}')
            return
        if episode.phase != 'await_new_frame':
            return
        if evidence == 'unavailable':
            self._episode_finish(episode, 'refused', 'unavailable:' + code)
            return
        if search['consumed'] is not None and observed_at <= search['consumed']:
            self.episodes.counters['repeated_frame'] += 1
            return   # never farm a frame already used as progress
        if evidence in NON_CONSUMING_LOOKS:
            if evidence == 'stale_after_move':
                search['stale_after_move'] += 1
                episode.evidence['stale_after_move'] = search['stale_after_move']
            self._episode_look_missed(code if evidence == 'no_frame' else evidence, now)
            return
        search['consumed'] = observed_at
        search['view_looked'] = True
        search['looked'] += 1
        self.episodes.progress(episode, evidence)
        if evidence == 'found':
            self._episode_found(episode, 'found')
            return
        if evidence == 'unlocalized':
            search['unlocalized'] = episode.evidence['marker'] = True
        elif evidence == 'unmatched':
            search['unmatched'] += 1
            episode.evidence['unmatched'] = search['unmatched']
        elif evidence == 'other_cube':
            search['other_cube'] += 1
            episode.evidence['other_cube'] = search['other_cube']
        self._episode_search_next(now)

    def _episode_found(self, episode, cause):
        episode.evidence.update(marker=True, pose=True)
        self.cube_glance_until = 0.0
        self._episode_finish(episode, 'succeeded', cause)

    def _episode_look_missed(self, code, now=None):
        """A wanted look ended without a usable frame for this viewpoint.

        Woken camera, pose reference change, old or missing frame, wrong pitch,
        stale target: never a silent wait. Journaled, then a fresh frame is
        requested again within the viewpoint's budget; once that budget is
        spent the viewpoint ends now (counted as starved if nothing was seen)."""
        from ..engine.episodes import SEARCH_RETRY_S

        now = time.monotonic() if now is None else now
        episode, search = self.episodes.current, self.episode_search
        if (not self._episode_live('reacquire_cube') or search is None
                or episode.phase != 'await_new_frame'):
            return
        search['missed'] += 1
        episode.evidence['missed'] = search['missed']
        self.episodes.observe(episode, f'look_missed:{code}')
        deadline = episode.phase_deadline
        if deadline is not None and now + SEARCH_RETRY_S < deadline and now < episode.deadline:
            search['retry_at'] = now + SEARCH_RETRY_S
            self.cube_look_wanted = False
        elif not self._episode_look_inflight():
            self._episode_search_next(now)

    def _episode_look_retry(self, now):
        """Re-arm the wanted look of a missed viewpoint (from the tick)."""
        search = self.episode_search
        if search is None or search['retry_at'] is None or now < search['retry_at']:
            return
        search['retry_at'] = None
        self.cube_look_wanted = True
        self.cube_look_not_before = max(now, search['settle'] or now)
        self.cube_glance_until = max(self.cube_glance_until, (self.episodes.current.phase_deadline or now) + .5)

    def _episode_look_unavailable(self, code, *, woken=False):
        """A cube-watch tick that cannot look (camera off or paused, no image, no catalog, no pose).

        A camera paused by the duty cycle and woken by this tick, a missing
        image and a pose mismatch are transient: bounded retry, then camera
        starvation. A user camera-off or a missing catalog refuses at once."""
        if not self._episode_live('reacquire_cube'):
            return
        if code == 'camera_paused' and not woken:
            self._episode_finish(self.episodes.current, 'refused', 'unavailable:camera_off')
        elif code == 'catalog_unavailable':
            self._episode_finish(self.episodes.current, 'refused', 'unavailable:' + code)
        else:
            self._episode_look_missed(code)

    def _episode_target_lost(self, name):
        """The searched cube disconnected: its radio hint is gone, end the search."""
        episode = self.episodes.current
        if name is not None and self._episode_live('reacquire_cube') and episode.target == name:
            self._episode_finish(episode, 'failed', 'target_disconnected')

    def _cube_moved_since(self, name, observed_at):
        """The cube moved after this frame was captured: its old pose cannot come back."""
        if observed_at is None or name is None:
            return False
        ident = self._episode_cube_ident(name)
        moved = self.world.cubes[name].radio_moved_at
        return ((moved is not None and moved >= observed_at)
                or self.cube_moved_at.get(ident, -math.inf) >= observed_at)

    # -- FP3: peekaboo and fist bump -----------------------------------------
    def _episode_face_frame(self, faces, names, identity, width, captured_at):
        """One processed camera frame (under the lock): faces with their capture time."""
        from ..engine.episodes import FaceSeen

        from ..engine.episodes import FACE_FRAME_GAP_S

        now = time.monotonic()
        if not self.camera_enabled or not 0 <= now - captured_at <= FACE_FRAME_GAP_S:
            return
        width = max(1, width)
        labels = names if names and len(names) == len(faces) else [identity if len(faces) == 1 else None] * len(faces)
        seen = [FaceSeen(label, (x + w / 2) / width, w / width) for (x, _y, w, _h), label in zip(faces, labels)]
        self.episode_face_streak.frame(captured_at, seen)
        evidence, episode = self.episode_peekaboo, self.episodes.current
        if evidence is None or episode is None or not episode.live or episode.goal != 'peekaboo':
            return
        if (self.episodes.expiry(now) is not None or self._control_owner(now) != 'companion'
                or not self._fist_bump_safe()):
            return
        if episode.phase not in ('await_hide', 'await_return'):
            # Frames before or during our own clip: self-occlusion, never evidence.
            evidence.occlude_until(captured_at + 1e-6)
            return
        verdict = evidence.frame(captured_at, seen)
        episode.evidence.update(other_person=evidence.other, ignored_frames=evidence.ignored)
        if verdict == 'hidden':
            from ..engine.episodes import PEEKABOO_WAIT_S

            episode.evidence['hidden'] = True
            self.episodes.progress(episode, 'hidden')
            self.episodes.wait(episode, 'await_return', PEEKABOO_WAIT_S)
        elif verdict == 'returned':
            episode.evidence['returned'] = True
            self.episodes.progress(episode, 'returned')
            self._episode_finish(episode, 'succeeded', 'returned')
            # Celebrate once, then the social objective may offer one fist bump.
            self.moteur.receive('episode_cue', situation='cube_win', rank=self.EPISODE_CUE_RANK)
            self._moteur_success('social_confirmed', episode.id)

    def _episode_begin_peekaboo(self, event, now):
        """Reserved peekaboo: needs a stable face track; binds the event to a new episode."""
        from ..engine.episodes import PeekabooEvidence

        if not self.episode_face_streak.stable(now):
            self.moteur.refuse(event, 'face_track_unstable')
            return False
        episode = self.episodes.propose('peekaboo', reason='face_stable', target='face')
        if episode is None:
            self.moteur.refuse(event, 'episode_' + (self.episodes.refusal or 'busy'))
            return False
        track = self.episode_face_streak.track()
        self.episode_peekaboo = PeekabooEvidence(track)
        episode.data['rank'] = event.rank
        episode.evidence = {'track': True, 'hidden': False, 'returned': False, 'prompted': False}
        self.episodes.reserve(episode)
        self.episodes.step(episode, f'clip:{event.id}')
        event.episode = episode.token
        episode.data['event'] = event
        return True

    def _episode_fist_bump_ready(self, event, now):
        from ..engine.episodes import FIST_BUMP_OBJECTIVES, FIST_BUMP_STALE_S

        words = event.words or {}
        achieved = words.get('achieved_at')
        return (words.get('objective') in FIST_BUMP_OBJECTIVES and bool(words.get('objective_token'))
                and achieved is not None and 0 <= now - achieved <= FIST_BUMP_STALE_S
                and self._fist_bump_safe() and self._face_in_view(now))

    def _fist_bump_safe(self):
        """Stationary social exchange: upright, on the floor, off the charger, nothing else driving."""
        c = self.client
        falling, held, cliff, charger = (self._moteur_flags or (False,) * 4)[:4]
        return bool(c is not None and not self.cube_carried and not (falling or held or cliff or charger)
                    # picked up, held, cliff, on the charger or charging
                    and not self._edge_flags(c) & (0x8 | 0x20 | 0x4000 | 0x1000 | 0x2000)
                    and not self.shake_detector.still_shaking
                    and self.companion_orientation == 'upright'
                    and self.cube_play is None and not self.navigation.active
                    and not (self.docking or self.charger_search or self.charger_exit or self.fw_dock))

    def _episode_begin_fist_bump(self, event, now):
        if not self._episode_fist_bump_ready(event, now):
            self.moteur.refuse(event, 'objective_no_longer_eligible')
            return False
        objective = event.words['objective']
        episode = self.episodes.propose('fist_bump', reason=objective, target=objective)
        if episode is None:
            self.moteur.refuse(event, 'episode_' + (self.episodes.refusal or 'busy'))
            return False
        self.episodes.reserve(episode)
        episode.data['rank'] = event.rank
        episode.evidence = {'ack': None, 'contact': 'unsupported'}
        self.episodes.step(episode, f'clip:{event.id}')
        event.episode = episode.token
        episode.data['event'] = event
        return True

    def _moteur_success(self, objective, token):
        """A typed success objective; the engine decides whether to offer a fist bump."""
        now = time.monotonic()
        c = self.client
        flags = c.robot_status if c is not None and type(c.robot_status) is int else 0
        return self.moteur.outcome(True, objective=objective, token=token, achieved_at=now,
                                   carrying=bool(self.cube_carried),
                                   unsafe=bool(flags & (0x8 | 0x20 | 0x4000)
                                               or self.companion_orientation != 'upright'),
                                   partner=self._face_in_view(now))

    def _cmd_fist_bump_ack(self, action, c, data, ctx):
        """The person answered the fist bump in the interface (labelled as such, never as contact)."""
        episode = self.episodes.current
        wanted = (data or {}).get('episode')
        now = time.monotonic()
        if (episode is None or not episode.live or episode.goal != 'fist_bump'
                or episode.phase != 'await_ack' or wanted != episode.id
                or self.episodes.expiry(now) is not None or now < episode.data.get('cue_ends', math.inf)
                or self._control_owner(now) != 'companion' or not self._fist_bump_safe()
                or not self._face_in_view(now)):
            raise RobotError(_('This fist bump is no longer waiting for an answer.'))
        episode.evidence['ack'] = 'interface'
        self.episodes.progress(episode, 'interface_ack')
        self._episode_finish(episode, 'succeeded', 'interface_ack')
        self.moteur.receive('episode_cue', situation='cube_win', rank=self.EPISODE_CUE_RANK)
        return {'episode': self._episode_status(now)}

    # -- tick ----------------------------------------------------------------
    def _episode_sync_generation(self):
        if self.episodes.generation != self.connection_generation:
            self._episode_cancel('reconnect')
            self.episodes.set_generation(self.connection_generation)

    def _episode_tick(self, c, now, *, unsafe, free):
        """Deadlines, unsafe bodies and the post-landing scan; one transition per tick."""
        from ..engine.episodes import PEEKABOO_WAIT_S

        if self.game_offer and now >= self.game_offer['until']:
            self.game_offer = None
        if unsafe and self._episode_live():
            self._episode_cancel('unsafe_body', 'interrupted')
            return
        self._episode_step_watch()
        episode = self.episodes.current
        expiry = self.episodes.expiry(now)
        if episode is not None and expiry is not None:
            if episode.goal == 'reacquire_cube':
                if expiry == 'deadline':
                    self._episode_finish(episode, 'expired', 'timed_out')
                elif self._episode_look_inflight():
                    # A frame captured in this viewpoint is still being judged:
                    # its verdict decides (found succeeds, otherwise next viewpoint).
                    return
                else:
                    self._episode_search_next(now)
            elif episode.goal == 'peekaboo':
                if expiry == 'phase' and episode.phase == 'await_hide' and not episode.evidence.get('prompted') \
                        and episode.deadline - now >= PEEKABOO_WAIT_S + self.EPISODE_PROMPT_MARGIN_S:
                    # Prompt once on nonresponse, inside the same budget.
                    episode.evidence['prompted'] = True
                    self.episodes.run(episode, 'prompt')
                    episode.data['event'] = self.moteur.receive(
                        'episode_cue', situation='peekaboo', rank=self.EPISODE_CUE_RANK, episode=episode.token)
                    self.episodes.step(episode, f"clip:{episode.data['event'].id}")
                elif episode.phase == 'await_return':
                    self._episode_finish(episode, 'unanswered', 'no_return')
                else:
                    self._episode_finish(episode, 'unanswered' if episode.committed else 'expired',
                                         'no_hide' if episode.phase == 'await_hide' else 'deadline')
            elif episode.goal == 'fist_bump':
                self._episode_finish(episode, 'unanswered', 'no_ack')
            else:
                self._episode_finish(episode, 'expired', 'deadline')
            return
        if episode is not None and episode.goal == 'reacquire_cube':
            self._episode_look_retry(now)
        due = self.episode_scan_due
        if due is not None:
            if due[1] != self.brain_generation or now > due[0] + self.EPISODE_SCAN_AFTER_LANDING_S:
                self.episode_scan_due = None
            elif now >= due[0] and free and not self._episode_live():
                # After a stable return to the ground: one stationary look for a cube.
                self.episode_scan_due = None
                fresh = bool(self.cube_seen and 0 <= now - self.cube_seen['at'] <= 8)
                if self.cube_connections and not fresh and c is not None and not c.robot_status & 0x3000:
                    self._episode_start_search(c, now, 'put_down', single_view=True)
