"""Bounded episodes of the original engine: one goal, one owner, one observable end.

Product policy for docs/specs/companion-episodes.md (epic #92, FP1-FP3). Pure:
no device I/O, no threads, no hidden RNG or wall clock, never the client-driving Brain.
The session adapter (``cozmonaute/session/episodes.py``) feeds observations with
their capture times and dispatches steps through the existing gates; this
module only keeps state, deadlines, evidence rules and the journal.

Every number below is a Cozmonaute trial calibration, not an original value.
"""

import math
from collections import Counter, OrderedDict, deque
from dataclasses import dataclass, field

LIVE_STATES = ('proposed', 'preparing', 'running', 'waiting')
TERMINAL_RESULTS = frozenset(('succeeded', 'failed', 'refused', 'expired', 'unanswered', 'declined',
                              'interrupted', 'cancelled'))
# Trial budgets in seconds (spec section 4). Each episode ends earlier on completion.
BUDGETS = {
    'reacquire_cube': 12.0,
    'peekaboo': 24.0,
    'offer': 18.0,
    'play': 35.0,
    'fist_bump': 12.0,
}
CEILING_S = 60.0
TRANSITION_LOG = 256
PREPARE_RETRY_S = .5          # one retry after a transient refusal, if still timely


@dataclass
class Episode:
    id: str
    generation: int
    epoch: int
    goal: str
    target: str | None
    reason: str
    started: float
    deadline: float
    state: str = 'proposed'
    phase: str = 'proposed'
    phase_deadline: float | None = None
    attempts: int = 0
    progress: int = 0
    parent: str | None = None
    result: str | None = None
    cause: str | None = None
    ended: float | None = None
    evidence: dict = field(default_factory=dict)
    data: dict = field(default_factory=dict)
    commit: tuple = ()
    committed: bool = False
    retried: bool = False
    steps: int = 0

    @property
    def live(self):
        return self.result is None

    @property
    def token(self):
        return (self.id, self.epoch)


