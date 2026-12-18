"""Cube links and signals: radio, lights, gestures, the three-cube check.

Part of RobotSession; conventions in cozmonaute/session/__init__.py.
"""

import time
from collections import deque
from ..cube_slots import SlotAllocator, connect_cube, free_slot
from ..games import CacheCacheGame, MemoireCubesGame
from ..cube_gestures import CubeGestureRecognizer
from ..event_journal import Level
from .. import i18n
from ..i18n import _
from .common import RobotError


class CubesMixin:
    """Cube links and signals: radio, lights, gestures, the three-cube check."""

    def _init_cubes_state(self):
        self.objects = {}
        self.cube_connections = {}
        self.cubes_multi_confirmed = False
        self.cubes_multi_diagnostic = None
        self.cubes_multi_result = _('Three-cube check not run yet.')
        self.cubes_multi_reports = deque(maxlen=30)
        self.cube_reported_slots = {}
        self.cube_slots = SlotAllocator()
        self.cube_connect_pending = None
        self.cube_moved_at = {}
        self.cube_blinks = {}              # object_id -> time to restore its colour
        # The robot keeps a light state per connection slot and gives it to the next cube
        # connected there: the colour is remembered per slot and sent again on connection.
        self.cube_slot_colors = {}
        # Cubes the user paired in the original app, read from robot NV:
        # factory_id -> ObjectType value. Read-only.
        self.saved_cubes = {}
        self.saved_cubes_state = 'unknown'
        self.saved_cube_reader = None
        self.cube_tap_timestamps = {}
        self.cube_colors = {}
        self.cube_shaken_at = None
        self.cube_accel_streams = set()
        self.cube_pending_moves = {}
        self.cube_shake_until = {}
        self.cube_diagnostics = deque(maxlen=12)
        self.cube_attempts = {}
        self.cube_signal_at = 0.0

    def _read_saved_cubes(self, client):
        """Read the saved cube IDs once per connection; failure only loses the preference."""
        try:
            reader = self.saved_cube_reader
            if reader is None:
                from ..nv_storage import read_saved_cube_ids as reader
            slots = reader(client.conn, 5)
            saved = {int(factory_id): index + 1 for index, factory_id in enumerate(slots.values()) if factory_id}
            state = 'read' if saved else 'empty'
        except Exception:
            saved, state = {}, 'failed'
        with self.lock:
            if self.client is not client or self.phase != 'connected':
                return
            self.saved_cubes, self.saved_cubes_state = saved, state
            if saved:
                self._event(_('Cubes saved in the robot: {count}', count=len(saved)))
            elif state == 'failed':
                self._event(_('Saved cubes unreadable; usual automatic choice'),
                            level=Level.WARN)

    def _owns_packet_source(self, source):
        # PyCozmo dispatches protocol packets from Connection, while higher
        # level RobotState and camera events use Client as their source.
        return self.client is not None and (source is self.client or source is self.client.conn)

    def _on_object_available(self, client, packet):
        with self.lock:
            if not self._owns_packet_source(client):
                return
            ident = int(packet.factory_id)
            try:
                object_type = str(packet.object_type.name)
            except AttributeError:
                object_type = str(packet.object_type)
            if ident not in self.objects:
                self._event(_('Bluetooth object detected: {kind}', kind=object_type))
            type_value = getattr(packet.object_type, 'value', None)
            now = time.monotonic()
            if (ident in self.saved_cubes and ident not in self.cube_slots.reserved.values()
                    and now - self.objects.get(ident, {}).get('seen_at', -1e9) >= 30):
                self.cube_attempts.pop(ident, None)
            self.objects[ident] = {'type': object_type, 'type_value': type_value,
                                   'rssi': int(packet.rssi), 'seen_at': time.monotonic()}

    def _on_cube_connection(self, client, packet):
        with self.lock:
            if not self._owns_packet_source(client):
                return
            factory_id = int(packet.factory_id)
            if getattr(packet.object_type, 'value', None) not in (1, 2, 3):
                return
            self.cube_diagnostics.append({'object_id': int(packet.object_id),
                                          'factory_id': factory_id,
                                          'type': int(packet.object_type.value),
                                          'connected': bool(packet.connected),
                                          'at': time.time()})
            ident = int(packet.object_id)
            if ident in (0, 1, 2):
                self.cube_slots.observe(ident, factory_id, bool(packet.connected), int(packet.object_type.value))
            previous = self.cube_reported_slots.get(ident)
            replacement = bool(packet.connected and previous is not None and previous != factory_id)
            report = {'object_id': ident, 'factory_id': factory_id,
                      'type': int(packet.object_type.value), 'connected': bool(packet.connected),
                      'replacement': replacement, 'previous_factory_id': previous if replacement else None,
                      'at': time.time()}
            self.cubes_multi_reports.append(report)
            current = self.cube_connections.get(ident, {})
            changed = (not current or current.get('factory_id') != factory_id
                       or current.get('type') != str(packet.object_type.name)) if packet.connected else (
                           bool(current) and current.get('factory_id') == factory_id)
            if self.cubes_multi_diagnostic or (replacement and bool(current)) or changed:
                state = _('connected') if packet.connected else _('disconnected')
                self._event(_('Cube replacement: object_id={object_id}, factory_id={factory_id}, {state}, '
                              'previous factory_id={previous}', object_id=ident, factory_id=factory_id, state=state,
                              previous=previous) if replacement else
                            _('Cube report: object_id={object_id}, factory_id={factory_id}, {state}',
                              object_id=ident, factory_id=factory_id, state=state), category='cubes.multi')
            if (packet.connected and self.program.active and self.program.preparation
                    and self.program.preparation.get('blink_until') is not None
                    and (ident, factory_id) in self.program.cubes.values()
                    and current.get('factory_id') == factory_id
                    and current.get('type') == str(packet.object_type.name)):
                return
            if (packet.connected and self._preparing_game()
                    and self.game_preparation['state'] == 'blinking'
                    and self.game_preparation['cubes'].get(ident) == factory_id
                    and current.get('factory_id') == factory_id):
                return
            if (packet.connected and self.game.active and isinstance(self.game, MemoireCubesGame)
                    and current.get('factory_id') == factory_id
                    and current.get('type') == str(packet.object_type.name)):
                # Repeated connection reports must not replace a Memory cue with the chosen colour.
                return
            if packet.connected:
                self.cube_reported_slots[ident] = factory_id
                if replacement:
                    self.cubes_multi_confirmed = False
                    self.cubes_multi_result = _('Cube replaced: run the three-cube check again.')
                if (self._game_owns_cube(ident) and self.game.active
                        and self.cube_connections.get(int(packet.object_id), {}).get('factory_id') != factory_id):
                    # The physical slot already changed: never restore its old colour to the newcomer.
                    if isinstance(self.game, MemoireCubesGame):
                        self.game_saved_lights = [saved for saved in self.game_saved_lights if saved[0] != ident]
                    self._stop_game(_('The cube changed.'))
                if self.cube_connections.get(int(packet.object_id), {}).get('factory_id') != factory_id:
                    if self.program.active and (any(slot == int(packet.object_id) for slot, _ in self.program.cubes.values())
                            or self.program.cube and self.program.cube[0] == int(packet.object_id)):
                        self._stop_program(_("The sequence's cube changed."))
                    self.cube_tap_timestamps.pop(int(packet.object_id), None)
                    self.cube_moved_at.pop(int(packet.object_id), None)
                    self.cube_gestures.forget(int(packet.object_id))
                name = self._cube_name(packet.object_type.name)
                color = self.cube_colors.get(name, self.cube_slot_colors.get(int(packet.object_id), 'off'))
                self.cube_connections[int(packet.object_id)] = {'factory_id': factory_id,
                                                                'type': str(packet.object_type.name),
                                                                'battery_raw': None, 'color': color}
                self._cube_gesture_stream_tick()
                try:
                    self._cube_light(int(packet.object_id), color)
                except Exception:
                    pass
                if (name := self._cube_name(packet.object_type.name)) is not None:
                    self.world.connection(name, True)
                    self._discover_cube(name)
                self._event(_('Cube connected'))
            else:
                current = self.cube_connections.get(int(packet.object_id))
                if current and current['factory_id'] != factory_id:
                    return
                if self.program.active and (any(slot == int(packet.object_id) for slot, _ in self.program.cubes.values())
                            or self.program.cube and self.program.cube[0] == int(packet.object_id)):
                    self._stop_program(_("The sequence's cube disconnected."))
                if self.game.active and self._game_owns_cube(ident):
                    self._stop_game(_('Cube disconnected: game interrupted.')
                                    if isinstance(self.game, MemoireCubesGame) else _('Cube disconnected.'))
                if current and (name := self._cube_name(current['type'])) is not None:
                    self.world.connection(name, False)
                self.cube_connections.pop(int(packet.object_id), None)
                self.cube_moved_at.pop(int(packet.object_id), None)
                self.cube_blinks.pop(int(packet.object_id), None)
                self.cube_tap_timestamps.pop(int(packet.object_id), None)
                self.cube_accel_streams.discard(int(packet.object_id))
                self.cube_pending_moves.pop(int(packet.object_id), None)
                self.cube_shake_until.pop(int(packet.object_id), None)
                self.cube_gestures.forget(int(packet.object_id))
                self._event(_('Cube disconnected'))
            if not self._three_distinct_cubes():
                if self.cubes_multi_confirmed:
                    self.cubes_multi_result = _('Simultaneous connection lost: run the three-cube check again.')
                self.cubes_multi_confirmed = False
            diagnostic = self.cubes_multi_diagnostic
            if diagnostic and packet.connected and factory_id == diagnostic['pending']:
                diagnostic['pending'] = None
            self._cube_connection_tick(time.monotonic())
            if not packet.connected and not self.cube_connections and self.cube_connect_pending:
                factory, kind, _slot = self.cube_connect_pending
                self.cube_connect_pending = None
                try:
                    self._request_cube_connection(self.client, factory, kind, preferred_slot=1)
                except Exception:
                    self._event(_('Cannot change cube: connection request not sent.'),
                                category='cubes.multi')

    def _game_owns_cube(self, ident):
        if isinstance(self.game, MemoireCubesGame):
            return type(ident) is int and ident in self.game_cubes
        return ident == self.game.object_id

    CUBE_SHAKE_GRACE_S = .8  # PROVISIONAL: allow accel reversals after ObjectMoved.

    def _game_input(self, method, ident, now, *args):
        """Route supported inputs for the selected cube; isolate packet callbacks."""
        ready_tap = (self.game_preparation and isinstance(self.game, CacheCacheGame)
                     and method == 'tap' and self.game.state in ('counting', 'waiting_ready'))
        if (not self.game.active or not self._game_owns_cube(ident)
                or not ready_tap and not callable(getattr(self.game, method, None))):
            return False
        try:
            self._game_tick(now, advance=False)
            if not self.game.active:
                return False
            before = self.game.state
            if ready_tap:
                self.game.ready(now)
            elif isinstance(self.game, MemoireCubesGame):
                if self.cube_connections.get(ident, {}).get('factory_id') != self.game_cubes.get(ident):
                    self._stop_game(_('The cube changed.'))
                    return False
                getattr(self.game, method)(self.game_cubes[ident], *args, now)
            else:
                getattr(self.game, method)(ident, *args, now)
            meaningful = (ready_tap or method == 'cube_moved' and self.game_name == 'cache_cache'
                          and before in ('counting', 'waiting_ready', 'searching')
                          or method == 'gesture' and self.game_name == 'reveille_moi'
                          and before == 'sleeping' and self.game.state == 'waking'
                          or method == 'tap' and self.game_name in ('suite_couleurs', 'memoire_cubes') and before == 'input'
                          or method == 'tap' and self.game_name == 'feu_vert' and before in ('waiting', 'ready'))
            if meaningful:
                self.game_had_input = True
                self.game_shared |= bool(self._people_present(now) or self._face_in_view(now))
            if self.game_name == 'feu_vert':
                if self.game.state != before:
                    self._apply_game_light()
            else:
                self._dispatch_game_actions(now)
            return True
        except Exception:
            self._stop_game(_('Error receiving a game input: game stopped.'))
            return False

    def _on_cube_signal(self, client, packet):
        with self.lock:
            if not self._owns_packet_source(client) or int(packet.object_id) not in self.cube_connections:
                return
            now = time.monotonic()
            ident = int(packet.object_id)
            from pycozmo.protocol_encoder import ObjectTapped, ObjectMoved
            if isinstance(packet, ObjectTapped):
                # Reject duplicates and older serials before any game or gesture side effects.
                timestamp = int(packet.timestamp)
                previous = self.cube_tap_timestamps.get(ident)
                if previous is not None and not 0 < (timestamp - previous) % 2**32 < 2**31:
                    return
                self.cube_tap_timestamps[ident] = timestamp
            self._feed_cube_gestures(packet, now)
            if isinstance(packet, (ObjectTapped, ObjectMoved)):
                self._camera_activity()
            game_input = self.game.active and self._game_owns_cube(ident)
            if isinstance(packet, (ObjectTapped, ObjectMoved)) and not game_input:
                if now - self.cube_signal_at > 2:
                    self._event(_('Cube handled'))
                if isinstance(packet, ObjectMoved):
                    # Moves owned by feed/game preparation never enter free play,
                    # even if that activity ends during the grace period.
                    owned = (self._moteur_feed is not None or self._preparing_game()
                             or self.cube_play is not None)
                    if not owned and now >= self.cube_shake_until.get(ident, 0):
                        self.cube_pending_moves.setdefault(ident, now + self.CUBE_SHAKE_GRACE_S)
                else:
                    self.cube_signal_at = now
            if isinstance(packet, ObjectMoved):
                self.cube_moved_at[int(packet.object_id)] = now
                self._world_cube_moved(int(packet.object_id), now)
                if (int(packet.object_id) == self._target_cube_id() and self.cube_play is None
                        and self.fw_dock is None and self.put_down_run is None):
                    self.cube_seen = None
                if game_input:
                    self._game_input('cube_moved', ident, now)
                    # Wake Me Up (`reveille_moi`) uses the recognizer, not the unmeasured fallback.
            if isinstance(packet, ObjectTapped):
                if not game_input:
                    # During the feed window a tap is part of shaking the cube.
                    if self._moteur_feed is None:
                        self._accept_game_invitation(now)
                else:
                    self._game_input('tap', ident, now)
                if self.program.active:
                    self._program_tick(now, advance=False)
                    if (self.program.active and self.program.current
                            and self.program.current['op'] == 'wait_tap'
                            and ident == self.program.cube[0]):
                        self._complete_program_step('tap_received')
            if self.brain.enabled and self.searching and not game_input and isinstance(packet, (ObjectTapped, ObjectMoved)):
                self._stop_search(_('Cube handled'))

    GAME_INVITATION_TAP_S = 30.0   # a tap on a cube this soon after "shall we play?" means yes

    def _accept_game_invitation(self, now):
        invitation = self.game_invitation
        if invitation and now > invitation[1]:
            self.game_invitation = invitation = None
        if not invitation:
            return self._reaction_result('cube_tap', 'refused:no_invitation')
        game_key = invitation[0]
        reason = ('stop' if self.motion.stop_latched else 'companion_off' if not self.brain.enabled else
                  'game_locked' if self.stage_behavior is not None and game_key not in self.stage_behavior.unlocked_games else
                  'disconnected' if not self.client else
                  'not_awake' if self.lifecycle != 'awake' else
                  'sequence' if self.program.active or self.navigation.active else
                  'enrollment' if self.enrolling or self.hand_enrollment else
                  'stale_telemetry' if self.state_at is None or now - self.state_at >= self.TELEMETRY_TIMEOUT else
                  'edge' if self.cliff_retreat or self.client.robot_status & 0x4000 else
                  'gate_refused' if self.client.robot_status & (8 | 32) else
                  'game' if self.game.active or self._preparing_game() or self.cube_play is not None else None)
        if reason:
            if reason in ('disconnected', 'not_awake'):
                message = _('Cozmo is disconnected.') if not self.client else _('Cozmo is not awake.')
                self._event(_('Cannot start the game: {error}', error=message))
            return self._reaction_result('cube_tap', 'refused:' + reason)
        try:
            self._stop_cube_search()
            self._prepare_game(game_key, now)
        except (ValueError, RobotError) as exc:
            self._reaction_result('cube_tap', 'refused:gate_refused')
            self._event(_('Cannot start the game: {error}', error=str(exc)))
            return
        self.game_invitation = None
        if self.game_preparation and self.game_preparation['state'] == 'failed':
            return self._reaction_result('cube_tap', 'refused:gate_refused')
        if self.game_preparation and self.game_preparation['state'] == 'blinking':
            # A radio tap identifies the player's intent. One second of confirmation suffices.
            self.game_preparation['blink_until'] = now + 1.
            visible = self._reaction_eyes('cube_tap', self.client, now)
            self._reaction_result('cube_tap', 'played' if visible else 'merged')
        else:
            self._reaction_result('cube_tap', 'merged')
        self._event(_('Game started by a tap on the cube'))

    def _make_cube_gestures(self):
        try:
            return CubeGestureRecognizer(thresholds_file=self.gesture_thresholds)
        except (OSError, ValueError) as error:
            recognizer = CubeGestureRecognizer()
            recognizer.validation['fichier'] = str(error)
            self._event(_('Cube thresholds unreadable: provisional default values. {error}', error=str(error)))
            return recognizer

    def _feed_cube_gestures(self, packet, now):
        fields = {key: getattr(packet, key) for key in ('object_id', 'axis', 'axis_of_accel',
                  'accel_x', 'accel_y', 'accel_z') if hasattr(packet, key)}
        for event in self.cube_gestures.feed(type(packet).__name__, fields, now):
            ident, gesture = event['cube'], event['geste']
            if self.game.active and self._game_owns_cube(ident):
                self._game_input('gesture', ident, now, gesture)
                continue
            if self.cube_play is not None and ident == self._target_cube_id():
                continue
            if gesture == 'secoue':
                self.cube_shake_until[ident] = now + self.brain.CUBE_COOLDOWN
                self.cube_pending_moves.pop(ident, None)
                if self.cube_search is not None and not self.cube_search.get('game'):
                    self._stop_cube_search(_('The cube was shaken'))
                self._camera_activity()
                self.cube_shaken_at = now
            elif gesture not in ('tape',):
                # Additional labels are emitted only by a validated thresholds report.
                from ..signal_analysis import GESTURE_LABELS
                name = self._cube_name(self.cube_connections.get(ident, {}).get('type'))
                if name:
                    if self.brain.enabled and self.lifecycle == 'awake':
                        self._queue_world_change(name, _('Cube {number} was {gesture}.',
                                                 number=name[-1], gesture=i18n._(GESTURE_LABELS[gesture])), now)

    def _on_cube_radio_fact(self, client, packet):
        """Keep radio facts independently from the gated physical gesture labels."""
        with self.lock:
            if not self._owns_packet_source(client):
                return
            if int(packet.object_id) not in self.cube_connections:
                return
            now = time.monotonic()
            self._camera_activity()
            self._feed_cube_gestures(packet, now)
            name = self._cube_name(self.cube_connections.get(int(packet.object_id), {}).get('type'))
            if name is None:
                return
            if hasattr(packet, 'axis'):
                self.world.up_axis(name, getattr(packet.axis, 'name', None), now)
            else:
                self.world.stopped(name, now)
                self._game_input('cube_at_rest', int(packet.object_id), now)
            if not self.brain.enabled or self.lifecycle != 'awake':
                self._world_changes_tick()

    def _cube_light(self, object_id, color, *, temporary=False):
        from ..cube_lights import cube_light_state
        self.client.set_cube_lights(object_id, (cube_light_state(color),) * 4)
        self.cube_blinks.pop(object_id, None)
        if not temporary:
            self.cube_slot_colors[object_id] = color
        if object_id in self.cube_connections:
            self.cube_connections[object_id]['color'] = color

    CUBE_BLINK_S = 2.0

    def _cube_blink(self, object_id, now):
        """Blink the cube in its colour for a moment, then give it its colour back."""
        from ..cube_lights import cube_blink_state
        light = cube_blink_state(self.cube_connections[object_id].get('color', 'off'))
        self.client.set_cube_lights(object_id, (light,) * 4)
        self.cube_blinks[object_id] = now + self.CUBE_BLINK_S

    def _cube_blink_tick(self, now):
        for object_id, until in list(self.cube_blinks.items()):
            if now < until:
                continue
            self.cube_blinks.pop(object_id, None)
            if object_id in self.cube_connections and self.client:
                try:
                    self._cube_light(object_id, self.cube_connections[object_id].get('color', 'off'))
                except Exception:
                    pass

    def _apply_game_light(self):
        if self.game_name != 'feu_vert':
            self._dispatch_game_actions(time.monotonic())
            return
        try:
            self._cube_light(self.game.object_id, self.game.color, temporary=True)
        except Exception:
            if self.game.active:
                self._stop_game(_('Cannot send the lights.'))
            else:
                self.game_light_error = _('Cube switch-off not sent.')
                self.game.reason += ' ' + self.game_light_error

    def _set_cube_accel(self, c, ident, enable):
        if (ident in self.cube_accel_streams) == enable:
            return
        from pycozmo.protocol_encoder import StreamObjectAccel
        try:
            c.conn.send(StreamObjectAccel(object_id=ident, enable=enable))
        except Exception:
            return
        if enable:
            self.cube_accel_streams.add(ident)
        else:
            self.cube_accel_streams.discard(ident)

    def _cube_gesture_stream_tick(self):
        if (not self.client or self.phase != 'connected'
                or self.client.conn.state != self.client.conn.CONNECTED):
            return
        needed = (self.lifecycle == 'awake' and 'secoue' in self.cube_gestures.enabled
                  and (self.brain.enabled or self.game.active and self.game_name == 'reveille_moi'))
        for ident in self.cube_connections:
            self._set_cube_accel(self.client, ident, needed and (
                self.brain.enabled or ident == self.game.object_id))

    def _on_cube_power(self, client, packet):
        with self.lock:
            if self._owns_packet_source(client) and int(packet.object_id) in self.cube_connections:
                self.cube_connections[int(packet.object_id)]['battery_raw'] = int(packet.battery_level)

    @staticmethod
    def _cube_number(kind):
        return next((n for n in (1, 2, 3) if str(kind).endswith('LIGHTCUBE' + str(n))), None)

    def _three_distinct_cubes(self):
        cubes = list(self.cube_connections.values())
        return (set(self.cube_connections) == {0, 1, 2} and len({c['factory_id'] for c in cubes}) == 3
                and {self._cube_number(c['type']) for c in cubes} == {1, 2, 3})

    def _cubes_multi_snapshot(self, now):
        cubes = []
        for number in (1, 2, 3):
            connected = [(radio_id, cube) for radio_id, cube in self.cube_connections.items()
                         if self._cube_number(cube['type']) == number]
            radio_id, cube = connected[0] if len(connected) == 1 else (None, {})
            unique = bool(cube) and sum(c['factory_id'] == cube['factory_id']
                                       for c in self.cube_connections.values()) == 1
            detected = any(obj.get('type_value') == number and now - obj['seen_at'] < 30
                           for obj in self.objects.values())
            cubes.append({'number': number, 'connected': unique,
                          'available': unique or detected, 'object_id': radio_id,
                          'factory_id': cube.get('factory_id'),
                          'state': _('connected') if unique else _('detected') if detected else _('unavailable')})
        return {'confirmed': self.cubes_multi_confirmed and self._three_distinct_cubes(),
                'connected_count': len(self.cube_connections), 'cubes': cubes,
                'diagnostic_running': self.cubes_multi_diagnostic is not None,
                'last_result': self.cubes_multi_result,
                'reports': [dict(report) for report in self.cubes_multi_reports]}

    def _start_cubes_diagnostic(self, now):
        if self.cubes_multi_diagnostic:
            raise RobotError(_('Three-cube check already running.'))
        self._stop_companion(_('Explicit three-cube check'))
        self.cube_connect_pending = None
        self._release_cube_reservations()
        self.cubes_multi_confirmed = False
        # One physical identity per cube type, with paired identities preferred.
        candidates = []
        connected = {c['factory_id'] for c in self.cube_connections.values()}
        for number in (1, 2, 3):
            if any(self._cube_number(c['type']) == number for c in self.cube_connections.values()):
                continue
            choices = [factory for factory, obj in self.objects.items()
                       if obj.get('type_value') == number and now - obj['seen_at'] < 30
                       and factory not in connected]
            if choices:
                candidates.append(min(choices, key=lambda factory: (factory not in self.saved_cubes, factory)))
        self.cubes_multi_diagnostic = {'candidates': candidates, 'pending': None, 'deadline': now}
        self.cubes_multi_result = _('Three-cube check running…')
        self._event(self.cubes_multi_result, category='cubes.multi')
        for radio_id, cube in self.cube_connections.items():
            self._event(_('Cube already connected: object_id={object_id}, factory_id={factory_id}', object_id=radio_id, factory_id=cube['factory_id']),
                        category='cubes.multi')
        self._cubes_diagnostic_tick(now)

    def _finish_cubes_diagnostic(self, diagnostic_result):
        if self.cubes_multi_diagnostic is None:
            return
        self.cubes_multi_diagnostic = None
        self._release_cube_reservations()
        self.cubes_multi_result = diagnostic_result
        self._event(diagnostic_result, category='cubes.multi')

    def _cubes_diagnostic_tick(self, now):
        diagnostic = self.cubes_multi_diagnostic
        if diagnostic is None:
            return
        c = self.client
        if (not c or self.phase != 'connected' or c.conn.state != c.conn.CONNECTED
                or self.state_at is None or now - self.state_at >= self.TELEMETRY_TIMEOUT):
            self._finish_cubes_diagnostic(_('Check interrupted: link or telemetry lost.'))
            return
        if self._three_distinct_cubes():
            self.cubes_multi_confirmed = True
            self._finish_cubes_diagnostic(_('Three distinct cubes connected at the same time: Memory is available.'))
            return
        if diagnostic['pending'] is not None and now < diagnostic['deadline']:
            return
        if diagnostic['pending'] is not None:
            self._event(_('Check: no confirmation for factory_id={factory_id}.', factory_id=diagnostic['pending']),
                        category='cubes.multi')
            self._release_cube_reservations([slot for slot, factory in self.cube_slots.reserved.items()
                                             if factory == diagnostic['pending']])
            diagnostic['pending'] = None
        if not diagnostic['candidates']:
            missing = [str(cube['number']) for cube in self._cubes_multi_snapshot(now)['cubes']
                       if not cube['connected']]
            self._finish_cubes_diagnostic(_('Simultaneous connection not confirmed. Missing cubes: {cubes}. '
                                            'One-cube precaution kept.', cubes=', '.join(missing)))
            return
        factory = diagnostic['candidates'].pop(0)
        diagnostic['pending'], diagnostic['deadline'] = factory, now + self.CUBE_CONNECT_TIMEOUT_S
        try:
            self._request_cube_connection(c, factory, self.objects[factory]['type_value'], now=now)
        except Exception:
            self._finish_cubes_diagnostic(_('Check interrupted: connection request not sent.'))
            return
        self._event(_('Check: connection requested for factory_id={factory_id}.', factory_id=factory), category='cubes.multi')

    CUBE_CONNECT_TIMEOUT_S = 4.0

    def _release_cube_reservations(self, slots=None):
        # Cancel the robot's pending request before making its slot available again.
        for slot in list(self.cube_slots.reserved) if slots is None else slots:
            if slot in self.cube_slots.connected:
                continue
            try:
                free_slot(self.client, slot)
            except Exception:
                self._event(_('Release of cube slot {slot} not sent.', slot=slot), category='cubes.multi')
                continue
            self.cube_slots.free(slot)

    def _cube_connection_tick(self, now):
        if self.cube_connect_pending and now >= self.cube_connect_pending[2]:
            self.cube_connect_pending = None
            self._event(_('Cube change cancelled: disconnection not confirmed.'), category='cubes.multi')
        expired = [slot for slot, factory in self.cube_slots.reserved.items()
                   if slot not in self.cube_slots.connected
                   and now - self.cube_attempts.get(factory, -1e9) >= self.CUBE_CONNECT_TIMEOUT_S]
        self._release_cube_reservations(expired)

    def _request_cube_connection(self, client, factory_id, cube_type, *, preferred_slot=None, now=None):
        try:
            slot = self.cube_slots.allocate(factory_id, cube_type, preferred_slot=preferred_slot)
        except ValueError as exc:
            raise RobotError(_('No cube slot available, or a cube of this type is already reserved.')) from exc
        self.cube_attempts[factory_id] = time.monotonic() if now is None else now
        try:
            connect_cube(client, factory_id, slot)
        except Exception:
            if slot not in self.cube_slots.connected:
                self.cube_slots.free(slot)
            raise
        return slot

    def _cube_states(self, now):
        connected = {cube['factory_id'] for cube in self.cube_connections.values()}
        states = {}
        for ident in connected | set(self.saved_cubes) | set(self.objects):
            obj = self.objects.get(ident, {})
            if ident not in connected and ident not in self.saved_cubes and obj.get('type_value') not in (1, 2, 3):
                continue
            if ident in connected:
                state = 'connected'
            elif ident in self.cube_slots.reserved.values():
                state = 'connecting'
            elif now - obj.get('seen_at', -1e9) >= 30:
                if ident not in self.saved_cubes:
                    continue
                state = 'saved_silent'
            elif now - self.cube_attempts.get(ident, -1e9) < 30:
                state = 'failed'
            else:
                state = 'advertising'
            states[ident] = state
        return states

    def _connect_available_cube(self, client, now):
        self._cube_connection_tick(now)
        # Ordinary companion use keeps one cube; games and programs own preparation requests.
        if (self.program.active or self._preparing_game() or self.cubes_multi_diagnostic or self.cube_connect_pending or self.cube_connections
                or any(slot not in self.cube_slots.connected for slot in self.cube_slots.reserved)
                or any(now - at < 8 for at in self.cube_attempts.values())):
            return
        connected_ids = {cube['factory_id'] for cube in self.cube_connections.values()}
        # Saved cubes first, as the original app's manual cube pool; others remain a fallback.
        candidates = sorted(self.objects.items(), key=lambda item: item[0] not in self.saved_cubes)
        for factory_id, obj in candidates:
            if (obj.get('type_value') in (1, 2, 3) and factory_id not in connected_ids
                    and now - obj['seen_at'] < 15 and now - self.cube_attempts.get(factory_id, -1e9) >= 30):
                self._request_cube_connection(client, factory_id, obj['type_value'], preferred_slot=1, now=now)
                self._event(_('Connection to a saved cube requested') if factory_id in self.saved_cubes
                            else _('Connection to a cube requested'))
                return
