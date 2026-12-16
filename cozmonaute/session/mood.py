"""Moods and presence: mood events, people seen and familiar, saved moods.

Part of RobotSession; conventions in cozmonaute/session/__init__.py.
"""

import time
from ..humeurs import LABELS as MOOD_LABELS
from ..memoire import MemoryClosed
from ..event_journal import Level
from .. import i18n
from ..i18n import _, N_


class MoodMixin:
    """Moods and presence: mood events, people seen and familiar, saved moods."""

    MOOD_SAVE_PERIOD = 60.0
    # Companion reactions that are also mood events (each played once per occurrence by brain.py).
    REACTION_MOODS = {'picked_up': 'souleve', 'falling': 'souleve', 'upside_down': 'retourne', 'on_back': 'retourne',
                      'on_face': 'retourne', 'on_left': 'retourne', 'on_right': 'retourne',
                      'cube': 'cube_manipule', 'cube_again': 'cube_manipule', 'cube_startle': 'cube_manipule',
                      'cube_win': 'jeu_gagne', 'cube_sad': 'jeu_perdu'}
    MOOD_FACE_AGAIN = 600.0             # a face after 10 min without any: sociability rises
    MOOD_FACE_GAP = 5.0                 # shorter absences do not end a presence
    MOOD_LONG_PRESENCE = 180.0          # a presence this long: sociability is satisfied

    def _init_mood_state(self):
        self.mood_saved_at = 0.0
        self.mood_face_last = None          # last time a face was in view (moods)
        self.presence = None                # {'since', 'last', 'names', 'familiar'}: people in view, for the memory
        self.mood_face_since = None         # start of the current continuous presence
        self.mood_long_done = False

    def _mood_event(self, event, data=None, apply_needs=True, outcome=True):
        """Apply a mood event (humeurs.EVENTS) and note its effect in the journal; `data` goes with its memory."""
        if self.moteur is not None:
            if outcome and event in ('jeu_gagne', 'jeu_perdu'):
                self.moteur.outcome(event == 'jeu_gagne')
            elif event in ('visage_vu', 'interaction_longue', 'felicitation'):
                self.moteur.needs.replenish('social')
            elif event in ('entretien', 'nettoyage', 'etalonnage', 'reparation'):
                self.moteur.needs.replenish('maintenance')
        if event in self.MOOD_MEMORIES:
            self._remember(self.MOOD_MEMORIES[event], data=data)
        self.besoins.tick(time.monotonic())
        if apply_needs:
            self.besoins.apply(event)
        activity = {'jeu_gagne': 'play_cube', 'jeu_perdu': 'play_cube', 'cube_manipule': 'play_cube',
                    'cube_retrouve': 'look_for_cube', 'retour_chargeur_reussi': 'recharge',
                    'visage_vu': 'search'}.get(event)
        if activity and apply_needs:
            self.besoins.record_activity(activity)
        changes = {} if self.besoins.vacances else self.humeurs.apply(event)
        if changes:
            self._event(_('Mood: {details}', details=', '.join(
                '{} {:+.2f}'.format(i18n._(MOOD_LABELS[name]), delta)
                for name, delta in changes.items())), level=Level.INFO)

    def _mood_presence(self, face, now):
        if not face:
            return
        if self.mood_face_last is None or now - self.mood_face_last >= self.MOOD_FACE_AGAIN:
            self._mood_event('visage_vu')
        if self.mood_face_last is None or now - self.mood_face_last > self.MOOD_FACE_GAP:
            self.mood_face_since, self.mood_long_done = now, False
        elif not self.mood_long_done and now - self.mood_face_since >= self.MOOD_LONG_PRESENCE:
            self.mood_long_done = True
            self._mood_event('interaction_longue')
        self.mood_face_last = now

    # --- What Cozmo remembers (memoire.py) -----------------------------------

    # Mood events that are also worth remembering (memoire.EVENT_TYPES).
    MOOD_MEMORIES = {'touche': 'touche', 'souleve': 'souleve', 'retourne': 'retourne',
                     'retour_chargeur_reussi': 'retour_chargeur'}
    PRESENCE_GAP = 60.0                 # no face this long: the people have left

    def _remember(self, kind, subject=None, data=None):
        if kind == 'visage_vu':
            self._observe_speech({'type': 'greeting'})
            if subject:
                from ..memoire import PERSON_PREFIX
                self._observe_speech({'type': 'person_met', 'person_id': subject,
                                      'name': subject.removeprefix(PERSON_PREFIX)})
        elif kind in ('jeu_fini', 'jeu_solo'):
            if self.moteur is not None:
                self.moteur.needs.feed()
            self._observe_speech({'type': 'game_played', 'game': (data or {}).get('jeu', '')})
            if 'gagne' in (data or {}):
                self._observe_speech({'type': 'game_won' if data['gagne'] else 'game_lost'})
        if self.memoire.is_open and not self.life_paused:
            try:
                self.memoire.record(kind, subject=subject, data=data)
                if kind in ('visage_vu', 'jeu_fini'):
                    self._life_tick(force=True)
            except MemoryClosed:
                pass

    @staticmethod
    def _person(name):
        """The memory subject of a face label (memoire.person_subject), None when unknown or not storable."""
        from ..memoire import person_subject
        try:
            return person_subject(name) if name else None
        except ValueError:
            return None

    def _memory_presence(self, face, now):
        """A face after a while without any is a visit (visage_vu, once per person recognized during it); the visit
        ends after PRESENCE_GAP without a face (personne_partie). What the memory knows of each person recognized
        (past visits, last game together) is read once per visit, before this visit is written."""
        p = self.presence
        if p is not None and now - p['last'] > self.PRESENCE_GAP:
            self._remember('personne_partie', subject=next(iter(p['names'])) if len(p['names']) == 1 else None,
                           data={'duree_s': round(p['last'] - p['since']), 'personnes_reconnues': len(p['names'])})
            p = self.presence = None
        if not face:
            return
        labels = self._labels_in_view(now)
        if p is None:
            p = self.presence = {'since': now, 'last': now, 'names': set(), 'familiar': {}}
            first = labels[0] if labels else None
            if first is not None:
                self._read_familiarity(first)
                p['names'].add(self._person(first))
            self._remember('visage_vu', subject=self._person(first))
        p['last'] = now
        for label in labels:
            subject = self._person(label)
            if subject not in p['names']:
                self._read_familiarity(label)
                p['names'].add(subject)
                self._remember('visage_vu', subject=subject)

    # People recognized this recently are still in view (recognition flickers from one frame to the next).
    PERSON_HOLD = 3.0
    # spoken (French voice): the game names Cozmo says in the game invitation (reactions.py).
    GAME_LABELS = {'feu_vert': 'Feu vert', 'cache_cache': 'Cache-cache',
                   'reveille_moi': 'Réveille-moi', 'suite_couleurs': 'Suite de couleurs',
                   'memoire_cubes': 'Mémoire'}
    # The same games in the journal and the interface messages.
    GAME_NAMES = {'feu_vert': N_('Green Light'), 'cache_cache': N_('Hide and Seek'),
                  'reveille_moi': N_('Wake Me Up'), 'suite_couleurs': N_('Color Sequence'),
                  'memoire_cubes': N_('Memory')}

    def _labels_in_view(self, now):
        """The storable labels of the people in view: the largest face first, then the others recognized lately."""
        labels = [self.face_name] if self._person(self.face_name) else []
        labels += sorted(label for label, at in self.people_seen.items()
                         if now - at <= self.PERSON_HOLD and label not in labels and self._person(label))
        return labels

    def _read_familiarity(self, label):
        """Short reads (B1): past visits of this person and the last game played with them."""
        info = {'visits': 0, 'last_game': None}
        subject = self._person(label)
        if self.memoire.is_open and subject:
            try:
                info['visits'] = self.memoire.count('visage_vu', subject=subject)
                games = self.memoire.events(limit=1, kind='jeu_fini', subject=subject)
                if games:
                    info['last_game'] = self.GAME_LABELS.get(games[0]['donnees'].get('jeu'))
                from ..episodes import recall_person
                # Erasure/retention must not split the evidence slice and its count.
                with self.memoire.lock:
                    info['recall'] = recall_person(self.memoire.events(limit=100, subject=subject), subject,
                                                   now=self.memoire.clock(), total_count=self.memoire.count(subject=subject))
            except MemoryClosed:
                pass
        if self.presence is not None:
            self.presence['familiar'][label] = info
        return info

    def _familiar(self, label):
        known = self.presence['familiar'].get(label) if self.presence is not None else None
        return known or {'visits': 0, 'last_game': None}

    def _people_in_view(self, now, face):
        """For the brain: (name, past visits, last game) of the people in view, best known first (B6)."""
        if not face:
            return ()
        people = [(label, self._familiar(label)['visits'], self._familiar(label)['last_game'])
                  for label in self._labels_in_view(now)]
        return tuple(sorted(people, key=lambda person: (-person[1], person[0])))

    def _people_present(self, now):
        """The person subjects of the current visit, if it is still going on."""
        p = self.presence
        people = set(p['names']) if p is not None and now - p['last'] <= self.PRESENCE_GAP else set()
        if self.face_name and now - self.face_time < 2 and self._person(self.face_name):
            people.add(self._person(self.face_name))
        return people

    def _known_people(self):
        labels = getattr(getattr(self.vision, 'registry', None), 'labels', None)
        return len(labels) if isinstance(labels, dict) else 0

    def _save_moods(self, now=None, force=False):
        if self.memory_opening or self.life_paused:
            return  # Never overwrite persisted character state before this connection has restored it.
        now = time.monotonic() if now is None else now
        if not force and now - self.mood_saved_at < self.MOOD_SAVE_PERIOD:
            return
        self.mood_saved_at = now
        if self.memoire.is_open:
            try:
                states = {**self.humeurs.saved(), **self.besoins.to_states(), 'besoins': (0.0, 0.0)}
                self.memoire.save_states(states, details={'besoins': {
                    'state': self.besoins.saved(),
                    'vacances_cumul_s': (self.life or {}).get('vacances_cumul_s', 0.0)}})
            except MemoryClosed:
                pass
