"""Life and time module: age, stages, day rhythm, birthdays, absence and holidays.

Pure decision module (no I/O, no robot, no threads; time-dependent decisions
receive the current time explicitly) implementing the life-and-time rules of Cozmonaute
(docs/use-cases/l-time.md, docs/use-cases/k-care-needs.md,
docs/requirements/life-cycle.md, docs/specs/memory.md, docs/specs/character-states.md).

Holiday persistence contract: the wiring task must add and persist the new vie
field vacances_cumul_s (seconds of completed holidays, initially zero). Pass it
alongside vacances_depuis to elapsed-time calculations, and persist the fields
returned by end_holidays when returning. No memory schema is changed here.
For absence and needs measured from a later reference, pass only the increase
in the cumulative counter since that reference (save its counter baseline in
the session); a lifetime total alone cannot locate old holidays within an
arbitrary interval. Age always uses the lifetime total. vacances_jusqu_a remains
an optional explicit interval for compatibility; do not include that interval
in vacances_cumul_s as well. All timestamps and counters are caller supplied.
"""
from cozmonaute.i18n import _, N_
from cozmonaute import i18n
import calendar
from dataclasses import dataclass
from datetime import datetime, time as dttime, timedelta, timezone
import math
from typing import Any, Iterable, Sequence


# Time conversion constants in seconds
MINUTE = 60.0
HOUR = 3600.0
DAY = 86400.0
HOURS_PER_DAY = 24.0
MONTHS_PER_YEAR = 12
MINUTES_PER_HOUR = 60.0

# ---------------------------------------------------------------------------
# Stages (VIE-03, VIE-04, L1)
# ---------------------------------------------------------------------------
STADE_BEBE = 'bebe'
STADE_ENFANT = 'enfant'
STADE_ADULTE = 'adulte'
STADES = (STADE_BEBE, STADE_ENFANT, STADE_ADULTE)

STADE_LABELS = {
    STADE_BEBE: N_('Baby'),
    STADE_ENFANT: N_('Child'),
    STADE_ADULTE: N_('Adult'),
}

STADE_ORDER = {
    STADE_BEBE: 0,
    STADE_ENFANT: 1,
    STADE_ADULTE: 2,
}

# Transition thresholds (docs/requirements/life-cycle.md VIE-03, L1).
# Transitions require duration AND shared experience (visits, games, skills).
STAGE_ENFANT_MIN_DAYS = 3.0           # Provisional: 3 days of age
STAGE_ENFANT_MIN_VISITS = 3           # Provisional: 3 visits with people
STAGE_ENFANT_MIN_GAMES = 2            # Provisional: 2 games played
STAGE_ENFANT_MIN_SKILLS = 0           # Provisional: 0 skills in v1 (competences table empty in v1, memoire.md)

STAGE_ADULTE_MIN_DAYS = 30.0          # Provisional: 30 days of age
STAGE_ADULTE_MIN_VISITS = 15          # Provisional: 15 visits
STAGE_ADULTE_MIN_GAMES = 10           # Provisional: 10 games played
STAGE_ADULTE_MIN_SKILLS = 3           # Provisional: 3 skills learned (step 7)

# ---------------------------------------------------------------------------
# Stage behavioural parameters (VIE-04, VIE-05, VIE-08, L2, L5)
# ---------------------------------------------------------------------------
SPEECH_BABILLAGE = 'babillage'
SPEECH_MOTS_SIMPLES = 'mots_simples'
SPEECH_PHRASES_COURTES = 'phrases_courtes'

# Provisional behavioural parameters per stage
BEHAVIOR_BEBE_SPEED_FACTOR = 0.6      # Provisional: slower movements (VIE-04)
BEHAVIOR_BEBE_HESITATION = 0.3        # Provisional: more hesitant movements
BEHAVIOR_BEBE_ACTIVITY_LEVEL = 0.5    # Provisional: reduced activity level
BEHAVIOR_BEBE_MAX_VOCABULARY = 0      # Baby only babbles (VIE-05)
BEHAVIOR_BEBE_GAMES = ('inspect', 'tap')  # Provisional: simple games unlocked
BEHAVIOR_BEBE_TRICKS: tuple[str, ...] = ()

BEHAVIOR_ENFANT_SPEED_FACTOR = 0.9    # Provisional: livelier movements
BEHAVIOR_ENFANT_HESITATION = 0.1      # Provisional: slight hesitation
BEHAVIOR_ENFANT_ACTIVITY_LEVEL = 1.0  # Provisional: energetic and curious
BEHAVIOR_ENFANT_MAX_VOCABULARY = 20   # Provisional: simple words and known names (VIE-05)
BEHAVIOR_ENFANT_GAMES = ('inspect', 'tap', 'feu_vert', 'pounce')
BEHAVIOR_ENFANT_TRICKS = ('cube_spin',)

BEHAVIOR_ADULTE_SPEED_FACTOR = 1.0    # Provisional: full speed and assurance
BEHAVIOR_ADULTE_HESITATION = 0.0      # Confident, no extra hesitation
BEHAVIOR_ADULTE_ACTIVITY_LEVEL = 1.0  # Steady activity
BEHAVIOR_ADULTE_MAX_VOCABULARY = 200  # Provisional: short sentences and wider vocabulary (VIE-05)
BEHAVIOR_ADULTE_GAMES = ('inspect', 'tap', 'feu_vert', 'push', 'pounce', 'carry', 'roll')
BEHAVIOR_ADULTE_TRICKS = ('cube_spin', 'stack')

# Provisional game/trick catalogue and skill identifiers: stage AND skills (VIE-08, L5).
# Child games above require no skills; push additionally requires pousser_cube.
# The adult catalogue includes games unlocked with all required skills.
GAME_REQUIREMENTS: dict[str, dict[str, Any]] = {
    'inspect': {'stage': STADE_BEBE, 'skills': ()},
    'tap': {'stage': STADE_BEBE, 'skills': ()},
    'feu_vert': {'stage': STADE_ENFANT, 'skills': ()},
    'push': {'stage': STADE_ENFANT, 'skills': ('pousser_cube',)},
    'pounce': {'stage': STADE_ENFANT, 'skills': ()},
    'carry': {'stage': STADE_ADULTE, 'skills': ('porter_cube',)},
    'roll': {'stage': STADE_ADULTE, 'skills': ('retourner_cube',)},
}

TRICK_REQUIREMENTS: dict[str, dict[str, Any]] = {
    'cube_spin': {'stage': STADE_ENFANT, 'skills': ('pousser_cube',)},
    'stack': {'stage': STADE_ADULTE, 'skills': ('porter_cube', 'empiler_cubes')},
}

