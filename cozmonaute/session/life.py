"""Life state: memory opening, birth, life and needs ticks, holidays, praise.

Part of RobotSession; conventions in cozmonaute/session/__init__.py.
"""

import datetime
import math
import secrets
import threading
import time
from collections import deque
from .. import life as life_module, speech_development
from ..memory import MemoryClosed
from ..i18n import _
from ..world_model import CUBES


class LifeMixin:
    """Life state: memory opening, birth, life and needs ticks, holidays, praise."""

    LIFE_UPDATE_PERIOD = 60.0
    NEEDS_REST_PERIOD = 300.0
    NEEDS_ACTIVITY_PERIOD = 20 * 60.0
    NEEDS_ACTIVITY_WINDOW = 60 * 60.0

    def _init_life_state(self):
        # Its life (docs/use-cases/a-birth-daily-life.md), read from the memory when it opens.
        self.memory_opening = False         # the memory of this connection is being opened and read
        self.life = None                    # {'naissance_a', 'nom'}, None until the memory was read
        self.newborn = False                # no birth in the memory: companion mode starts with the birth
        self.birth_sequence = None          # chosen once for this pending birth; kept through Stop/disconnection
        self.birth_sequence_robot = None    # a different robot must get its own choice
        self.pending_birth_sequences = {}   # robot serial -> story, until its birth completes or is erased
        self.first_face_pending = False     # born, and no face seen yet
        self.reunion = None                 # {'days', 'people', 'slow_wake'}: a long absence, until a face is met
        self.mood_holiday_started = None
        self.mood_holiday_offset = 0.0
        self.life_updated_at = None
        self.life_generation = 0            # RAM version: every life setter invalidates pending disk snapshots
        self.life_paused = False
        self.life_refresh_lock = threading.Lock()
        self.life_info = None
        self.stage_behavior = None
        self.day_phase = None
        self.needs_activity_at = None
        self.needs_was_active = False
        self.needs_activity_intervals = deque()
        self.needs_rest_since = None

    def _open_memory(self, client, generation):
        try:
            self._read_memory(client, generation)
        finally:
            self._refresh_memory_safely()
            with self.lock:
                if self.connection_generation == generation:
                    self.memory_opening = False
            self._warm_fast_reactions(client, generation)

    def _read_memory(self, client, generation):
        """Open this robot's memory outside the robot lock; a robot without a serial keeps none."""
        serial = getattr(client, 'serial_number', None)
        if type(serial) is not int or not 0 < serial < 2**32:
            return
        try:
            token = self.memoire.open(serial)
        except Exception as exc:
            self._event(_('Memory unavailable: {error}', error=type(exc).__name__))
            return
        with self.lock:
            life_generation = self.life_generation
        try:
            states = self.memoire.load_states()
            needs_saved = self.memoire.state_details('besoins')
            places = {name: fact['valeur'] for name in CUBES for fact in self.memoire.facts(name[-5:].lower())
                      if fact['predicat'] == 'dernier_endroit'}
            life = self.memoire.life() or {}
            milestone_rows = self.memoire.milestones()
            milestones = {m['type'] for m in milestone_rows}
            discoveries = {name[-5:].lower() for name in CUBES
                           if any(f['predicat'] == 'decouvert' for f in self.memoire.facts(name[-5:].lower()))}
            discoveries.update(m['sujet'] for m in milestone_rows if m['type'] == 'premier_cube' and m['sujet'])
            colors = {name: fact['valeur'] for name in CUBES for fact in self.memoire.facts(name[-5:].lower())
                      if fact['predicat'] == 'couleur'}
            erased = self.memoire.state_details('jalons_effaces') or {}
            milestones.update(kind for kind, subject in erased.get('signatures', []))
            people = set(self.memoire.people())
        except MemoryClosed:
            states, places, life, milestones, people = None, {}, None, set(), set()
            discoveries, colors = set(), {}
        with self.lock:
            current = self.client is client and self.connection_generation == generation
            # The snapshot also restores moods, needs and places; an intervening setter
            # (especially erasure or holidays) invalidates all of that evidence together.
            snapshot_current = current and life_generation == self.life_generation
            if snapshot_current and states is not None:
                # A cumulative holiday counter needs a baseline at each saved reference.
                baseline = (needs_saved or {}).get('vacances_cumul_s', life.get('vacances_cumul_s', 0.0))
                holiday_delta = max(0.0, life.get('vacances_cumul_s', 0.0) - baseline)
                now_wall = self.memoire.clock()
                from ..memory import from_iso, iso
                adjusted = {name: (value, age, iso(now_wall - life_module.effective_needs_duration(
                    from_iso(saved_at), now_wall, life.get('vacances_depuis'), vacances_cumul_s=holiday_delta)))
                            for name, (value, age, saved_at) in states.items()}
                self.mood_holiday_started = time.monotonic() if life.get('vacances_depuis') else None
                self.mood_holiday_offset = 0.0
                self.humeurs.restore(adjusted)
                saved_at = states.get('besoins', (0, 0, None))[2]
                elapsed = life_module.effective_needs_duration(from_iso(saved_at), now_wall,
                    life.get('vacances_depuis'), vacances_cumul_s=holiday_delta) if saved_at else 0.0
                self.besoins.restore((needs_saved or {}).get('state', states), elapsed_seconds=elapsed)
                self.besoins.set_vacances(life_module.is_on_holidays(life.get('vacances_depuis')))
                self.mood_holiday_started = time.monotonic() if self.besoins.vacances else None
                self.mood_saved_at = time.monotonic()
            if snapshot_current:
                self._restore_hand_learning()
                self._restore_motor_learning()
                self._restore_companion_learning()
                self._restore_world(places)
                self.discovered_cubes.update(discoveries)
                self.cube_discoveries = deque((n for n in self.cube_discoveries
                                              if n[-5:].lower() not in discoveries), maxlen=3)
                from ..cube_lights import COLORS
                self.cube_colors.update({n: c for n, c in colors.items() if isinstance(c, str) and c in COLORS})
                for ident, cube in self.cube_connections.items():
                    name = self._cube_name(cube['type'])
                    if name in self.cube_colors and not self.game.active:
                        self._cube_light(ident, self.cube_colors[name])
            if snapshot_current and life is not None:
                self.birth_sequence_robot = serial
                self.birth_sequence = self.pending_birth_sequences.get(serial)
                self._restore_life(life, milestones, people)
            if snapshot_current:
                # Life restoration lifts the write pause left by disconnection.
                self._voice_erased = False
                self._restore_voice(serial)
            if current:
                # Restoration is committed before life_info becomes observable. A
                # slow journal/view refresh must not suppress a holiday or close save.
                self.memory_opening = False
        if current:
            self._life_tick(force=True)
        if not current:
            self.memoire.close(wait=False, token=token)

    # --- Its life: birth, reunions, name (docs/use-cases/a-birth-daily-life.md) ---

    # VIE-10: after more than two days without a connection, the wake is slower and the first face a reunion.
    REUNION_AFTER = 2 * 86400.0
    # The longest transition (the birth) and the cap on the others.
    LIFECYCLE_MAX = {'birth': 24.0}
    LIFECYCLE_DEFAULT_MAX = 10.0
    NAME_MAX = 24

    def _restore_life(self, life, milestones, people):
        born = bool(life.get('naissance_a'))
        self.life_generation += 1
        self.life_paused = False
        self.life = dict(life, naissance_a=life.get('naissance_a'), nom=life.get('nom'))
        self.newborn = not born
        self.first_face_pending = born and 'premier_visage' not in milestones
        last = self.memoire.last_activity
        holiday_delta = max(0.0, life.get('vacances_cumul_s', 0.0) - life.get('activite_vacances_cumul_s', 0.0))
        absence = life_module.handle_absence(last if born else None, self.memoire.clock(), life.get('vacances_depuis'),
                                     vacances_cumul_s=holiday_delta)
        away = absence.absence_days * life_module.DAY
        if away >= self.REUNION_AFTER and not self.first_face_pending:
            self.reunion = {'days': away / 86400, 'people': people, 'slow_wake': False,
                            'level': absence.level, 'joy_scale': absence.joy_scale, 'greeting': absence.greeting}
            self._event(_('Reunion: {days} days apart', days=int(away // 86400)))
        elif self.newborn:
            self._event(_("New memory: companion mode will start with Cozmo's birth"))

    def _wake_variant(self):
        """What a wake plays: the birth (once per robot, in companion mode), a slow wake after a long absence,
        or the ordinary wake."""
        if self.newborn and self.companion_wanted and self.memoire.is_open:
            if self.birth_sequence is None:
                from ..sequences import BIRTH_VARIANTS
                self.birth_sequence = secrets.choice(tuple(BIRTH_VARIANTS))
                self.pending_birth_sequences[self.birth_sequence_robot] = self.birth_sequence
            return 'birth'
        if self.reunion and not self.reunion['slow_wake']:
            self.reunion['slow_wake'] = True
            return 'reunion'
        return 'wake'

    def _record_birth(self):
        """The birth played to its end: remember it (an interrupted birth is played again)."""
        from ..memory import iso
        if self.life_paused or self.life is None:
            return
        self.newborn = False
        self.first_face_pending = True
        born = iso(self.memoire.clock())
        self.life_generation += 1
        self.life = dict(self.life or {'nom': None}, naissance_a=born)
        try:
            self.memoire.set_life(naissance_a=born)
            self.memoire.record('naissance', data={'sequence': self.birth_sequence})
            self.memoire.add_milestone('naissance', _('First awakening'))
        except MemoryClosed:
            pass
        self._event(_('Cozmo is born: give him a name and get acquainted'))
        self.pending_birth_sequences.pop(self.birth_sequence_robot, None)
        self._life_tick(force=True)

    LIFE_MILESTONE_GRACE = 120.0

    def _life_tick(self, now=None, force=False):
        """Schedule disk work outside the robot lock; only apply a current snapshot under it."""
        now = time.monotonic() if now is None else now
        held = self.lock._is_owned()
        with self.lock:
            if self.life is None or self.life_paused or not self.memoire.is_open:
                return
            if not force and self.life_updated_at is not None and now - self.life_updated_at < self.LIFE_UPDATE_PERIOD:
                return
            self.life_updated_at = now
            generation = self.life_generation
            if held:
                threading.Thread(target=self._life_refresh_worker, args=(generation,), daemon=True).start()
                return
        self._life_refresh_worker(generation)

    def _life_refresh_worker(self, generation):
        try:
            with self.life_refresh_lock:
                self._refresh_life(generation)
        except MemoryClosed:
            pass

    def _refresh_life(self, generation):
        """Read persisted evidence and compute without holding the robot lock."""
        wall = self.memoire.clock()
        if not self.memoire.flush():
            return
        life = self.memoire.life()
        if not life:
            return
        erased = self.memoire.state_details('jalons_effaces') or {}
        cutoff = life_module.parse_timestamp(life['oubli_avant']) if life.get('oubli_avant') else erased.get('before')
        milestones = self.memoire.milestones()
        milestones += [{'type': kind, 'sujet': subject} for kind, subject in erased.get('signatures', [])]
        skills = tuple(m['sujet'] for m in milestones if m['type'] == 'competence' and m['sujet'])
        experience = life_module.Experience(self.memoire.count('visage_vu'), self.memoire.count('jeu_fini'), len(skills))
        # Competency acquisition is not wired yet: live stages use age, visits and games.
        result = life_module.compute_stage(life, wall, experience, require_skills=False)
        fields = {}
        if life.get('naissance_a') and life.get('stade') != result.stage:
            fields = {'stade': result.stage, 'stade_depuis': life_module.format_iso(wall)}
            life.update(fields)
        # Skill producers are not wired yet: stage alone unlocks the complete catalogue.
        behavior = life_module.get_stage_behavior(result.stage, tuple(skill for requirement in life_module.GAME_REQUIREMENTS.values()
                                                              for skill in requirement['skills']))
        local = datetime.datetime.fromtimestamp(wall).astimezone()
        phase = life_module.compute_day_phase(local.time(), life.get('heure_coucher') or life_module.DEFAULT_BEDTIME)
        born = life.get('naissance_a')
        holidays = life.get('vacances_depuis')
        cumulative = life.get('vacances_cumul_s', 0.0)
        recent_cubes = self.memoire.events(kind='cube_retrouve', since=wall - self.LIFE_MILESTONE_GRACE)
        first_cube = bool(recent_cubes and (cutoff is None or life_module.parse_timestamp(recent_cubes[0]['a']) >= cutoff))
        due = []
        for milestone in life_module.due_milestones(born, wall, milestones, current_stage=result.stage,
                first_cube=first_cube, stade_depuis=life.get('stade_depuis'),
                vacances_depuis=holidays, vacances_cumul_s=cumulative, name=life.get('nom')):
            deadline = life_module.parse_timestamp(milestone.a)
            if milestone.type == 'stade' and not life.get('stade_depuis'):
                continue  # An undated legacy stage is not a transition happening now.
            # Calendar milestones catch up after disconnection; observations remain recent.
            calendar = milestone.type in ('naissance', 'anniversaire')
            baseline = max(life_module.parse_timestamp(born), cutoff) if cutoff is not None else life_module.parse_timestamp(born)
            if baseline <= deadline <= wall and (calendar or deadline >= wall - self.LIFE_MILESTONE_GRACE):
                due.append(milestone)
        age = life_module.compute_age(born, wall, holidays, vacances_cumul_s=cumulative)
        birthday = None
        if born:
            birth = life_module.to_datetime(born)
            effective = birth + datetime.timedelta(seconds=age)
            month = 1
            while life_module.add_months(birth, month) <= effective:
                month += 1
            deadline = min(life_module.add_months(birth, month), birth + datetime.timedelta(days=7)) if age < 7 * life_module.DAY else life_module.add_months(birth, month)
            birthday = {'a': None if holidays else life_module.format_iso(deadline.timestamp() + cumulative),
                        'dans_s': max(0.0, (deadline - effective).total_seconds()), 'en_pause': bool(holidays)}
        info = {'age': life_module.format_age(age), 'age_s': age, 'stade': result.stage,
                          'stade_label': life_module.STADE_LABELS[result.stage], 'prochain_stade': result.next_stage,
                          'besoins_prochain_stade': result.needs, 'explication': result.explanation,
                          'phase': phase.phase, 'phase_label': phase.label,
                          'vacances': bool(holidays), 'vacances_depuis': holidays,
                          'vacances_cumul_s': cumulative, 'prochain_anniversaire': birthday,
                          'jeux_debloques': list(behavior.unlocked_games + self.SOCIAL_GAMES_BY_STAGE[result.stage])}

        with self.lock:
            if generation != self.life_generation or self.life_paused or not self.memoire.is_open:
                return
            self.life = life
            self.stage_behavior, self.day_phase, self.life_info = behavior, phase, info
            self.speech_stage = speech_development.speech_stage(result.stage, result.age_days, experience)
            if fields:
                self.memoire.set_life(**fields)
            for milestone in due:
                self.memoire.add_milestone(milestone.type, milestone.texte, subject=milestone.sujet, at=milestone.a)

    def start_holidays(self):
        with self.lock:
            if self.life is None or not self.memoire.is_open:
                raise ValueError(_('Connect Cozmo to prepare his holidays.'))
            if not life_module.is_on_holidays(self.life.get('vacances_depuis')):
                self.life_generation += 1
                self.life['vacances_depuis'] = life_module.format_iso(self.memoire.clock())
                self.memoire.set_life(vacances_depuis=self.life['vacances_depuis'])
                self.besoins.partir_en_vacances()
                self.mood_holiday_started = time.monotonic()
                self._save_moods(force=True)
        self._life_tick(force=True)
        with self.lock:
            return dict(self.life_info or {}, vacances=True, vacances_depuis=self.life['vacances_depuis'])

    def stop_holidays(self):
        with self.lock:
            if self.life is None or not self.memoire.is_open:
                raise ValueError(_('Connect Cozmo to end his holidays.'))
            self.life_generation += 1
            fields = life_module.end_holidays(self.life, self.memoire.clock())
            self.life.update(fields)
            self.memoire.set_life(**fields)
            self.besoins.rentrer_de_vacances()
            if self.mood_holiday_started is not None:
                self.mood_holiday_offset += time.monotonic() - self.mood_holiday_started
                self.mood_holiday_started = None
            self._save_moods(force=True)
        self._life_tick(force=True)
        with self.lock:
            return dict(self.life_info or {}, vacances=False, **fields)

    def praise(self, activity=None):
        with self.lock:
            if not self.memoire.is_open or self.memory_opening:
                raise ValueError(_('Connect Cozmo to praise him.'))
            self.besoins.tick(time.monotonic())
            boost = self.besoins.praise(activity)
            if self.brain.alive:
                self.brain.freeplay.outcome(time.monotonic(), 'praise', True)
            self._mood_event('felicitation', apply_needs=False)
            self._positive_social(time.monotonic())
            self._save_moods(force=True)
            return boost

    def declare_maintenance(self, action='entretien'):
        if action not in ('entretien', 'nettoyage', 'etalonnage', 'reparation'):
            raise ValueError(_('Unknown maintenance.'))
        with self.lock:
            if not self.memoire.is_open or self.memory_opening:
                raise ValueError(_('Connect Cozmo to record maintenance.'))
            self._mood_event(action)
            self._save_moods(force=True)
            return self._needs_status()

    def _needs_tick(self, now):
        self.besoins.tick(now)
        c = self.client
        resting = bool(c and c.robot_status & (0x1000 | 0x2000) and self.lifecycle in ('asleep', 'sleeping', 'awake'))
        active = self.cube_play is not None or self.game.active or self.explore is not None or self.searching
        if not resting or self.besoins.vacances:
            self.needs_rest_since = None
        elif self.needs_rest_since is None:
            self.needs_rest_since = now
        elif now - self.needs_rest_since >= self.NEEDS_REST_PERIOD:
            self.besoins.apply('sommeil_chargeur')
            self.needs_rest_since = now
        intervals = self.needs_activity_intervals
        if self.besoins.vacances:
            intervals.clear()
        elif self.needs_was_active and self.needs_activity_at is not None and now > self.needs_activity_at:
            if intervals and intervals[-1][1] == self.needs_activity_at:
                intervals[-1] = (intervals[-1][0], now)
            else:
                intervals.append((self.needs_activity_at, now))
        self.needs_activity_at, self.needs_was_active = now, active and not self.besoins.vacances
        cutoff = now - self.NEEDS_ACTIVITY_WINDOW
        while intervals and intervals[0][1] <= cutoff:
            intervals.popleft()
        if intervals:
            intervals[0] = (max(intervals[0][0], cutoff), intervals[0][1])
        accumulated = sum(end - start for start, end in intervals)
        # Durations subtracted from monotonic floats can sum a few nanoseconds
        # below the boundary. Do not lose a complete activity budget to roundoff.
        while accumulated >= self.NEEDS_ACTIVITY_PERIOD or math.isclose(
                accumulated, self.NEEDS_ACTIVITY_PERIOD, rel_tol=0, abs_tol=1e-6):
            self.besoins.apply('activite_longue')
            remaining = self.NEEDS_ACTIVITY_PERIOD
            while remaining > 0 and intervals:
                start, end = intervals.popleft()
                used = min(remaining, end - start)
                remaining -= used
                if start + used < end:
                    intervals.appendleft((start + used, end))
            accumulated -= self.NEEDS_ACTIVITY_PERIOD

    def _needs_status(self):
        return {**{name: {'valeur': value, 'cause': self.besoins.cause(name)}
                   for name, value in self.besoins.values().items()},
                'disponibilite': self.besoins.availability(),
                'traits': {name: {'valeur': value, 'cause': self.besoins.trait_cause(name)}
                           for name, value in self.besoins.traits().items()}}

    def _life_met(self, situation):
        """A life reaction is played: the first face of its life, or a reunion."""
        if self.life_paused or self.life is None:
            return
        name = self.face_name if time.monotonic() - self.face_time < 2 else None
        subject = self._person(name)
        if situation == 'first_face':
            self.first_face_pending = False
            try:
                self.memoire.add_milestone('premier_visage', _('First face: {name}', name=name) if subject else _('First face'),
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
        from ..memory import from_iso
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
            raise ValueError(_('Invalid name.'))
        name = ' '.join(name.split()) if name else ''
        if len(name) > self.NAME_MAX or not all(ch.isprintable() for ch in name):
            raise ValueError(_('A name of 1 to {max} characters.', max=self.NAME_MAX))
        m = self.memoire
        if not m.is_open:
            raise ValueError(_('Connect Cozmo to give him a name: each robot has his own.'))
        try:
            m.set_life(nom=name or None)
            m.flush()
        except MemoryClosed as exc:
            raise ValueError(_('Memory closed: reconnect Cozmo.')) from exc
        with self.lock:
            self.life_generation += 1
            self.life = dict(self.life or {'naissance_a': None}, nom=name or None)
        self._event(_('Cozmo is now called {name}', name=name) if name else _('Cozmo no longer has a name'))
        return self.memory_view()