class EpisodeDriver:
    """At most one live episode; transitions journaled and bounded.

    ``journal(text)`` receives one line per transition (robot.engine). The
    cooldown ``ledger`` is written only when an episode is admitted (its first
    accepted effect), never on proposal, preview or refusal.
    """

    def __init__(self, clock, journal=None, *, generation=0, ledger=None):
        # ``ledger`` is the episodes' own rest ledger: keep it apart from the
        # engine's per-event cooldowns, whose keys (kind, source) would collide.
        self.clock = clock
        self.journal = journal
        self.generation = generation
        self.epoch = 0
        self.serial = 0
        self.current = None
        self.last = None
        self.log = deque(maxlen=TRANSITION_LOG)
        self.counters = Counter()
        self.ledger = {} if ledger is None else ledger
        self.refusal = None           # 'busy' or 'rest': why the latest proposal was refused

    # -- journal -----------------------------------------------------------
    def _note(self, episode, transition, detail=None):
        now = self.clock()
        entry = {'at': round(now, 3), 'id': episode.id, 'goal': episode.goal, 'transition': transition,
                 'phase': episode.phase, 'detail': detail}
        self.log.append(entry)
        if self.journal is not None:
            suffix = f' ({detail})' if detail else ''
            self.journal(f'episode {episode.id} {episode.goal} {transition} phase={episode.phase}{suffix}')

    # -- lifecycle ---------------------------------------------------------
    def set_generation(self, generation):
        """A new connection drops all pending work (never resumed across reconnects)."""
        if generation != self.generation:
            self.cancel('reconnect')
            self.generation = generation

    def cooling(self, key, now=None):
        now = self.clock() if now is None else now
        return now < self.ledger.get(key, -math.inf)

    def propose(self, goal, *, reason, target=None, budget=None, parent=None, commit=()):
        """A new episode in ``proposed``, or None (journaled refusal) when one is live or resting."""
        now = self.clock()
        self.refusal = None
        if self.current is not None and self.current.live:
            self.refusal = 'busy'
            self.counters['refused_busy'] += 1
            self._note(self.current, 'refused_proposal', f'{goal}:busy')
            return None
        if self.cooling((goal, target), now) or self.cooling((goal, None), now):
            self.refusal = 'rest'
            self.counters['refused_rest'] += 1
            if self.journal is not None:
                self.journal(f'episode {goal} refused (rest)')
            return None
        self.serial += 1
        length = min(budget if budget is not None else BUDGETS.get(goal, CEILING_S), CEILING_S)
        episode = Episode(f'{self.generation}-{self.epoch}-{self.serial}', self.generation, self.epoch,
                          goal, target, reason, now, now + length, parent=parent, commit=tuple(commit))
        self.current = episode
        self._note(episode, 'proposed', reason)
        return episode

    def resolve(self, token):
        """The live episode behind ``token``, or None (stale callbacks are counted and ignored)."""
        episode = self.current
        if token is None or episode is None or not episode.live or episode.token != tuple(token):
            self.counters['stale_callbacks'] += 1
            return None
        return episode

    def reserve(self, episode):
        episode.state = episode.phase = 'preparing'
        self._note(episode, 'reserved')

    def step(self, episode, kind):
        """A step identifier that survives asynchronous preparation."""
        episode.steps += 1
        self._note(episode, 'step', f'{episode.steps}:{kind}')

    def accepted(self, token, phase='running'):
        """First accepted effect admits the episode: commit its keys once."""
        episode = self.resolve(token)
        if episode is None:
            return None
        if self.clock() >= episode.deadline:
            self.counters['stale_callbacks'] += 1
            return None
        if not episode.committed:
            episode.committed = True
            now = self.clock()
            for key, seconds in episode.commit:
                self.ledger[key] = max(self.ledger.get(key, -math.inf), now + seconds)
            self._note(episode, 'admitted')
        episode.state, episode.phase, episode.phase_deadline = 'running', phase, None
        return episode

    def refused_step(self, token, reason):
        """'retry' once after a transient refusal before admission, else finish refused.

        After admission (a refused reminder prompt) the person was already
        addressed: the episode ends 'unanswered', never 'refused'."""
        episode = self.resolve(token)
        if episode is None:
            return None
        now = self.clock()
        if (not episode.committed and not episode.retried
                and now + PREPARE_RETRY_S < episode.deadline):
            episode.retried = True
            episode.attempts += 1
            self._note(episode, 'retry', reason)
            return 'retry'
        if episode.committed:
            self.finish(episode, 'unanswered', 'step_refused:' + reason)
            return 'unanswered'
        self.finish(episode, 'refused', reason)
        return 'refused'

    def run(self, episode, phase):
        episode.state, episode.phase, episode.phase_deadline = 'running', phase, None
        self._note(episode, 'phase')

    def wait(self, episode, phase, seconds):
        """Await evidence; the phase never outlives the hard deadline."""
        now = self.clock()
        episode.state, episode.phase = 'waiting', phase
        episode.phase_deadline = min(now + max(0.0, seconds), episode.deadline)
        self._note(episode, 'waiting')

    def progress(self, episode, detail=None):
        episode.progress += 1
        self._note(episode, 'evidence', detail)

    def observe(self, episode, detail):
        """A journaled observation that is not progress (missed look, retry, ignored frame)."""
        self.counters[detail.split(':', 1)[0]] += 1
        self._note(episode, 'observation', detail)

    def finish(self, episode, result, cause):
        if result not in TERMINAL_RESULTS:
            raise ValueError(result)
        if episode is None or episode is not self.current or not episode.live:
            self.counters['duplicates'] += 1
            return False
        episode.result, episode.cause, episode.ended = result, cause, self.clock()
        episode.state = episode.phase = result
        episode.phase_deadline = None
        self.counters[result] += 1
        self.current, self.last = None, episode
        self._note(episode, 'terminal', cause)
        return True

    def cancel(self, cause, result='cancelled', *, revoke=False):
        """Stop, disconnect, manual takeover or unsafe state: new epoch, end the live episode.

        ``revoke`` (an explicit Stop) bumps the epoch even without a live
        episode, so no token issued before it can ever resolve again."""
        episode = self.current
        if episode is not None and episode.live:
            self.epoch += 1
            self.finish(episode, result, cause)
            return episode
        if revoke:
            self.epoch += 1
            self.counters['revoked'] += 1
        return None

    def expiry(self, now=None):
        """'deadline', 'phase' or None for the live episode."""
        episode = self.current
        if episode is None or not episode.live:
            return None
        now = self.clock() if now is None else now
        if now >= episode.deadline:
            return 'deadline'
        if episode.phase_deadline is not None and now >= episode.phase_deadline:
            return 'phase'
        return None

    def snapshot(self, now=None, owner=None):
        """companion.episode (spec section 6): no face identity, ages and time left only."""
        now = self.clock() if now is None else now
        episode = self.current if self.current is not None else self.last
        if episode is None:
            return None
        live = episode.live
        return {'engine': 'original', 'id': episode.id, 'goal': episode.goal,
                'phase': episode.phase, 'state': episode.state, 'live': live,
                'target': episode.target,
                'remaining_ms': max(0, round((episode.deadline - now) * 1000)) if live else 0,
                'phase_remaining_ms': (max(0, round((episode.phase_deadline - now) * 1000))
                                       if live and episode.phase_deadline is not None else None),
                'evidence': dict(episode.evidence),
                'reason': episode.cause if not live else episode.reason,
                'result': episode.result,
                'ended_age_s': round(max(0.0, now - episode.ended), 1) if episode.ended is not None else None,
                'owner': owner,
                'offer': None,
                'counters': dict(self.counters)}