# Vocabulary and speech development (VIE-05, L2)
# spoken (French voice)
BASE_WORDS_BEBE: tuple[str, ...] = ()
BASE_WORDS_ENFANT: tuple[str, ...] = (
    'cube', 'bonjour', 'coucou', 'jouer', 'ici', 'regarde', 'encore', 'bravo',
)
BASE_WORDS_ADULTE: tuple[str, ...] = (
    'cube', 'bonjour', 'coucou', 'jouer', 'ici', 'regarde', 'encore', 'bravo',
    'oui', 'non', 'merci', 'ami', 'maison', 'chargeur', 'partir', 'dormir',
    'content', 'fatigué', 'attends', 'viens',
)

MILESTONE_WORD_MAPPINGS: dict[str, tuple[str, ...]] = {
    'premier_cube': ('cube', 'boîte'),
    'premier_visage': ('visage', 'ami', 'coucou'),
    'naissance': ('bonjour', 'éveil'),
    'anniversaire': ('fête', 'gâteau', 'bougie'),
    'stade': ('grand', 'grandir'),
}

# ---------------------------------------------------------------------------
# Day phases (VIE-06, L3)
# ---------------------------------------------------------------------------
PHASE_MATIN = 'matin'
PHASE_JOURNEE = 'journee'
PHASE_SOIREE = 'soiree'
PHASE_NUIT = 'nuit'
DAY_PHASES = (PHASE_MATIN, PHASE_JOURNEE, PHASE_SOIREE, PHASE_NUIT)

DAY_PHASE_LABELS = {
    PHASE_MATIN: N_('Morning'),
    PHASE_JOURNEE: N_('Daytime'),
    PHASE_SOIREE: N_('Quiet evening'),
    PHASE_NUIT: N_('Night'),
}

DEFAULT_BEDTIME = '22:00'             # Provisional default when not configured in vie table
MORNING_WAKE_HOUR = 7.0               # 07:00 morning wake hour (provisional)
DAY_START_HOUR = 10.0                 # 10:00 full day start hour (provisional)
EVENING_CALM_HOURS_BEFORE_BEDTIME = 2.0  # Evening calm starts 2h before bedtime (provisional)

MIN_BEDTIME_HOUR = 19.0               # Provisional: 19:00 earliest allowed bedtime
MAX_BEDTIME_HOUR = 2.0                # Provisional: 02:00 latest allowed bedtime

# Provisional energy multipliers; physical safety and Stop always take priority.
DAY_PHASE_ENERGY = {
    PHASE_MATIN: 1.2,                 # More energetic in the morning
    PHASE_JOURNEE: 1.0,               # Normal activity
    PHASE_SOIREE: 0.7,                # Calmer and sleepier in evening
    PHASE_NUIT: 0.3,                  # Quiet, sleepier at night
}

# ---------------------------------------------------------------------------
# Absence and reunions (K5, VIE-10, VIE-11)
# ---------------------------------------------------------------------------
ABSENCE_REUNION_DAYS = 2.0            # After 2 days: slower wake-up and reunion joy (VIE-10)
ABSENCE_NEUTRAL_HOURS = 24.0          # After 24h: moods reset to 0, needs to medium (VIE-11)
ABSENCE_WARM_DAYS = 7.0               # Provisional: 7 days reunion threshold
ABSENCE_INTENSE_DAYS = 30.0           # Provisional: 30 days reunion threshold

REUNION_LEVEL_NONE = 'none'
REUNION_LEVEL_RETROUVAILLES = 'retrouvailles'
REUNION_LEVEL_CHALEUREUX = 'chaleureux'
REUNION_LEVEL_INTENSE = 'intense'

# Provisional joy multipliers; none can reduce a state or change temperament.
REUNION_JOY_SCALES = {
    REUNION_LEVEL_NONE: 1.0,
    REUNION_LEVEL_RETROUVAILLES: 1.5,
    REUNION_LEVEL_CHALEUREUX: 2.0,
    REUNION_LEVEL_INTENSE: 2.5,
}

# ---------------------------------------------------------------------------
# Milestones (VIE-07, L4, docs/specs/memory.md)
# ---------------------------------------------------------------------------
MILESTONE_TYPES = ('naissance', 'premier_visage', 'premier_cube', 'anniversaire', 'stade', 'competence', 'personne')
ANNIVERSARY_WEEK_DAYS = 7             # 1 week anniversary (VIE-07, L4)


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class Experience:
    """Shared experiences that contribute to growing up (L1, VIE-03)."""
    visits: int = 0
    games: int = 0
    skills: int = 0


@dataclass(frozen=True)
class StageResult:
    """Result of determining the current stage and progress towards the next."""
    stage: str
    age_days: float
    next_stage: str | None
    needs: dict[str, Any]
    explanation: str


@dataclass(frozen=True)
class StageBehavior:
    """Behavioural modifiers associated with a stage (VIE-04, VIE-05, VIE-08)."""
    stage: str
    speed_factor: float
    hesitation: float
    activity_level: float
    speech_mode: str
    max_vocabulary: int
    can_speak_names: bool
    can_speak_sentences: bool
    unlocked_games: tuple[str, ...]
    unlocked_tricks: tuple[str, ...]


@dataclass(frozen=True)
class DayPhase:
    """Behavioural modulation from time of day and bedtime (L3, VIE-06)."""
    phase: str
    energy_factor: float
    sleepy: bool
    quiet_reactions: bool
    wants_charger_sleep: bool
    label: str


@dataclass
class Milestone:
    """A milestone entry for the life journal (docs/specs/memory.md)."""
    type: str
    texte: str
    sujet: str | None = None
    a: str | None = None

    def __getitem__(self, key: str):
        """Expose a field using the memory row interface."""
        if hasattr(self, key):
            return getattr(self, key)
        raise KeyError(key)

    def get(self, key: str, default=None):
        """Read a field with a default, like a memory dictionary."""
        return getattr(self, key, default)

    def to_dict(self) -> dict[str, Any]:
        """Return fresh fields matching the jalons table."""
        return {'a': self.a, 'type': self.type, 'sujet': self.sujet, 'texte': self.texte}


@dataclass(frozen=True)
class AbsenceResult:
    """Outcome of returning after an absence (K5, VIE-10, VIE-11)."""
    absence_days: float
    level: str
    slow_wake: bool
    joy_scale: float
    reset_moods: bool
    reset_needs: bool
    temperament_preserved: bool
    guilt: bool
    greeting: str


