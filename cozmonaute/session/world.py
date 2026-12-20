"""The world model: cubes discovered, world changes, saving and restoring it.

Part of RobotSession; conventions in cozmonaute/session/__init__.py.
"""

import math
import time
from collections import deque
from ..memory import MemoryClosed
from ..i18n import _
from ..world_model import CUBES, CubeWorld


class WorldMixin:
    """The world model: cubes discovered, world changes, saving and restoring it."""

    # --- What Cozmo knows about its cubes (world_model.py) ------------------------

    WORLD_SAVE_PERIOD = 5.0
    WORLD_NOTICE_MAX_AGE = 60.0  # PROVISIONAL: only describe recent changes as present events.
    CUBE_TAKEN_FOR = 8.0                # how long a cube taken out of view counts for the companion
    CUBE_TAKEN_WINDOW = 7 * 86400
    CUBE_TIGHT_FOR = 600.0              # cube taken again: watch it more closely for this long
    CUBE_TIGHT_PERIOD = 6.0

    def _init_world_state(self):
        self.discovered_cubes = set()
        self.cube_discoveries = deque(maxlen=3)

    def _reset_world(self):
        self.world = CubeWorld()
        self.world_taken = None             # {'at', 'name', 'count'}: the latest cube taken out of view
        self.world_saved = {}               # facts already in the memory, per cube
        self.world_saved_at = 0.0
        self.cube_tight_until = 0.0
        self.world_changes_seen = deque(maxlen=32)
        self.world_changes = deque(maxlen=32)
        self.world_change_meta = {}
        self.world_inactive_at = float('-inf')
        self.world_last_pose = None
        self.world_driven = 0.0

    def _discover_cube(self, name):
        subject = name[-5:].lower()
        if subject in self.discovered_cubes:
            return
        # Defer until the per-robot memory has finished opening.
        if self.memory_opening or not self.memoire.is_open:
            return
        if self.memoire.is_open:
            try:
                if (any(f['predicat'] == 'decouvert' for f in self.memoire.facts(subject))
                        or any(m['type'] == 'premier_cube' and m['sujet'] == subject for m in self.memoire.milestones())):
                    self.discovered_cubes.add(subject)
                    return
                # The previous cube's milestone can still be queued in the memory writer.
                if not self.discovered_cubes and not any(m['type'] == 'premier_cube' for m in self.memoire.milestones()):
                    self.memoire.add_milestone('premier_cube', _('Discovered cube {number}', number=subject[-1]))
                self.memoire.set_fact(subject, 'decouvert', True, 'observation', 'robot', 1)
            except MemoryClosed:
                return
        self.discovered_cubes.add(subject)
        self.cube_discoveries.append(name)

    def _queue_world_change(self, cube, phrase, at):
        # One current sentence per cube; a superseded observation is never spoken.
        for old in list(self.world_changes):
            previous_cube, previous_at = self.world_change_meta.get(old, (None, None))
            if previous_cube == cube:
                if previous_at > at:
                    return
                self.world_changes.remove(old)
        self.world_change_meta[phrase] = (cube, at)
        self.world_changes.append(phrase)

    def _world_changes_tick(self):
        now = time.monotonic()
        awake = self.brain.enabled and self.lifecycle == 'awake'
        if not awake:
            self.world_inactive_at = now
        self.world_changes = deque((phrase for phrase in self.world_changes
                                    if awake and now - self.world_change_meta.get(phrase, (None, 0))[1]
                                    <= self.WORLD_NOTICE_MAX_AGE), maxlen=32)
        self.world_change_meta = {phrase: self.world_change_meta[phrase] for phrase in self.world_changes}
        for event in self.world.snapshot(now)['changements']:
            key = event['cube'], event['type'], event['a']
            if key in self.world_changes_seen:
                continue
            self.world_changes_seen.append(key)
            if (not awake or event['a'] <= self.world_inactive_at
                    or now - event['a'] > self.WORLD_NOTICE_MAX_AGE):
                continue
            # E4 owns the radio movement reaction and its search.
            if event['type'] == 'mouvement':
                continue
            if event['type'] == 'retournement' and 'retourne' not in self.cube_gestures.enabled:
                continue
            discovery = event['type'] == 'apparition' and event['cube'] in self.cube_discoveries
            if not discovery and not self.game.active and self.cube_play is None:
                self._queue_world_change(event['cube'], event['phrase'], event['a'])

    @staticmethod
    def _cube_name(kind):
        """The cube of the world model for a radio object type, or None."""
        return next((name for name in CUBES if str(kind).endswith(name)), None)

    def _marker_cube(self, marker):
        prefix = 'MARKER_LIGHTCUBE'
        family = marker[len(prefix):len(prefix) + 1] if marker.startswith(prefix) else None
        return self.CUBE_FAMILY_TYPES.get(family)

    def _world_cube_moved(self, object_id, now):
        name = self._cube_name(self.cube_connections.get(object_id, {}).get('type'))
        if name is None:
            return
        own = ((self.cube_play is not None or self.fw_dock is not None or self.put_down_run is not None)
               and object_id == self._target_cube_id())
        if not self.world.moved(name, now, own=own):
            return
        count = 1
        if self.memoire.is_open:
            try:
                # Counted before the write, which the memory does later.
                count += self.memoire.count('objet_deplace_hors_vue',
                                            since=self.memoire.clock() - self.CUBE_TAKEN_WINDOW)
                self.memoire.record('objet_deplace_hors_vue', subject=name[-5:].lower())
            except MemoryClosed:
                pass
        self.world_taken = {'at': now, 'name': name, 'count': count}
        if count >= 2:
            self.cube_tight_until = now + self.CUBE_TIGHT_FOR
        self._event(_('Cube moved out of my sight: {where}', where=self.world.where(name, now)['phrase']))

    def _world_record(self, kind):
        taken = self.world_taken
        self._remember(kind, subject=taken['name'][-5:].lower() if taken else None)

    def _save_world(self, now=None, force=False):
        now = time.monotonic() if now is None else now
        if not self.memoire.is_open or not force and now - self.world_saved_at < self.WORLD_SAVE_PERIOD:
            return
        self.world_saved_at = now
        wall = self.memoire.clock()
        for name in CUBES:
            fact = self.world.remembered(name, now, wall)
            last = self.world_saved.get(name)
            if fact is None or (last and fact['deplace'] == last['deplace'] and fact['vu_a'] - last['vu_a'] < 60
                                and math.hypot(fact['x'] - last['x'], fact['y'] - last['y']) < 20):
                continue
            try:
                self.memoire.set_fact(name[-5:].lower(), 'dernier_endroit', fact, 'observation', 'robot', .8)
            except MemoryClosed:
                return
            self.world_saved[name] = fact

    def _restore_world(self, facts):
        now, wall = time.monotonic(), self.memoire.clock()
        for name, fact in facts.items():
            if self.world.restore(name, fact, now, wall):
                self.world_saved[name] = fact