# -- FP2: reacquisition --------------------------------------------------------

SEARCH_VIEWPOINTS = 3
SEARCH_SETTLE_S = .8          # head travel before a frame can count
SEARCH_FRAME_WAIT_S = 1.6     # a viewpoint without a new frame is camera starvation
SEARCH_FAILURES = 2           # failed episodes on unchanged evidence before a rest
SEARCH_REST_S = 45.0
SEARCH_RETRY_S = .3           # a missed look asks for a fresh frame again this soon, inside the viewpoint
SEARCH_HINT_FRESH_S = 8.0     # a marker sighting older than this is no longer a search hint
HEAD_MIN_DEG, HEAD_LOWERED_DEG = -25.0, -8.0
CAMERA_HEIGHT_MM = 45.0       # approximate camera height above the table
# Lasting unavailability of the cube watch: the search is refused at once.
UNAVAILABLE_LOOKS = frozenset(('camera_off', 'catalog_unavailable', 'glance_refused', 'detection_error'))
# Transient: no usable frame yet (woken camera, pose reference changing, old or missing frame).
MISSED_LOOKS = frozenset(('camera_paused', 'pose_mismatch', 'stale_image', 'no_image', 'pre_settle'))
# Looks that say nothing about this viewpoint: never consume it, wait for a fresh frame
# within its budget. A frame of the target captured before its last radio move, or a
# frame whose head pitch is not the viewpoint's, cannot conclude anything.
NON_CONSUMING_LOOKS = frozenset(('no_frame', 'stale_after_move', 'bad_pitch'))


def search_viewpoints(distance_mm=None):
    """Up to three distinct head pitches (degrees), all low enough for a table look.

    First toward the last valid distance if one is known (else the usual
    glance), then near, then far. Head only: no pivot is ever planned here.
    """
    if distance_mm is not None and distance_mm > 0:
        first = math.degrees(-math.atan2(CAMERA_HEIGHT_MM, distance_mm))
    else:
        first = -12.0
    first = max(HEAD_MIN_DEG, min(HEAD_LOWERED_DEG, first))
    pitches = []
    for pitch in (first, -22.0, HEAD_LOWERED_DEG):
        if all(abs(pitch - other) >= 5 for other in pitches):
            pitches.append(pitch)
    return pitches[:SEARCH_VIEWPOINTS]