# ---------------------------------------------------------------------------
# Timestamp and datetime helpers
# ---------------------------------------------------------------------------
def to_datetime(val: Any) -> datetime:
    """Convert an epoch float/int, ISO string, or datetime to a UTC datetime."""
    if isinstance(val, datetime):
        return (val if val.tzinfo is not None else val.replace(tzinfo=timezone.utc)).astimezone(timezone.utc)
    if isinstance(val, (int, float)):
        return datetime.fromtimestamp(val, timezone.utc)
    if isinstance(val, str):
        s = val.strip().replace('Z', '+00:00')
        return to_datetime(datetime.fromisoformat(s))
    raise ValueError(_('Invalid date: {date}', date=val))


def parse_timestamp(val: Any) -> float:
    """Convert a timestamp (epoch float/int, ISO string, or datetime) to seconds since epoch."""
    if val is None:
        raise ValueError(_('Missing date'))
    if isinstance(val, (int, float)):
        return float(val)
    return to_datetime(val).timestamp()


def format_iso(dt_or_ts: Any) -> str:
    """Return a fixed-width UTC ISO 8601 string ending in 'Z'."""
    dt = to_datetime(dt_or_ts)
    dt_utc = dt.astimezone(timezone.utc)
    return dt_utc.strftime('%Y-%m-%dT%H:%M:%S.%f')[:-3] + 'Z'


def add_months(dt: datetime, n: int) -> datetime:
    """Add n calendar months to dt, adjusting day to last day of month if necessary.

    Properly handles month ends and leap years (e.g. Jan 31 -> Feb 28/29).
    """
    total_months = dt.year * MONTHS_PER_YEAR + (dt.month - 1) + n
    target_year = total_months // MONTHS_PER_YEAR
    target_month = total_months % MONTHS_PER_YEAR + 1
    max_days = calendar.monthrange(target_year, target_month)[1]
    target_day = min(dt.day, max_days)
    return dt.replace(year=target_year, month=target_month, day=target_day)


# ---------------------------------------------------------------------------
# Holidays mode helpers (K6, VIE-12)
# ---------------------------------------------------------------------------
def is_on_holidays(vacances_depuis: Any) -> bool:
    """Return True if holiday mode is active (vacances_depuis is set)."""
    return vacances_depuis is not None and vacances_depuis != ''


def effective_time_with_holidays(
    now: Any,
    vacances_depuis: Any = None,
    vacances_jusqu_a: Any = None,
    vacances_cumul_s: float = 0.0,
) -> float:
    """Compute effective time: while on holidays, time is frozen at vacances_depuis.

    If vacances_jusqu_a is specified and now > vacances_jusqu_a, the completed
    holiday interval is deducted. This is an absolute effective clock; use
    effective_needs_duration for elapsed needs time (it clips interval overlap).
    """
    now_ts = parse_timestamp(now) - max(0.0, vacances_cumul_s)
    if not is_on_holidays(vacances_depuis):
        return now_ts
    start_hol = parse_timestamp(vacances_depuis) - max(0.0, vacances_cumul_s)
    if vacances_jusqu_a is None:
        return min(now_ts, start_hol)
    end_hol = max(start_hol, parse_timestamp(vacances_jusqu_a) - max(0.0, vacances_cumul_s))
    if now_ts <= end_hol:
        return min(now_ts, start_hol)
    hol_duration = max(0.0, end_hol - start_hol)
    return now_ts - hol_duration


# ---------------------------------------------------------------------------
# Age and Stage determination (L1, VIE-03, VIE-04)
# ---------------------------------------------------------------------------
def compute_age(
    naissance_a: Any,
    now: Any,
    vacances_depuis: Any = None,
    vacances_jusqu_a: Any = None,
    vacances_cumul_s: float = 0.0,
) -> float:
    """Return age in seconds since birth, taking holiday freeze into account."""
    if naissance_a is None:
        return 0.0
    return effective_absence_duration(naissance_a, now, vacances_depuis, vacances_jusqu_a, vacances_cumul_s)


def compute_age_days(
    naissance_a: Any,
    now: Any,
    vacances_depuis: Any = None,
    vacances_jusqu_a: Any = None,
    vacances_cumul_s: float = 0.0,
) -> float:
    """Return age in days since birth, taking holiday freeze into account."""
    return compute_age(naissance_a, now, vacances_depuis, vacances_jusqu_a, vacances_cumul_s) / DAY


