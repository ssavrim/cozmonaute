"""Memory views for the interface: cached snapshots, erase and share.

Part of RobotSession; conventions in cozmonaute/session/__init__.py.
"""

import datetime
import copy
import logging
from ..memoire import MemoryClosed
from ..i18n import _


class MemoryViewsMixin:
    """Memory views for the interface: cached snapshots, erase and share."""

    MEMORY_VIEW_LIMIT = 30

    MEMORY_REFRESH_PERIOD_S = 60.0

    def _init_memory_views_state(self):
        self._memory_aliases = {}
        self._rich_memory_generation = 0

    def _memory_view_token(self):
        return (self._rich_memory_generation, self.memoire._opening,
                self.memoire._view_generation, self.memoire.is_open)

    def _refresh_memory_snapshot(self):
        """Compute off the robot lock; publish a disposable, already masked view."""
        token = self._memory_view_token()
        snapshot = {**self.memoire.snapshot(), **self._rich_memory_view()}
        with self.lock:
            if not self.life_paused and token == self._memory_view_token():
                self._rich_memory_snapshot = snapshot
                self._rich_memory_token = token

    def _refresh_memory_safely(self):
        try:
            self._refresh_memory_snapshot()
        except Exception:
            logging.getLogger('cozmonaute.robot').exception('Memory views refresh failed')

    def _memory_refresh_loop(self):
        while not self.closed.wait(self.MEMORY_REFRESH_PERIOD_S):
            self._refresh_memory_safely()

    def _clear_memory_snapshot(self):
        # Called under the robot lock. Never read SQLite or take its lock here.
        self._rich_memory_generation += 1
        self._rich_memory_snapshot = {'state': self.memoire.state, 'robot': self.memoire.robot,
                                      'message': self.memoire.message, 'episodes': [], 'reflections': []}
        self._rich_memory_token = self._memory_view_token()

    def _cached_memory_snapshot(self):
        # Erasure/robot changes invalidate even a refresh that has not finished.
        if self._rich_memory_token != self._memory_view_token():
            self._clear_memory_snapshot()
        return {**copy.deepcopy(self._rich_memory_snapshot), 'state': self.memoire.state,
                'robot': self.memoire.robot, 'message': self.memoire.message}

    def _rich_memory_view(self, *, wait=True):
        from ..episodes import public_view
        from ..memoire import names_shared
        if not self.memoire.is_open or self.life_paused:
            return {'episodes': [], 'reflections': []}
        try:
            return public_view(self.memoire.episodic(wait=wait), people=self.memoire.people(),
                               share_names=self.memoire.root is not None and names_shared(self.memoire.root),
                               aliases=self._memory_aliases)
        except MemoryClosed:
            return {'episodes': [], 'reflections': []}

    def memory_view(self):
        """For the settings: the latest memories, the people remembered and whether their names are shared."""
        from ..memoire import EVENT_LABELS, PERSON_PREFIX, is_person, names_shared
        m = self.memoire
        view = {**m.snapshot(), 'souvenirs': [], 'personnes': [], 'partage_noms': False,
                'partage_possible': m.root is not None, 'vie': None, 'jalons': []}
        if m.root is not None:
            view['partage_noms'] = names_shared(m.root)
        if not m.is_open:
            return view
        try:
            events, people = m.events(limit=self.MEMORY_VIEW_LIMIT), m.people()
            life, milestones = m.life(), m.milestones()
        except MemoryClosed:
            return view
        view['vie'] = {'naissance_a': life['naissance_a'], 'nom': life['nom']} if life else \
            {'naissance_a': None, 'nom': None}
        view['jalons'] = [{'date': j['a'], 'type': j['type'], 'texte': j['texte']}
                          for j in milestones[-self.MEMORY_VIEW_LIMIT:]][::-1]
        name = lambda subject: subject[len(PERSON_PREFIX):] if is_person(subject) else None
        view['souvenirs'] = [{'date': e['a'], 'type': e['type'], 'libelle': EVENT_LABELS.get(e['type'], e['type']),
                              'sujet': e['sujet'], 'personne': name(e['sujet']), 'donnees': e['donnees']}
                             for e in events]
        view['personnes'] = [{'sujet': subject, 'nom': name(subject)} for subject in people]
        view.update(self._rich_memory_view())
        return view

    def memory_erase(self, data):
        """Erase everything, one person or what is older than a date (settings, with confirmation)."""
        scope = data.get('portee')
        m = self.memoire
        if not m.is_open:
            raise ValueError(_('Connect Cozmo to erase his memory.'))
        subject = before = None
        if scope == 'personne':
            subject = data.get('sujet')
            if subject not in m.people():
                raise ValueError(_('Person unknown to the memory.'))
        elif scope == 'avant':
            try:
                day = datetime.date.fromisoformat(str(data.get('avant')))
            except ValueError as exc:
                raise ValueError(_('Invalid date.')) from exc
            before = datetime.datetime.combine(day, datetime.time()).timestamp()
        elif scope != 'tout':
            raise ValueError(_('Unknown scope.'))
        with self.lock:
            self.life_paused = True
            self.life_generation += 1
            self.learning_generation += 1
            self._clear_memory_snapshot()
            self._memory_aliases.clear()
            if scope in ('tout', 'avant'):
                self._disable_meeting()
                from ..rencontre import Meeting
                self.meeting = Meeting()
            if scope == 'tout':
                self._interrupt_goals('erased')
                if self.brain.bandit is not None:
                    self.brain.bandit.reset(erased=True)
                    self.brain.goal_choice = None
                self._voice_erased = True
                self.life = None
                self.life_info = self.stage_behavior = self.day_phase = None
                self.humeurs.reset()
                self.besoins.reset()
                self.mood_holiday_started = None
                self.mood_holiday_offset = 0.0
                self._reset_world()
                self.presence = None
                # Cancel the old birth before queuing the erase. Its worker must not write a new birth afterwards,
                # and another wake during the erase must remain ordinary until the next connection.
                self.newborn = self.first_face_pending = False
                self.birth_sequence = None
                self.pending_birth_sequences.pop(self.birth_sequence_robot, None)
                self.reunion = None
                if self.lifecycle == 'waking':
                    self._cancel_lifecycle()
        try:
            m.erase(scope, subject=subject, before=before)
        except MemoryClosed as exc:
            raise ValueError(_('Memory closed: reconnect Cozmo.')) from exc
        with self.lock:
            self.life_paused = False
            self._restore_voice(persist=scope != 'tout')
            self._restore_hand_learning()
            self._restore_motor_learning()
            if scope == 'avant':
                # The date cut may have forgotten only part of it: keep exactly what the memory still holds.
                self._restore_companion_learning()
            if self.presence is not None:
                self.presence['familiar'] = {}        # what is left is read again at the next visit
        if scope == 'tout':
            # Nothing of the erased life may be written back from RAM.
            with self.lock:
                self.humeurs.reset()
                self.besoins.reset()
                self.mood_holiday_started = None
                self.mood_holiday_offset = 0.0
                self.life_info = self.stage_behavior = self.day_phase = None
                self._reset_world()
                self.presence = None
                # Born again at the next connection (I3), not in the middle of this one.
                self.discovered_cubes.clear()
                self.cube_discoveries.clear()
                self.cube_colors.clear()
                self.life = None
                self.newborn = self.first_face_pending = False
                self.reunion = None
            self._event(_('Memory erased: Cozmo will start again from his birth'))
        else:
            self._event(_("Memory: one person's memories erased") if scope == 'personne'
                        else _('Memory: memories from before {date} erased', date=day.strftime('%d/%m/%Y')))
        return self.memory_view()

    def memory_share(self, data):
        from ..memoire import set_names_shared
        shared = data.get('noms')
        if type(shared) is not bool:
            raise ValueError(_('Invalid setting.'))
        if self.memoire.root is None:
            raise ValueError(_('This memory keeps nothing on disk.'))
        set_names_shared(shared, self.memoire.root)
        with self.lock:
            self._clear_memory_snapshot()
        self._refresh_memory_safely()
        return self.memory_view()