def classify_look(code, cube_accepted):
    """Evidence class of one detection on a frame captured after settling.

    ``cube_accepted``: the sighting is the searched cube (any cube without a
    target). Another cube in view is a real look without the target
    (``other_cube``, consuming). ``stale_after_move`` and ``bad_pitch``
    (``head_too_high``) never consume the viewpoint. ``matched_not_cube``
    (a charger or other non-cube marker) is a fresh look without a cube and
    consumes it like ``no_marker_candidate``.
    """
    if code in ('seen', 'seen_top'):
        return 'found' if cube_accepted else 'other_cube'
    if code == 'other_cube':
        return 'other_cube'
    if code == 'stale_after_move':
        return 'stale_after_move'
    if code == 'head_too_high':
        return 'bad_pitch'
    if code == 'pose_rejected':
        return 'unlocalized'
    if code in UNAVAILABLE_LOOKS:
        return 'unavailable'
    if code in MISSED_LOOKS:
        return 'no_frame'
    if code == 'candidate_unmatched':
        return 'unmatched'
    return 'no_marker'


def search_outcome(looked, starved):
    """(result, cause) once the viewpoints are exhausted without a sighting."""
    if not looked and starved:
        return 'failed', 'camera_starvation'
    return 'expired', 'timed_out'


class SearchRest:
    """After two failed searches on unchanged evidence: a new hint or a 45 s rest."""

    def __init__(self):
        self.failures = OrderedDict()

    def allowed(self, evidence, now):
        count, last = self.failures.get(evidence, (0, -math.inf))
        if count < SEARCH_FAILURES:
            return True
        if now - last >= SEARCH_REST_S:
            del self.failures[evidence]
            return True
        return False

    def failed(self, evidence, now):
        count, _ = self.failures.get(evidence, (0, -math.inf))
        self.failures[evidence] = (count + 1, now)
        self.failures.move_to_end(evidence)
        if len(self.failures) > TRANSITION_LOG:
            self.failures.popitem(last=False)

    def succeeded(self, evidence):
        self.failures.pop(evidence, None)


# -- FP3: social exchange ------------------------------------------------------

FACE_FRAME_GAP_S = .7         # frames further apart do not chain (camera outage)
FACE_STABLE_S = .5
FACE_STABLE_FRAMES = 3
PEEKABOO_WAIT_S = 6.0
PEEKABOO_HIDE_SPAN_S = .4
PEEKABOO_HIDE_FRAMES = 2
PEEKABOO_RETURN_FRAMES = 2
PEEKABOO_OCCLUSION_SETTLE_S = .3   # after our own clip: lift and head back out of view
TRACK_CENTER_TOLERANCE = .35       # fraction of the image width
TRACK_SIZE_RATIO = 2.0


@dataclass(frozen=True)
class FaceSeen:
    """One face in one frame. ``label`` is session-internal (never published)."""
    label: str | None
    center: float     # horizontal centre, fraction of the image width
    size: float       # width, fraction of the image width


@dataclass(frozen=True)
class FaceTrack:
    """A session-local track token: who to wait for, never shown in status or logs."""
    token: int
    label: str | None
    center: float
    size: float

    def matches(self, face):
        """Two labels must agree; with one side anonymous (recognition arriving or
        dropping out) the geometry decides, so anonymous -> recognized keeps the track."""
        if self.label is not None and face.label is not None:
            return face.label == self.label
        ratio = max(face.size, self.size) / max(min(face.size, self.size), 1e-6)
        return abs(face.center - self.center) <= TRACK_CENTER_TOLERANCE and ratio <= TRACK_SIZE_RATIO


class FaceStreak:
    """Contiguous frames that show a face: the admission evidence for peekaboo."""

    def __init__(self):
        self.since = None
        self.frames = 0
        self.last = None
        self.face = None
        self.serial = 0

    def frame(self, captured, faces):
        if self.last is not None and captured <= self.last:
            return
        if not faces or self.last is not None and captured - self.last > FACE_FRAME_GAP_S:
            self.since, self.frames = None, 0
        if faces:
            previous = self.face
            track = FaceTrack(0, previous.label, previous.center, previous.size) if previous else None
            matches = [face for face in faces if track is not None and track.matches(face)]
            if not matches:
                self.since, self.frames = None, 0
            self.face = max(matches or faces, key=lambda face: face.size)
            if self.since is None:
                self.since = captured
            self.frames += 1
        self.last = captured

    def stable(self, now):
        return bool(self.since is not None and self.frames >= FACE_STABLE_FRAMES
                    and self.last - self.since >= FACE_STABLE_S and 0 <= now - self.last <= FACE_FRAME_GAP_S)

    def track(self):
        """A new token for the face of this streak, or None."""
        if self.face is None or self.since is None:
            return None
        self.serial += 1
        return FaceTrack(self.serial, self.face.label, self.face.center, self.face.size)


