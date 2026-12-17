"""Cube games: preparation, start, actions, records and the game tick.

Part of RobotSession; conventions in cozmonaute/session/__init__.py.
"""

import math
from ..games import CacheCacheGame, SuiteCouleursGame, MemoireCubesGame
from .. import gaze_decisions
from .. import i18n
from ..i18n import _
from .common import RobotError


class GamesMixin:
    """Cube games: preparation, start, actions, records and the game tick."""

    def _init_games_state(self):
        self.game_cubes = {}             # reserved object_id -> physical factory_id
        self.game_saved_lights = []
        self.game_preparation = None
        self.game_invitation = None         # (game, deadline): a spoken invitation a tap on a cube accepts
        self.game_name = 'feu_vert'
        self.game_recorded = False
        self.game_generation = 0
        self.game_had_input = False
        self.game_shared = False
        self.game_saved_light = None
        self.game_people = set()            # people present when a Feu vert game started
        self.game_light_error = None
        self.game_falling_since = None

    def _stop_game(self, reason):
        self._cancel_game_preparation(reason)
        if not self.game.active:
            return
        self.game.cancel(reason)
        self.game_generation += 1
        self.brain_generation += 1
        if self.game_name != 'feu_vert':
            self._stop_cube_search()
            if self.client:
                try:
                    self.client.cancel_anim()
                    self.motion.halt(self.client)
                except Exception:
                    pass
            self.drive_deadline = 0
            # Cancel cues are cleanup only: never launch a reaction worker.
            actions = self.game.drain_actions()
            if any(a['type'] in ('open_eyes', 'reset_expression') for a in actions):
                self._reset_game_eyes()
        self._event(_('{game}: {reason}', game=i18n._(self.GAME_NAMES[self.game_name]), reason=reason))
        if (self.client and self.client.conn.state == self.client.conn.CONNECTED
                and (self.game_saved_lights or self.game.object_id in self.cube_connections)):
            try:
                self._restore_game_light()
            except Exception:
                self.game_light_error = _('Cube switch-off not sent.')
                if self.game_name == 'feu_vert':
                    self.game.reason += ' ' + self.game_light_error

    GAME_TYPES = {'cache_cache': CacheCacheGame,
                  'suite_couleurs': SuiteCouleursGame, 'memoire_cubes': MemoireCubesGame}
    # The simplified UI uses game_play; historical game_start stays compatible.
    PLAYABLE_GAMES = ('feu_vert', 'memoire_cubes')
    # Invitations only; explicit commands remain available at every stage.
    SOCIAL_GAMES_BY_STAGE = {'bebe': (), 'enfant': (), 'adulte': ('memoire_cubes',)}

    def _save_game_light(self, ident):
        self.game_saved_light = (ident, self.cube_connections[ident].get(
            'color', self.cube_slot_colors.get(ident, 'off')))

    def _restore_game_light(self):
        saved_multi, self.game_saved_lights = self.game_saved_lights, []
        for ident, factory, color in saved_multi:
            if self.client and self.cube_connections.get(ident, {}).get('factory_id') == factory:
                name = self._cube_name(self.cube_connections[ident]['type'])
                try:
                    self._cube_light(ident, self.cube_colors.get(name, color), temporary=True)
                except Exception:
                    self.game_light_error = _('A cube colour was not restored.')
        saved, self.game_saved_light = self.game_saved_light, None
        if saved and self.client and saved[0] in self.cube_connections:
            ident, color = saved
            name = self._cube_name(self.cube_connections[ident]['type'])
            self._cube_light(ident, self.cube_colors.get(name, color), temporary=True)

    def _reset_game_eyes(self):
        """One silent frame, no animation worker, before a lifecycle transition."""
        if not self.client or self.phase != 'connected' or self.lifecycle != 'awake':
            return
        try:
            from pycozmo.protocol_encoder import DisplayImage
            from pycozmo.image_encoder import ImageEncoder
            from ..sequences import procedural_image
            self.client.conn.send(DisplayImage(image=bytes(ImageEncoder(procedural_image()).encode())))
        except Exception:
            pass

    GAME_PREPARATION_S = 20.0

    def _preparing_game(self):
        return self.game_preparation is not None and self.game_preparation['state'] in (
            'searching', 'connecting', 'blinking')

    def _restore_preparation_lights(self):
        preparation = self.game_preparation
        saved, preparation['lights'] = preparation.get('lights', []), []
        restored = True
        for ident, factory, color in saved:
            self.cube_blinks.pop(ident, None)
            if self.cube_connections.get(ident, {}).get('factory_id') == factory and self.client:
                try:
                    self._cube_light(ident, color, temporary=True)
                except Exception:
                    restored = False
        return restored

    def _cancel_game_preparation(self, message, *, failed=False):
        if not self._preparing_game():
            return
        self.game_preparation.update(state='failed' if failed else 'cancelled', message=message)
        self._restore_preparation_lights()
        self.cube_connect_pending = None
        self._release_cube_reservations()
        if not failed:
            self.game_preparation = None

    def _prepare_game(self, name, now, level='auto'):
        if not isinstance(name, str) or name not in self.PLAYABLE_GAMES:
            raise ValueError(_('Unknown game.'))
        if name == 'feu_vert' and level != 'auto' and (type(level) is not int or not 0 <= level <= 3):
            raise ValueError(_('Choose a difficulty from 0 to 3, or automatic.'))
        if self.game.active or self._preparing_game() or self.cube_play is not None or self.cube_search is not None:
            raise RobotError(_('A game is already running: stop it before playing again.'))
        self._stop_search(_('Preparing the game'))
        self._stop_companion(_('Preparing the game'))
        self.autonomy, self.drive_deadline = False, 0
        self.client.cancel_anim()
        self.motion.halt(self.client)
        self._restore_gift_lights()
        self.cube_connect_pending = None
        self._release_cube_reservations()
        self.game_light_error = None
        self.game_preparation = {'name': name, 'state': 'searching',
                                 'message': _('Looking for the cubes…'), 'deadline': now + self.GAME_PREPARATION_S,
                                 'lights': [], 'cubes': {}, 'level': level}
        self._game_preparation_tick(now)

    def _game_preparation_tick(self, now):
        if not self._preparing_game():
            return
        preparation = self.game_preparation
        c = self.client
        if (self.motion.stop_latched or not c or self.phase != 'connected'
                or c.conn.state != c.conn.CONNECTED or self.state_at is None
                or now - self.state_at >= self.TELEMETRY_TIMEOUT):
            self._cancel_game_preparation(_("Preparation stopped: check Cozmo's connection."))
            return
        if self.lifecycle != 'awake' or c.robot_status & (0x8 | 0x20 | 0x4000):
            self._cancel_game_preparation(_('Put Cozmo down flat, awake and away from edges.'))
            return
        if preparation['state'] == 'blinking':
            if any(self.cube_connections.get(radio_slot, {}).get('factory_id') != factory
                   for radio_slot, factory in preparation['cubes'].items()):
                self._restore_preparation_lights()
                preparation.update(state='searching', cubes={})
            elif now >= preparation['blink_until']:
                if not self._restore_preparation_lights():
                    self._cancel_game_preparation(_('Lights unavailable. Try playing again.'), failed=True)
                    return
                preparation.update(state='ready', message=_('Your turn!'))
                try:
                    # Internal dispatch keeps Stop latched and preserves legacy starts.
                    if self.motion.stop_latched:
                        self.game_preparation = None
                        return
                    self._command('game_start', {'game': preparation['name'],
                                  'object_id': next(iter(preparation['cubes'])),
                                  'level': preparation['level']}, _user=False)
                except Exception as exc:
                    message = str(exc) if isinstance(exc, (RobotError, ValueError)) else (
                        _('Cannot start. Check the cubes, then try again.'))
                    self._stop_game(message)
                    preparation.update(state='failed', message=message)
                return
            else:
                return
        memory = preparation['name'] == 'memoire_cubes'
        multi = self._cubes_multi_snapshot(now)
        if now >= preparation['deadline']:
            missing = next((cube['number'] for cube in multi['cubes'] if not cube['connected']), 1)
            self._cancel_game_preparation(_('Cube {number} is asleep. Shake it, then touch Try again.', number=missing), failed=True)
            return
        enough = self._three_distinct_cubes() if memory else bool(self.cube_connections)
        if enough:
            self._release_cube_reservations()
            if memory:
                self.cubes_multi_confirmed = True
            chosen = sorted(self.cube_connections) if memory else [min(self.cube_connections)]
            preparation['cubes'] = {radio_slot: self.cube_connections[radio_slot].get('factory_id') for radio_slot in chosen}
            preparation['lights'] = [(radio_slot, self.cube_connections[radio_slot].get('factory_id'),
                                      self.cube_connections[radio_slot].get('color', 'off')) for radio_slot in chosen]
            preparation.update(state='blinking', message=_('Use the blinking cubes.') if memory
                               else _('Use the blinking cube.'), blink_until=now + self.CUBE_BLINK_S)
            try:
                for radio_slot in chosen:
                    self._cube_blink(radio_slot, now)
            except Exception:
                self._cancel_game_preparation(_('Cannot blink. Try playing again.'), failed=True)
            return
        missing = [cube['number'] for cube in multi['cubes'] if not cube['connected']]
        # Prefer a detected identity; absent cubes can advertise after being shaken.
        candidates = [(factory, obj) for factory, obj in self.objects.items()
                      if obj.get('type_value') in missing and now - obj['seen_at'] < 30]
        candidates.sort(key=lambda item: (self.cube_attempts.get(item[0], -1e9),
                                          item[0] not in self.saved_cubes, item[1]['type_value'], item[0]))
        number = missing[0] if memory or not candidates else candidates[0][1]['type_value']
        message = _('Shake cube {number} to wake it up.', number=number)
        preparation.update(state='searching', message=message)
        if any(radio_slot not in self.cube_slots.connected for radio_slot in self.cube_slots.reserved):
            preparation['state'] = 'connecting'
            return
        # Retry after the normal connection timeout; one request at a time avoids replacement.
        for factory, obj in candidates:
            if now - self.cube_attempts.get(factory, -1e9) < self.CUBE_CONNECT_TIMEOUT_S:
                continue
            try:
                self._request_cube_connection(c, factory, obj['type_value'], now=now)
                preparation.update(state='connecting', message=_('Connecting cube {number}… {hint}',
                                                                  number=obj['type_value'], hint=message))
            except Exception:
                self._cancel_game_preparation(_('Cannot connect the cube. Try playing again.'), failed=True)
            break

    def _start_game(self, name, ident, now):
        if self.game.active:
            raise RobotError(_('A game is already running: stop it before starting another.'))
        if not isinstance(name, str) or name not in self.GAME_TYPES:
            raise ValueError(_('Unknown game.'))
        if name == 'memoire_cubes':
            multi = self._cubes_multi_snapshot(now)
            missing = [str(cube['number']) for cube in multi['cubes'] if not cube['connected']]
            if missing:
                raise RobotError(_('Memory needs three connected cubes. Missing cubes: {cubes}.', cubes=', '.join(missing)))
            if not multi['confirmed']:
                raise RobotError(_('The three cubes must be confirmed: run the three-cube check.'))
            ident = multi['cubes'][0]['object_id']
        if type(ident) is not int:
            raise ValueError(_('Choose a connected cube.'))
        if problem := self._game_problem(now, object_id=ident):
            raise RobotError(problem)
        if name == 'cache_cache' and self._marker_catalog_loaded() is None:
            raise RobotError(_('Marker catalog unavailable to look for the cube.'))
        self.game_people = self._people_present(now)
        self.game_shared = bool(self.game_people or self._face_in_view(now))
        self.game_had_input = False
        self._restore_gift_lights()
        self.game_cubes = {}
        self.game_saved_lights = []
        if name == 'memoire_cubes':
            self.game_saved_light = None
            self.game_cubes = {cube['object_id']: cube['factory_id'] for cube in multi['cubes']}
            self.game_saved_lights = [(radio_id, factory, self.cube_connections[radio_id].get('color', 'off'))
                                      for radio_id, factory in self.game_cubes.items()]
        else:
            self._save_game_light(ident)
        self._stop_search(_('{game} game', game=i18n._(self.GAME_NAMES[name])))
        self._stop_companion(_('{game} game', game=i18n._(self.GAME_NAMES[name])))
        self.autonomy, self.drive_deadline = False, 0
        self.client.cancel_anim()
        self.motion.halt(self.client)
        self.game_name, self.game = name, self.GAME_TYPES[name]()
        self.game_recorded, self.game_light_error = False, None
        self.game_generation += 1
        stage = self.stage_behavior.stage if self.stage_behavior else 'bebe'
        if name == 'memoire_cubes':
            self.game.start(list(self.game_cubes.values()), now, stage=stage,
                            colors={factory: color for _, factory, color in self.game_saved_lights})
        else:
            self.game.start(ident, now, stage=stage)
        self.cube_signal_at = 0.0
        self.cube_shaken_at = None
        self.cube_pending_moves.clear()
        if name == 'cache_cache':
            self._set_camera(self.client, True)
        self._dispatch_game_actions(now)
        self._event(_('{game}: game started', game=i18n._(self.GAME_NAMES[name])))

    def _dispatch_game_actions(self, now, *, body_shake=False):
        if self.game_name == 'feu_vert':
            return
        reactions = {'close_eyes': 'game_sleep', 'open_eyes': 'game_reset', 'sleep': 'game_sleep',
                     'wake': 'game_wake', 'reset_expression': 'game_reset', 'celebrate': 'game_win',
                     'encourage': 'game_encourage', 'give_up_kindly': 'game_encourage',
                     'playful_grumble': 'game_grumble', 'hint_request': 'game_look'}
        for action in self.game.drain_actions():
            kind = action['type']
            if kind == 'light':
                try:
                    ident = self.game.object_id
                    if isinstance(self.game, MemoireCubesGame):
                        ident = next((radio_id for radio_id, factory in self.game_cubes.items()
                                      if factory == action['cube_id']
                                      and self.cube_connections.get(radio_id, {}).get('factory_id') == factory), None)
                        if ident is None:
                            self._stop_game(_('Memory cube disconnected: game interrupted.'))
                            return
                    self._cube_light(ident, action['color'], temporary=True)
                except Exception:
                    self._stop_game(_('Cannot send the lights.'))
                    return
            elif kind in ('stop', 'stop_search'):
                self._stop_cube_search()
                self.drive_deadline = 0
                if self.client:
                    self.motion.halt(self.client)
            elif kind == 'search':
                # The session owns the protected plan after the initial request.
                if self.cube_search is None:
                    self._start_cube_search(self.client, now, game=True)
            elif kind in reactions and self.client:
                self._companion_react('game_body_wake' if body_shake and kind == 'wake'
                                      else reactions[kind], self.client, now)
            # count/snore/input_accepted are represented by the current phase;
            # simulated sleep never changes the lifecycle or disables Stop.

    def _record_game(self, now):
        if self.game_recorded:
            return
        self.game_recorded = True
        snapshot = self.game.snapshot()
        score = snapshot['score']
        if self.brain.alive:
            self.brain.freeplay.outcome(now, 'game', score > 0)
        people = self.game_people | self._people_present(now)
        data = {'jeu': self.game_name, 'score': score, 'manches': len(self.game.results),
                'niveau': snapshot['level'], 'gagne': score > 0}
        if people:
            data['personnes_reconnues'] = len(people)
        if score > 0:
            self._camera_reward('win', now)
        self._mood_event('jeu_gagne' if score > 0 else 'jeu_perdu')
        self._remember('jeu_fini' if self.game_shared and self.game_had_input else 'jeu_solo',
                       subject=next(iter(people)) if len(people) == 1 else None, data=data)
        if self.game_shared and self.game_had_input:
            self._positive_social(now)
        self._event(_('{game} finished: {score}', game=i18n._(self.GAME_NAMES[self.game_name]), score=score))
        self._stop_cube_search()
        self._restore_game_light()

    GAME_FALL_SECONDS = .5          # provisional

    def _game_problem(self, now, object_id=None):
        c = self.client
        if (not c or self.phase != 'connected' or c.conn.state != c.conn.CONNECTED
                or self.state_at is None or now - self.state_at >= self.TELEMETRY_TIMEOUT):
            return _('Link or telemetry lost.')
        if object_id is None and isinstance(self.game, MemoireCubesGame):
            if (not self.cubes_multi_confirmed or len(self.game_cubes) != 3
                    or any(self.cube_connections.get(radio_id, {}).get('factory_id') != factory
                           for radio_id, factory in self.game_cubes.items())):
                return _('Memory cube disconnected or replaced: game interrupted.')
        elif (self.game.object_id if object_id is None else object_id) not in self.cube_connections:
            return _('Cube disconnected.')
        if self.lifecycle != 'awake':
            return _('Game interrupted: Cozmo only plays when awake.')
        # Holding or moving Cozmo is part of playing: these games command no wheels
        # and clips still go through the common motion protection. Only a lasting
        # fall stops them (the flag also flickers when he is moved briskly).
        # Cache-cache, no longer offered, searches on its wheels and stays strict.
        falling = bool(c.robot_status & 0x20)
        if isinstance(self.game, CacheCacheGame) and object_id is None:
            if c.robot_status & (0x8 | 0x20 | 0x4000):
                return _('Game interrupted: robot picked up or edge detected.')
        elif falling and object_id is not None:
            return _('Put Cozmo down to play.')
        if not falling:
            self.game_falling_since = None
        elif self.game_falling_since is None:
            self.game_falling_since = now
        elif now - self.game_falling_since >= self.GAME_FALL_SECONDS:
            return _('Game interrupted: Cozmo is falling.')
        if 0 < c.battery_voltage < self.low_battery_voltage:
            return _('Low battery: game stopped.')
        return None

    def _game_snapshot(self):
        snapshot = self.game.snapshot()
        if isinstance(self.game, SuiteCouleursGame):
            snapshot['max_length'] = snapshot['total_rounds']
        if isinstance(self.game, MemoireCubesGame):
            for number, cube in enumerate(snapshot['cubes'], 1):
                ident = next((radio_id for radio_id, factory in self.game_cubes.items()
                              if factory == cube['factory_id']), None)
                current = self.cube_connections.get(ident, {})
                cube['object_id'] = ident
                cube['connected'] = current.get('factory_id') == cube['factory_id']
                cube['number'] = number
        return snapshot

    def _positive_social(self, now):
        """Only attribute praise/play to recognized people actually in view."""
        if self._face_in_view(now):
            for label in self._labels_in_view(now):
                self.positive_social[label] = now

    def _gift_show(self, c, now, person):
        self.gift_person = person
        self._companion_react('gift_show', c, now, {'nom': person})

    def _restore_gift_lights(self):
        saved, self.gift_lights = self.gift_lights, None
        if saved is None or self.client is None:
            return
        for ident, factory, color in saved['cubes']:
            if self.cube_connections.get(ident, {}).get('factory_id') == factory:
                name = self._cube_name(self.cube_connections[ident]['type'])
                try:
                    self._cube_light(ident, self.cube_colors.get(name, color), temporary=True)
                except Exception:
                    self._event(_('Cube colour unavailable after the show'))

    def _answer_name(self, c, now):
        if not self._gaze_motor_safe(c, now):
            return False
        faces = [t for t, at in self.gaze_faces if now - at <= self.GAZE_FACE_MAX_AGE_S]
        point = max(faces, key=lambda t: (t.familiarity, bool(t.name))).point if faces else (.3, .5)
        if self.reactive_face is not None:
            self.reactive_face.set_gaze({'parameters': gaze_decisions.face_parameters(point)}, now)
        if self._turn_safe(now):
            current = math.degrees(c.head_angle.radians)
            offset = max(-gaze_decisions.MAX_HEAD_DEG, min(gaze_decisions.MAX_HEAD_DEG,
                         (1 - 2 * point[1]) * gaze_decisions.MAX_HEAD_DEG)) if faces else self.NAME_HEAD_NUDGE_DEG
            self.motion.head('compagnon', c, math.radians(max(self.GAZE_HEAD_MIN_DEG, min(self.GAZE_HEAD_MAX_DEG, current + offset))))
            self._note_gaze_follower('head', now)
            self.last_auto_move = now
        if not faces:
            self.name_focus_until = 0.0
            self.name_look_until, self.name_look_step = now + self.NAME_LOOK_S, None
        else:
            self.name_look_until, self.name_look_step = 0.0, None
            self.name_focus_until = now + self.NAME_LOOK_S
            self.gaze_state = gaze_decisions.GazeState()
        self._companion_react('called_by_name', c, now)
        return True

    def _game_tick(self, now, advance=True):
        self._cube_connection_tick(now)
        self._cubes_diagnostic_tick(now)
        self._game_preparation_tick(now)
        self._cube_gesture_stream_tick()
        self._world_changes_tick()
        if not self.game.active:
            return
        self.game_people |= self._people_present(now)
        self.game_shared |= bool(self.game_people or self._face_in_view(now))
        problem = self._game_problem(now)
        if problem:
            self._stop_game(problem)
            return
        before = self.game.state
        if advance:
            self.game.tick(now)
        if self.game_name != 'feu_vert':
            self._dispatch_game_actions(now)
            if self.game.state == 'finished':
                self._record_game(now)
            return
        if self.game.state != before:
            self._apply_game_light()
            if self.game.state == 'finished':
                self._event(_('Green Light finished: {score}/6', score=self.game.snapshot()['score']))
                if len(self.game.results) == self.game.ROUNDS:
                    self.progress.record(self.game.level, self.game.results, self.game.automatic)
                    score = self.game.snapshot()['score']
                    if score >= 4:
                        self._camera_reward('win', now)
                    self._mood_event('jeu_gagne' if score >= 4 else 'jeu_perdu')
                    # Who played (B1): the person as subject when one was recognized, their number, never names.
                    people = self.game_people | self._people_present(now)
                    data = {'jeu': 'feu_vert', 'score': score, 'manches': self.game.ROUNDS,
                            'niveau': self.game.level, 'gagne': score >= 4}
                    if people:
                        data['personnes_reconnues'] = len(people)
                    self._remember('jeu_fini', subject=next(iter(people)) if len(people) == 1 else None, data=data)
                    if self.game_shared and self.game_had_input:
                        self._positive_social(now)
                    self._restore_game_light()
                    # The game is over: say it, so nobody has to look at the screen.
                    self._companion_react('game_finish_win' if score >= 4 else 'game_finish_lose', self.client, now)