def format_age(age_seconds: float) -> str:
    """Format age in seconds into a friendly localized string."""
    if age_seconds < HOUR:
        return _('less than an hour')
    if age_seconds < DAY:
        hours = int(age_seconds // HOUR)
        return _('{count} hours', count=hours) if hours > 1 else _('{count} hour', count=hours)
    days = int(age_seconds // DAY)
    return _('{count} days', count=days) if days > 1 else _('{count} day', count=days)


def _extract_experience(experience: Any = None, visits: int = 0, games: int = 0, skills: int = 0) -> Experience:
    """Normalize caller-supplied visit, game and learned-skill counts."""
    if isinstance(experience, Experience):
        return experience
    if isinstance(experience, dict):
        return Experience(
            visits=experience.get('visits', visits),
            games=experience.get('games', games),
            skills=experience.get('skills', skills),
        )
    return Experience(visits=visits, games=games, skills=skills)


def determine_stage(
    age_days: float,
    current_stage: str | None = STADE_BEBE,
    experience: Any = None,
    visits: int = 0,
    games: int = 0,
    skills: int = 0,
    name: str = 'Cozmo',
    allow_progression: bool = True,
    require_skills: bool = True,
) -> StageResult:
    """Determine current stage and what is needed for the next stage (VIE-03, L1).

    Stages:
    - bebe: initial stage
    - enfant: requires age >= 3 days, >= 3 visits, >= 2 games, >= 0 skills
    - adulte: requires age >= 30 days, >= 15 visits, >= 10 games, >= 3 skills

    Never regresses: if current_stage is already at or above a stage, it is preserved.
    With allow_progression=False (holidays), preserve the stage but still explain
    the next-stage requirements from the supplied experience.
    The live session passes require_skills=False until competency acquisition is
    implemented. Keep the explicit skill-aware model available for future callers.
    """
    bot_name = str(name).strip() if name and str(name).strip() else 'Cozmo'
    exp = _extract_experience(experience, visits, games, skills)
    current_order = STADE_ORDER.get(current_stage, 0)

    # Check criteria for adulte
    can_be_adulte = (
        age_days >= STAGE_ADULTE_MIN_DAYS
        and exp.visits >= STAGE_ADULTE_MIN_VISITS
        and exp.games >= STAGE_ADULTE_MIN_GAMES
        and (not require_skills or exp.skills >= STAGE_ADULTE_MIN_SKILLS)
    )
    # Check criteria for enfant
    can_be_enfant = (
        age_days >= STAGE_ENFANT_MIN_DAYS
        and exp.visits >= STAGE_ENFANT_MIN_VISITS
        and exp.games >= STAGE_ENFANT_MIN_GAMES
        and (not require_skills or exp.skills >= STAGE_ENFANT_MIN_SKILLS)
    )

    computed_order = 0
    if can_be_adulte:
        computed_order = STADE_ORDER[STADE_ADULTE]
    elif can_be_enfant:
        computed_order = STADE_ORDER[STADE_ENFANT]

    # Progression only: never regress as a punishment
    effective_order = max(current_order, computed_order) if allow_progression else current_order
    stage = STADES[effective_order]

    # Next stage requirements and explanation
    if stage == STADE_BEBE:
        next_stage = STADE_ENFANT
        diff_days = max(0.0, STAGE_ENFANT_MIN_DAYS - age_days)
        diff_visits = max(0, STAGE_ENFANT_MIN_VISITS - exp.visits)
        diff_games = max(0, STAGE_ENFANT_MIN_GAMES - exp.games)
        diff_skills = max(0, STAGE_ENFANT_MIN_SKILLS - exp.skills) if require_skills else 0
        needs = {
            'days': diff_days,
            'visits': diff_visits,
            'games': diff_games,
            'skills': diff_skills,
        }
        parts = []
        if diff_days > 0:
            d_ceil = math.ceil(diff_days)
            parts.append(_('{count} days of age', count=d_ceil) if d_ceil > 1 else _('{count} day of age', count=d_ceil))
        if diff_visits > 0:
            parts.append(_('{count} visits', count=diff_visits) if diff_visits > 1 else _('{count} visit', count=diff_visits))
        if diff_games > 0:
            parts.append(_('{count} games', count=diff_games) if diff_games > 1 else _('{count} game', count=diff_games))
        if diff_skills > 0:
            parts.append(_('{count} skills', count=diff_skills) if diff_skills > 1 else _('{count} skill', count=diff_skills))

        if not parts:
            explanation = _('Ready for the child stage!')
        elif len(parts) == 1:
            explanation = _('To become a child, he still needs {requirements}.', requirements=parts[0])
        else:
            explanation = _('To become a child, he still needs {requirements}.', requirements=_('{items} and {last}', items=', '.join(parts[:-1]), last=parts[-1]))

    elif stage == STADE_ENFANT:
        next_stage = STADE_ADULTE
        diff_days = max(0.0, STAGE_ADULTE_MIN_DAYS - age_days)
        diff_visits = max(0, STAGE_ADULTE_MIN_VISITS - exp.visits)
        diff_games = max(0, STAGE_ADULTE_MIN_GAMES - exp.games)
        diff_skills = max(0, STAGE_ADULTE_MIN_SKILLS - exp.skills) if require_skills else 0
        needs = {
            'days': diff_days,
            'visits': diff_visits,
            'games': diff_games,
            'skills': diff_skills,
        }
        parts = []
        if diff_days > 0:
            d_ceil = math.ceil(diff_days)
            parts.append(_('{count} days of age', count=d_ceil) if d_ceil > 1 else _('{count} day of age', count=d_ceil))
        if diff_visits > 0:
            parts.append(_('{count} visits', count=diff_visits) if diff_visits > 1 else _('{count} visit', count=diff_visits))
        if diff_games > 0:
            parts.append(_('{count} games', count=diff_games) if diff_games > 1 else _('{count} game', count=diff_games))
        if diff_skills > 0:
            parts.append(_('{count} skills', count=diff_skills) if diff_skills > 1 else _('{count} skill', count=diff_skills))

        if not parts:
            explanation = _('Ready for the adult stage!')
        elif len(parts) == 1:
            explanation = _('To become an adult, he still needs {requirements}.', requirements=parts[0])
        else:
            explanation = _('To become an adult, he still needs {requirements}.', requirements=_('{items} and {last}', items=', '.join(parts[:-1]), last=parts[-1]))

    else:
        next_stage = None
        needs = {}
        explanation = _('{name} has reached the adult stage.', name=bot_name)

    return StageResult(
        stage=stage,
        age_days=age_days,
        next_stage=next_stage,
        needs=needs,
        explanation=explanation,
    )


def compute_stage(life: dict[str, Any] | None, now: Any, experience: Any = None,
                  vacances_jusqu_a: Any = None,
                  vacances_cumul_s: float | None = None, require_skills: bool = True) -> StageResult:
    """Derive a nonregressing stage from a Memoire.life() snapshot and now.

    Visits count encounters with people, games count completed shared games,
    skills count acquired competencies. Numeric promotion thresholds are
    provisional; a baby need not have learned a motor skill to become a child.
    No value is persisted here. Save the returned stage and transition time in
    the session, keeping the previous stage as the floor on subsequent calls.
    """
    life = life or {}
    age = compute_age_days(life.get('naissance_a'), now,
                           life.get('vacances_depuis'), vacances_jusqu_a,
                           life.get('vacances_cumul_s', 0.0) if vacances_cumul_s is None
                           else vacances_cumul_s)
    if is_on_holidays(life.get('vacances_depuis')):
        start = parse_timestamp(life['vacances_depuis'])
        if parse_timestamp(now) >= start and (vacances_jusqu_a is None
                or parse_timestamp(now) < parse_timestamp(vacances_jusqu_a)):
            # No growth while asleep, even if supplied counts were refreshed.
            return determine_stage(age, life.get('stade'), experience, name=life.get('nom'),
                                   allow_progression=False, require_skills=require_skills)
    if life.get('naissance_a') is None:
        return determine_stage(age, life.get('stade'), name=life.get('nom'), require_skills=require_skills)
    return determine_stage(age, life.get('stade'), experience, name=life.get('nom'), require_skills=require_skills)


def explain_next_stage_needs(
    current_stage: str | None,
    age_days: float,
    experience: Any = None,
    visits: int = 0,
    games: int = 0,
    skills: int = 0,
    name: str = 'Cozmo',
) -> str:
    """Return the French explanation of what is required to reach the next stage."""
    res = determine_stage(
        age_days,
        current_stage=current_stage,
        experience=experience,
        visits=visits,
        games=games,
        skills=skills,
        name=name,
    )
    return res.explanation


# ---------------------------------------------------------------------------
# Activity requirements and stage behaviours (VIE-04, VIE-05, VIE-08, L5)
# ---------------------------------------------------------------------------
def get_unlocked_activities(
    stage: str | None,
    skills: Sequence[str] = (),
    requirements: dict[str, dict[str, Any]] | None = None,
) -> tuple[str, ...]:
    """Return activities (games or tricks) unlocked for given stage and skills (VIE-08, L5)."""
    if requirements is None:
        requirements = GAME_REQUIREMENTS
    current_order = STADE_ORDER.get(stage, 0)
    unlocked = []
    for name, req in requirements.items():
        req_order = STADE_ORDER.get(req.get('stage', STADE_BEBE), 0)
        req_skills = req.get('skills', ())
        if current_order >= req_order and all(s in skills for s in req_skills):
            unlocked.append(name)
    return tuple(unlocked)


def get_unlocked_games(stage: str | None, skills: Sequence[str] = ()) -> tuple[str, ...]:
    """Return games unlocked for the given stage and skills (VIE-08, L5)."""
    return get_unlocked_activities(stage, skills, GAME_REQUIREMENTS)


def get_unlocked_tricks(stage: str | None, skills: Sequence[str] = ()) -> tuple[str, ...]:
    """Return tricks unlocked for the given stage and skills (VIE-08, L5)."""
    return get_unlocked_activities(stage, skills, TRICK_REQUIREMENTS)


def get_stage_behavior(stage: str | None, skills: Sequence[str] = ()) -> StageBehavior:
    """Return behavioural parameters associated with the given stage (VIE-04, VIE-05, VIE-08).

    Falls back to STADE_BEBE for None or unknown values. Returns adult only for STADE_ADULTE.
    """
    if stage == STADE_ENFANT:
        return StageBehavior(
            stage=STADE_ENFANT,
            speed_factor=BEHAVIOR_ENFANT_SPEED_FACTOR,
            hesitation=BEHAVIOR_ENFANT_HESITATION,
            activity_level=BEHAVIOR_ENFANT_ACTIVITY_LEVEL,
            speech_mode=SPEECH_MOTS_SIMPLES,
            max_vocabulary=BEHAVIOR_ENFANT_MAX_VOCABULARY,
            can_speak_names=True,
            can_speak_sentences=False,
            unlocked_games=get_unlocked_games(STADE_ENFANT, skills),
            unlocked_tricks=get_unlocked_tricks(STADE_ENFANT, skills),
        )
    if stage == STADE_ADULTE:
        return StageBehavior(
            stage=STADE_ADULTE,
            speed_factor=BEHAVIOR_ADULTE_SPEED_FACTOR,
            hesitation=BEHAVIOR_ADULTE_HESITATION,
            activity_level=BEHAVIOR_ADULTE_ACTIVITY_LEVEL,
            speech_mode=SPEECH_PHRASES_COURTES,
            max_vocabulary=BEHAVIOR_ADULTE_MAX_VOCABULARY,
            can_speak_names=True,
            can_speak_sentences=True,
            unlocked_games=get_unlocked_games(STADE_ADULTE, skills),
            unlocked_tricks=get_unlocked_tricks(STADE_ADULTE, skills),
        )
    # Default / fallback to STADE_BEBE for None, STADE_BEBE, or unknown strings
    return StageBehavior(
        stage=STADE_BEBE,
        speed_factor=BEHAVIOR_BEBE_SPEED_FACTOR,
        hesitation=BEHAVIOR_BEBE_HESITATION,
        activity_level=BEHAVIOR_BEBE_ACTIVITY_LEVEL,
        speech_mode=SPEECH_BABILLAGE,
        max_vocabulary=BEHAVIOR_BEBE_MAX_VOCABULARY,
        can_speak_names=False,
        can_speak_sentences=False,
        unlocked_games=get_unlocked_games(STADE_BEBE, skills),
        unlocked_tricks=get_unlocked_tricks(STADE_BEBE, skills),
    )


# ---------------------------------------------------------------------------
# Speech and vocabulary derivation (VIE-05, L2)
# ---------------------------------------------------------------------------
def derive_vocabulary(
    stage: str | None,
    milestones: Iterable[Any] = (),
    known_people: Sequence[str] = (),
) -> dict[str, Any]:
    """Derive allowed speech vocabulary and unlocked words from stage and milestones (VIE-05, L2).

    Pure decision function.
    - Baby: babbling only, no words, no names.
    - Child: simple words unlocked by milestones and base vocabulary, plus known people's names.
    - Adult: wider vocabulary and short sentences.
    """
    if stage == STADE_ENFANT:
        speech_mode = SPEECH_MOTS_SIMPLES
        max_voc = BEHAVIOR_ENFANT_MAX_VOCABULARY
        can_names = True
        can_sentences = False
        words = set(BASE_WORDS_ENFANT)
    elif stage == STADE_ADULTE:
        speech_mode = SPEECH_PHRASES_COURTES
        max_voc = BEHAVIOR_ADULTE_MAX_VOCABULARY
        can_names = True
        can_sentences = True
        words = set(BASE_WORDS_ADULTE)
    else:
        # Baby or unknown
        return {
            'speech_mode': SPEECH_BABILLAGE,
            'max_vocabulary': BEHAVIOR_BEBE_MAX_VOCABULARY,
            'can_speak_names': False,
            'can_speak_sentences': False,
            'allowed_words': (),
            'known_names': (),
            'vocabulary_count': 0,
        }

    # Materialize once: callers may pass a generator.
    milestones = tuple(milestones or ())
    # Unlock words from milestones
    for m in milestones:
        m_type = m.get('type') if isinstance(m, dict) else getattr(m, 'type', None)
        if m_type in MILESTONE_WORD_MAPPINGS:
            words.update(MILESTONE_WORD_MAPPINGS[m_type])
        if m_type == 'competence':
            comp = m.get('sujet') if isinstance(m, dict) else getattr(m, 'sujet', None)
            if comp and isinstance(comp, str):
                words.add(comp)

    # Extract names
    names = set()
    for p in (known_people or ()):
        p_clean = p[len('personne:'):] if (isinstance(p, str) and p.startswith('personne:')) else str(p)
        if p_clean.strip():
            names.add(p_clean.strip())

    for m in (milestones or ()):
        m_type = m.get('type') if isinstance(m, dict) else getattr(m, 'type', None)
        if m_type == 'personne':
            m_sujet = m.get('sujet') if isinstance(m, dict) else getattr(m, 'sujet', None)
            if m_sujet and isinstance(m_sujet, str):
                name = m_sujet[len('personne:'):] if m_sujet.startswith('personne:') else m_sujet
                if name.strip():
                    names.add(name.strip())

    sorted_words = tuple(sorted(words)[:max_voc])
    sorted_names = tuple(sorted(names)[:max(0, max_voc - len(sorted_words))])

    return {
        'speech_mode': speech_mode,
        'max_vocabulary': max_voc,
        'can_speak_names': can_names,
        'can_speak_sentences': can_sentences,
        'allowed_words': sorted_words,
        'known_names': sorted_names,
        'vocabulary_count': len(sorted_words) + len(sorted_names),
    }


# ---------------------------------------------------------------------------
# Day phases (L3, VIE-06)
# ---------------------------------------------------------------------------
def _parse_hour(time_val: Any) -> float:
    """Read local clock fields (aware datetimes retain their supplied timezone).

    Numeric values are decimal hours, never epoch timestamps. Invalid clock
    values raise ValueError instead of silently wrapping into another day.
    """
    if isinstance(time_val, (datetime, dttime)):
        return (time_val.hour + time_val.minute / MINUTES_PER_HOUR
                + time_val.second / HOUR + time_val.microsecond / 1_000_000 / HOUR)
    if isinstance(time_val, (int, float)):
        hour = float(time_val)
    elif isinstance(time_val, str):
        parts = time_val.strip().split(':')
        if not 1 <= len(parts) <= 3:
            raise ValueError(_('Invalid time format'))
        hour = float(parts[0])
        minute = float(parts[1]) if len(parts) > 1 else 0.0
        second = float(parts[2]) if len(parts) > 2 else 0.0
        if not (0 <= minute < MINUTES_PER_HOUR and 0 <= second < MINUTE):
            raise ValueError(_('Invalid time format'))
        hour += minute / MINUTES_PER_HOUR + second / HOUR
    else:
        raise ValueError(_('Invalid time format'))
    if not math.isfinite(hour) or not 0 <= hour < HOURS_PER_DAY:
        raise ValueError(_('Time outside the day'))
    return hour


def clamp_bedtime_hour(bed_hour: Any) -> float:
    """Normalize bedtime to the overnight range, else return the default.

    Provisional allowed range: [19:00, 24:00) U [00:00, 02:00]. Invalid or
    out-of-range settings fall back without raising; they never wrap into day.
    """
    if not is_valid_bedtime(bed_hour):
        return _parse_hour(DEFAULT_BEDTIME)
    return _parse_hour(bed_hour)


def is_valid_bedtime(bedtime: Any) -> bool:
    """Return whether bedtime is a clock value in the allowed overnight range."""
    try:
        hour = _parse_hour(bedtime)
        return hour >= MIN_BEDTIME_HOUR or hour <= MAX_BEDTIME_HOUR
    except (TypeError, ValueError):
        return False


def is_in_time_interval(t: float, start: float, end: float) -> bool:
    """Return True if time t (0 <= t < 24) is within [start, end) modulo 24."""
    t = t % HOURS_PER_DAY
    start = start % HOURS_PER_DAY
    end = end % HOURS_PER_DAY
    if start == end:
        return False
    if start < end:
        return start <= t < end
    return t >= start or t < end


def compute_day_phase(local_time: Any, bedtime: Any = DEFAULT_BEDTIME) -> DayPhase:
    """Determine the day phase from local time and bedtime (L3, VIE-06).

    Datetimes must already be in the person's local timezone; this module never
    reads the machine timezone. Bedtimes outside the allowed overnight range
    fall back to DEFAULT_BEDTIME without raising an error.
    wants_charger_sleep is only an intention: the session must check the charger
    and physical safety before acting. All phase boundaries are provisional.

    Day phases:
    - morning wake (matin): waking up, high energy
    - day (journee): active
    - evening calm (soiree): calm, winding down
    - night (nuit): sleepier, no loud reactions, goes to sleep if on charger
    """
    if bedtime is None:
        bedtime = DEFAULT_BEDTIME
    t = _parse_hour(local_time)
    bed = clamp_bedtime_hour(bedtime)
    calm_start = (bed - EVENING_CALM_HOURS_BEFORE_BEDTIME) % HOURS_PER_DAY

    if is_in_time_interval(t, bed, MORNING_WAKE_HOUR):
        phase = PHASE_NUIT
    elif is_in_time_interval(t, MORNING_WAKE_HOUR, DAY_START_HOUR):
        phase = PHASE_MATIN
    elif is_in_time_interval(t, calm_start, bed):
        phase = PHASE_SOIREE
    else:
        phase = PHASE_JOURNEE

    return DayPhase(
        phase=phase,
        energy_factor=DAY_PHASE_ENERGY[phase],
        sleepy=(phase in (PHASE_NUIT, PHASE_SOIREE)),
        quiet_reactions=(phase == PHASE_NUIT),
        wants_charger_sleep=(phase == PHASE_NUIT),
        label=i18n._(DAY_PHASE_LABELS[phase]),
    )


# ---------------------------------------------------------------------------
# Milestones due computation (VIE-07, L4, idempotent)
# ---------------------------------------------------------------------------
def due_milestones(
    naissance_a: Any,
    now: Any,
    existing_milestones: Iterable[Any] = (),
    current_stage: str | None = STADE_BEBE,
    first_face: bool = False,
    first_cube: bool = False,
    skills: Sequence[str] = (),
    vacances_depuis: Any = None,
    vacances_jusqu_a: Any = None,
    name: str = 'Cozmo',
    known_people: Sequence[str] = (),
    stade_depuis: Any = None,
    vacances_cumul_s: float = 0.0,
) -> list[Milestone]:
    """Return unrecorded life milestones in chronological order, without side effects.

    Accepts dictionaries from Memoire.milestones() or Milestone objects. Identity
    is (type, subject), independent of wording or a later change of robot name;
    birth, first face and first cube are singletons. Birth and missed calendar
    anniversaries are caught up, with a single yearly celebration at multiples
    of twelve months. Month-end dates are always computed from the birth date.

    Only the supplied current stage is recorded: never invent an intermediate
    stage or its date. Pass life.stade_depuis for its known date; otherwise now is
    used. Firsts, skills and people are observations supplied by the caller.
    During holidays, only previously due calendar milestones are caught up;
    new observations and stage changes wait until return.

    Completed holiday seconds are supplied through vacances_cumul_s; the session
    persists this total using end_holidays (see the module persistence contract).
    """
    if naissance_a is None:
        return []
    birth_dt = to_datetime(naissance_a)
    now_ts = parse_timestamp(now)
    if now_ts < birth_dt.timestamp():
        return []
    bot_name = str(name).strip() if name and str(name).strip() else 'Cozmo'
    age_now = birth_dt + timedelta(seconds=compute_age(
        naissance_a, now, vacances_depuis, vacances_jusqu_a, vacances_cumul_s))

    signatures = set()
    legacy_dates = set()
    singletons = {'naissance', 'premier_visage', 'premier_cube'}
    for milestone in existing_milestones or ():
        kind = milestone.get('type')
        subject = _normalize_subject(milestone.get('sujet'))
        signatures.add((kind, None if kind in singletons else subject))
        if subject is None and kind == 'anniversaire' and milestone.get('a') is not None:
            legacy_dates.add((kind, format_iso(milestone.get('a'))))

    candidates = [Milestone('naissance', _('Birth of {name}.', name=bot_name), a=format_iso(birth_dt))]

    def calendar_date(date):
        """Convert an effective age deadline back to a real journal timestamp."""
        timestamp = date.timestamp() + max(0.0, vacances_cumul_s)
        if is_on_holidays(vacances_depuis) and vacances_jusqu_a is not None:
            start = parse_timestamp(vacances_depuis)
            end = max(start, parse_timestamp(vacances_jusqu_a))
            if timestamp > start and now_ts >= end:
                timestamp += end - start
        return format_iso(timestamp)

    week = birth_dt + timedelta(days=ANNIVERSARY_WEEK_DAYS)
    if week <= age_now:
        candidates.append(Milestone('anniversaire', _('1 week with {name}!', name=bot_name),
                                    '1_semaine', calendar_date(week)))
    month = 1
    while add_months(birth_dt, month) <= age_now:
        date = add_months(birth_dt, month)
        if month % MONTHS_PER_YEAR == 0:
            years = month // MONTHS_PER_YEAR
            unit = 'an' if years == 1 else 'ans'
            subject = f'{years}_{unit}'
            text = _('{years} years with {name}!', years=years, name=bot_name) if years > 1 else _('1 year with {name}!', name=bot_name)
        else:
            subject = f'{month}_mois'
            text = _('{months} months with {name}!', months=month, name=bot_name)
        candidates.append(Milestone('anniversaire', text, subject, calendar_date(date)))
        month += 1

    holiday_active = (
        is_on_holidays(vacances_depuis)
        and now_ts >= parse_timestamp(vacances_depuis)
        and (vacances_jusqu_a is None or now_ts < parse_timestamp(vacances_jusqu_a))
    )
    if not holiday_active:
        stage_date = to_datetime(stade_depuis) if stade_depuis is not None else to_datetime(now)
        if current_stage in (STADE_ENFANT, STADE_ADULTE) and birth_dt <= stage_date <= to_datetime(now):
            label = i18n._(STADE_LABELS[current_stage]).lower()
            candidates.append(Milestone('stade', _('{name} moves to the {stage} stage.', name=bot_name, stage=label),
                                        current_stage, format_iso(stage_date)))
        for observed, kind, text in (
            (first_face, 'premier_visage', _('First face discovered!')),
            (first_cube, 'premier_cube', _('First cube explored!')),
        ):
            if observed:
                candidates.append(Milestone(kind, text, a=format_iso(now)))
        for skill in skills:
            candidates.append(Milestone('competence', _('New skill acquired: {skill}.', skill=skill),
                                        skill, format_iso(now)))
        for person in known_people:
            person = _normalize_subject(person)
            if person:
                candidates.append(Milestone('personne', _('New person known: {person}.', person=person),
                                            f'personne:{person}', format_iso(now)))

    due = []
    for candidate in candidates:
        signature = (candidate.type, None if candidate.type in singletons
                     else _normalize_subject(candidate.sujet))
        if signature not in signatures and (candidate.type, candidate.a) not in legacy_dates:
            due.append(candidate)
            signatures.add(signature)
    return sorted(due, key=lambda milestone: milestone.a)


# ---------------------------------------------------------------------------
# Absence handling (K5, VIE-11)
# ---------------------------------------------------------------------------
def effective_absence_duration(
    last_activity: Any,
    now: Any,
    vacances_depuis: Any = None,
    vacances_jusqu_a: Any = None,
    vacances_cumul_s: float = 0.0,
) -> float:
    """Return elapsed seconds excluding completed and current holiday time.

    vacances_cumul_s is the completed holiday duration since last_activity;
    for age last_activity is birth, so use the lifetime total. For later
    references subtract the saved cumulative baseline (module contract).
    An explicit vacances_jusqu_a excludes only the overlapping interval and
    must not also be included in vacances_cumul_s.
    """
    if last_activity is None:
        return 0.0
    last_ts = parse_timestamp(last_activity)
    now_ts = parse_timestamp(now)
    elapsed = max(0.0, now_ts - last_ts)
    if is_on_holidays(vacances_depuis):
        start = parse_timestamp(vacances_depuis)
        end = now_ts if vacances_jusqu_a is None else max(start, parse_timestamp(vacances_jusqu_a))
        overlap = max(0.0, min(now_ts, end) - max(last_ts, start))
        elapsed -= overlap
    return max(0.0, elapsed - max(0.0, vacances_cumul_s))


def end_holidays(life: dict[str, Any], now: Any) -> dict[str, Any]:
    """Return life fields to persist at return, without mutating the snapshot.

    Add the nonnegative current holiday duration to vacances_cumul_s and clear
    vacances_depuis. Applying this result before another call makes ending
    holidays idempotent. The session owns persistence of these two fields.
    """
    cumulative = max(0.0, life.get('vacances_cumul_s', 0.0))
    start = life.get('vacances_depuis')
    if is_on_holidays(start):
        cumulative += max(0.0, parse_timestamp(now) - parse_timestamp(start))
    return {'vacances_depuis': None, 'vacances_cumul_s': cumulative}


def effective_needs_duration(last_update: Any, now: Any, vacances_depuis: Any = None,
                             vacances_jusqu_a: Any = None,
                             vacances_cumul_s: float = 0.0) -> float:
    """Elapsed seconds for needs, excluding only the overlapping holiday time.

    This is a clock policy, not a needs decay model. The session restores saved
    needs unchanged during holidays and applies the absence neutralization
    decision from handle_absence after ordinary offline time.
    """
    return effective_absence_duration(last_update, now, vacances_depuis, vacances_jusqu_a, vacances_cumul_s)


def handle_absence(
    last_activity: Any,
    now: Any,
    vacances_depuis: Any = None,
    vacances_jusqu_a: Any = None,
    vacances_cumul_s: float = 0.0,
) -> AbsenceResult:
    """Evaluate return after absence without guilt or degradation (K5, VIE-10, VIE-11).

    Only joy scales; no degradation beyond neutral, temperament never changes,
    no guilt or missed-days reproach. When vacances_depuis is set, time does not count.
    """
    if last_activity is None:
        return AbsenceResult(
            absence_days=0.0,
            level=REUNION_LEVEL_NONE,
            slow_wake=False,
            joy_scale=REUNION_JOY_SCALES[REUNION_LEVEL_NONE],
            reset_moods=False,
            reset_needs=False,
            temperament_preserved=True,
            guilt=False,
            greeting=_('Hello!'),
        )

    duration_s = effective_absence_duration(last_activity, now, vacances_depuis, vacances_jusqu_a, vacances_cumul_s)
    absence_days = duration_s / DAY

    # Reunion levels
    if absence_days <= ABSENCE_REUNION_DAYS:
        level = REUNION_LEVEL_NONE
        slow_wake = False
        greeting = _('Hello!')
    elif absence_days < ABSENCE_WARM_DAYS:
        level = REUNION_LEVEL_RETROUVAILLES
        slow_wake = True
        greeting = _('How nice to see you again!')
    elif absence_days < ABSENCE_INTENSE_DAYS:
        level = REUNION_LEVEL_CHALEUREUX
        slow_wake = True
        greeting = _('So happy to see you again!')
    else:
        level = REUNION_LEVEL_INTENSE
        slow_wake = True
        greeting = _('It is such a joy to be together again!')

    # Reset rules (VIE-11, character-states.md):
    # After more than 24h: neutral moods, medium needs, temperament untouched
    reset_after = ABSENCE_NEUTRAL_HOURS * HOUR
    # Holidays restore the saved states exactly, including when pre-holiday
    # inactivity exceeded the neutralization threshold.
    holiday_active = (
        is_on_holidays(vacances_depuis)
        and parse_timestamp(now) >= parse_timestamp(vacances_depuis)
        and (vacances_jusqu_a is None or parse_timestamp(now) <= parse_timestamp(vacances_jusqu_a))
    )
    reset_states = duration_s > reset_after and not holiday_active

    return AbsenceResult(
        absence_days=absence_days,
        level=level,
        slow_wake=slow_wake,
        joy_scale=REUNION_JOY_SCALES[level],
        reset_moods=reset_states,
        reset_needs=reset_states,
        temperament_preserved=True,
        guilt=False,
        greeting=greeting,
    )


# ---------------------------------------------------------------------------
# Life journal formatting (L6)
# ---------------------------------------------------------------------------
def _format_event_text(event: dict[str, Any], name: str = 'Cozmo') -> str:
    """Format a notable event into localized journal text."""
    bot_name = str(name).strip() if name and str(name).strip() else 'Cozmo'
    kind = event.get('type')
    sujet = event.get('sujet')
    donnees = event.get('donnees') or {}

    if kind == 'naissance':
        return _('Birth of {name}.', name=bot_name)
    if kind == 'premier_visage':
        return _('First face discovered.')
    if kind == 'premier_cube':
        return _('First cube explored.')
    if kind == 'anniversaire':
        if sujet == '1_semaine':
            return _('1 week with {name}!', name=bot_name)
        if sujet and sujet.endswith('_mois'):
            num = sujet[:-len('_mois')]
            return _('{months} months with {name}!', months=num, name=bot_name)
        if sujet in ('1_an', '1_ans'):
            return _('1 year with {name}!', name=bot_name)
        if sujet and (sujet.endswith('_ans') or sujet.endswith('_an')):
            num = sujet.split('_')[0]
            return _('{years} years with {name}!', years=num, name=bot_name)
        if sujet:
            clean = sujet.replace('_', ' ')
            return _('Birthday celebrated: {occasion}!', occasion=clean)
        return _('Birthday celebrated with {name}!', name=bot_name)
    if kind == 'stade':
        stade_name = donnees.get('stade') or sujet or _('new stage')
        label = i18n._(STADE_LABELS.get(stade_name, stade_name))
        return _('Moving to the {stage} stage.', stage=label.lower())
    if kind == 'competence':
        comp = donnees.get('nom') or sujet or _('unknown')
        return _('New skill learned: {skill}.', skill=comp)
    if kind in ('personne_connue', 'personne'):
        p_name = sujet[len('personne:'):] if (sujet and sujet.startswith('personne:')) else (sujet or _('friend'))
        return _('New person known: {person}.', person=p_name)
    if kind == 'retrouvailles':
        # Neutral line with no day count (K5, no guilt)
        return _('Warm reunion.')
    return _('Notable event: {event}.', event=kind)


def _normalize_subject(val: Any) -> str | None:
    """Normalize memory person subjects for identity comparisons."""
    if val is None:
        return None
    s = str(val).strip()
    if s.startswith('personne:'):
        return s[len('personne:'):]
    return s


def format_life_journal(
    milestones: Iterable[Any] = (),
    events: Iterable[Any] = (),
    reverse: bool = False,
    name: str = 'Cozmo',
    now: Any = None,
) -> list[str]:
    """Return chronological French journal lines from milestones and notable events.

    Accepts Memoire dictionaries or Milestone objects, including optional empty
    subjects/data. Milestones take precedence over equivalent events; distinct
    reunions on different UTC days remain visible. Journal identity is the
    type, normalized subject and UTC date, independent of mutable wording.
    Unknown notable event types receive generic text. Timezone offsets are compared
    as instants, not as text. If now is provided, future entries are excluded;
    otherwise the caller supplies the complete historical snapshot. No I/O,
    photos, or automatic inference of personal information is performed.
    """
    event_types = {kind: kind for kind in MILESTONE_TYPES}
    event_types['personne_connue'] = 'personne'
    seen = set()
    entries = []

    def entry_date(entry):
        """Return the UTC instant, with undated legacy entries first."""
        date = entry.get('a')
        return parse_timestamp(date) if date is not None else float('-inf')

    for is_milestone, source in ((True, milestones), (False, events)):
        for entry in sorted(source or (), key=entry_date):
            date = entry.get('a')
            timestamp = entry_date(entry)
            if now is not None and timestamp > parse_timestamp(now):
                continue
            kind = entry.get('type')
            subject = entry.get('sujet')
            data = entry.get('donnees') or {}
            if kind == 'stade':
                subject = data.get('stade') or subject
            elif kind == 'competence':
                subject = data.get('nom') or subject
            canonical = event_types.get(kind)
            if kind == 'retrouvailles':
                # One reunion per UTC day, without erasing later reunions.
                signature = (kind, format_iso(date)[:10] if date is not None else None)
            elif canonical:
                identity = _normalize_subject(subject)
                # Journal identity uses the UTC date rather than mutable text.
                signature = (canonical, identity,
                             format_iso(date)[:10] if date is not None else None)
            else:
                signature = (kind, _normalize_subject(subject),
                             format_iso(date)[:10] if date is not None else None)
            if signature in seen:
                continue
            if is_milestone:
                text = entry.get('texte') or _format_event_text(
                    {'type': kind, 'sujet': subject, 'donnees': data}, name)
            else:
                text = _format_event_text({'type': kind, 'sujet': subject, 'donnees': data}, name)
            if text:
                seen.add(signature)
                display_date = format_iso(date)[:10] if date is not None else None
                entries.append((timestamp, f'[{display_date}] {text}' if display_date else text))
    entries.sort(key=lambda item: item[0], reverse=reverse)
    return [text for _unused, text in entries]