class PeekabooEvidence:
    """Hide then return of the admitted track, on fresh frames only.

    Frames captured while our own lift or head masks the camera are ignored.
    Hiding needs two fresh frames spanning 0.4 s without the track, then the
    return needs two fresh frames with it. Another person never counts, a
    camera outage breaks the chain in progress, and a face that stays visible
    never completes a round. An acquired hide stays acquired: neither another
    person nor a camera gap sends the round back to hiding (the return wait
    keeps its own deadline).
    """

    def __init__(self, track):
        self.track = track
        self.stage = 'hide'
        self.ignore_until = -math.inf
        self.hidden = []
        self.returned = []
        self.last = None
        self.other = 0
        self.ignored = 0

    def occlude_until(self, until):
        self.ignore_until = max(self.ignore_until, until)
        self.hidden, self.returned = [], []

    def frame(self, captured, faces):
        """'hidden', 'returned' or None for one processed frame."""
        if self.stage == 'done':
            return None
        if self.last is not None and captured <= self.last:
            return None          # duplicate or out of order: never farmed
        if self.last is not None and captured - self.last > FACE_FRAME_GAP_S:
            self.hidden, self.returned = [], []
        self.last = captured
        if captured < self.ignore_until:
            self.ignored += 1
            self.hidden, self.returned = [], []
            return None
        match = any(self.track.matches(face) for face in faces)
        other = bool(faces) and not match
        if other:
            self.other += 1
            self.returned = []
        if self.stage == 'hide':
            if match or other:
                self.hidden = []
                return None
            self.hidden.append(captured)
            if len(self.hidden) >= PEEKABOO_HIDE_FRAMES and self.hidden[-1] - self.hidden[0] >= PEEKABOO_HIDE_SPAN_S:
                self.stage = 'return'
                return 'hidden'
            return None
        if match:
            self.returned.append(captured)
            if (len(self.returned) >= PEEKABOO_RETURN_FRAMES
                    and captured - self.returned[0] >= PEEKABOO_HIDE_SPAN_S):
                self.stage = 'done'
                return 'returned'
        else:
            self.returned = []
        return None


FIST_BUMP_OBJECTIVES = ('social_confirmed', 'cube_task_verified')
FIST_BUMP_STALE_S = 8.0
FIST_BUMP_ACK_S = 8.0


class FistBumpObjectives:
    """Typed objectives with unique tokens: at most one fist-bump offer per objective."""

    def __init__(self):
        self.offered = OrderedDict()

    def check(self, objective, token, achieved_at, now, *, carrying=False, unsafe=False, partner=True):
        """None when an offer is allowed, else the refusal reason.

        Nothing is recorded here: ``record`` burns the token only once the
        offer is actually queued (a probability refusal keeps it unused)."""
        if objective not in FIST_BUMP_OBJECTIVES:
            return 'unsupported_objective'
        if not isinstance(token, str) or not token:
            return 'invalid_objective_token'
        for expired in [key for key, at in self.offered.items() if now - at > FIST_BUMP_STALE_S]:
            del self.offered[expired]
        key = (objective, token)
        if key in self.offered:
            return 'duplicate_objective'
        if achieved_at is None or not 0 <= now - achieved_at <= FIST_BUMP_STALE_S:
            return 'stale_success'
        if carrying:
            return 'carried_load'
        if unsafe:
            return 'unsafe_posture'
        if not partner:
            return 'partner_absent'
        return None

    def record(self, objective, token, now):
        self.offered[(objective, token)] = now
