"""Charger and battery: carried home, charge time, departures, leaving the charger.

Part of RobotSession; conventions in cozmonaute/session/__init__.py.
"""

import math
import os
import time
from collections import deque
from ..event_journal import Level
from .. import i18n
from ..i18n import _
from ..navigation import angle, charger_frame
from .common import RobotError


def volts(value):
    text = '{:.2f} V'.format(value)
    return text.replace('.', ',') if i18n.language() == 'fr' else text


def duration(seconds):
    return '{:.0f} s'.format(seconds) if seconds < 120 else '{:.0f} min'.format(seconds / 60)


class ChargerMixin:
    """Charger and battery: carried home, charge time, departures, leaving the charger."""

    CARRIED_HOME_MAX_GAP = 90.0
    CARRIED_HOME_FILE = None      # set by the console's main program (not in tests)

    # Leaving the charger: the front cliff sensor sees the platform edge as a
    # drop (observed 2026-11-12, ~22 mm), so stop-on-cliff is suspended for a
    # straight, bounded drive and always re-enabled afterwards.
    CHARGER_EXIT_SPEED = 30.0
    CHARGER_EXIT_EXTRA_MM = 60.0
    CHARGER_EXIT_MAX_MM = 90.0
    CHARGER_EXIT_CONTACT_MM = 40.0
    CHARGER_EXIT_TIMEOUT = 6.0
    DOCK_CLIFF_IGNORE_MM = 40.0

    def _init_charger_state(self):
        self.charger_present = None
        self.charger_candidate = None
        self.charger_changed_at = 0.0
        # Since when the robot is on its charger, whatever companion mode does; brief contact losses do not count.
        self.charger_since = None
        self.charger_off_at = None
        # During this stay: the charging flag was seen on, and since when it is off again (see _track_charge_time).
        self.charge_seen = False
        self.charge_ended_at = None
        # The last departure from the charger, for the diagnostics and the anti-loop; kept across reconnections.
        self.departure = None
        self.weak_return_pending = False   # went back for a low battery shortly after leaving: the next stay is longer
        self.weak_stay = False             # this stay follows such a return
        # Off the charger: (time, volts) samples for a filtered voltage; on it the robot reads the charger's voltage.
        self.battery_samples = deque()
        self.battery_sampled_at = None
        # Leaving the charger (Anki DriveOffChargerContacts + 60 mm): see _charger_exit_tick.
        self.charger_exit = None
        self.charger_exit_result = {'state': 'idle', 'reason': None, 'distance_mm': None}
        self.cliff_guard_receipt = None
        self.cliff_guard_requested_at = None
        # Provisional, adjustable threshold; not a battery percentage.
        self.low_battery_voltage = 3.5

    def _save_carried_home(self):
        """Also on disk, so that a restart of the console keeps the charger (wall-clock time)."""
        if not self.CARRIED_HOME_FILE:
            return
        try:
            import json
            os.makedirs(os.path.dirname(self.CARRIED_HOME_FILE), exist_ok=True)
            with open(self.CARRIED_HOME_FILE, 'w') as out:
                json.dump({'saved': time.time(), 'source': self.carried_home['source'],
                           'rel': list(self.carried_home['rel'])}, out)
        except OSError:
            pass

    def _load_carried_home(self):
        if not self.CARRIED_HOME_FILE:
            return None
        try:
            import json
            with open(self.CARRIED_HOME_FILE) as src:
                data = json.load(src)
            os.remove(self.CARRIED_HOME_FILE)
        except (OSError, ValueError):
            return None
        age = time.time() - float(data.get('saved', 0))
        if not 0 <= age <= self.CARRIED_HOME_MAX_GAP or len(data.get('rel', ())) != 3:
            return None
        return {'at': time.monotonic() - age, 'source': data.get('source'), 'rel': tuple(data['rel'])}

    def _restore_carried_home(self, pose, unsafe):
        """After a reconnection, put the remembered charger back in the new odometry frame,
        assuming the robot did not move while the link was down (its wheels stop then)."""
        carried = self.carried_home
        if carried is None or pose is None or self.phase != 'connected':
            return
        self.carried_home = None
        if unsafe or self.charger_home is not None or time.monotonic() - carried['at'] > self.CARRIED_HOME_MAX_GAP:
            return
        rx, ry, rh = carried['rel']
        c, s = math.cos(pose.heading_rad), math.sin(pose.heading_rad)
        self.charger_home = (pose.x_mm + rx * c - ry * s, pose.y_mm + rx * s + ry * c,
                             angle(pose.heading_rad + rh), pose.origin_id)
        self.charger_home_source = carried['source']
        self._event(_('Charger position kept after reconnecting'))

    CHARGER_OFF_FOR = 1.5               # the charger contact flickers: only a lasting absence ends a charge

    # Gone back for a low battery this soon after leaving the charger: the next stay is longer (brain.WEAK_*).
    QUICK_RETURN = 600.0
    SHORT_STAY = 30.0
    # Off the charger, the voltage the companion decides on is the median of the last samples: an animation or the
    # wheels make it dip for a few seconds (3.73 V at rest, 3.70 V during an animation on 2026-11-27, lower while
    # driving). Provisional values, to be measured during the validation.
    BATTERY_FILTER_WINDOW = 15.0
    BATTERY_SAMPLE_PERIOD = .25
    # Seconds after leaving the charger at which the filtered voltage is written to the journal (diagnostics).
    DEPARTURE_REPORTS = (10.0, 60.0)

    def _track_charge_time(self, on_charger, now, charging=False):
        if on_charger:
            self.charger_off_at = None
            if self.charger_since is None:
                self.charger_since = now
                self.charge_seen, self.charge_ended_at = False, None
                if self.weak_return_pending:
                    self.weak_return_pending, self.weak_stay = False, True
                    self._event(_('Quick return for low battery: I charge longer this time'))
            if charging:
                self.charge_seen, self.charge_ended_at = True, None
            elif self.charge_seen and self.charge_ended_at is None:
                self.charge_ended_at = now
        elif self.charger_off_at is None:
            self.charger_off_at = now
        elif self.charger_since is not None and now - self.charger_off_at >= self.CHARGER_OFF_FOR:
            self._left_charger(self.charger_off_at)

    def _left_charger(self, at):
        """The stay on the charger is over: keep what the diagnostics and the anti-loop need."""
        stay = at - self.charger_since
        finished = self.charge_ended_at is not None
        self.departure = {'at': at, 'stay_s': stay, 'seen': self.charge_seen, 'finished': finished,
                          'weak': self.weak_stay, 'voltages': {}, 'low_return': None}
        self.charger_since = None
        # A brief contact (the charger touched while docking) is not the longer charge that was due.
        self.weak_return_pending = self.weak_stay and stay < self.SHORT_STAY
        self.charge_seen, self.charge_ended_at, self.weak_stay = False, None, False
        self._event(_('Left the charger after {duration} on it ({charge})', duration=duration(stay),
                      charge=_('charge complete') if finished else _('still charging') if self.departure['seen']
                      else _('no charge reported')))

    def _track_battery(self, on_charger, voltage, now):
        samples = self.battery_samples
        if on_charger:
            samples.clear()
            self.battery_sampled_at = None
            return
        if (type(voltage) in (int, float) and 0 < voltage < 10
                and (self.battery_sampled_at is None or now - self.battery_sampled_at >= self.BATTERY_SAMPLE_PERIOD)):
            self.battery_sampled_at = now
            samples.append((now, float(voltage)))
        while samples and now - samples[0][0] > self.BATTERY_FILTER_WINDOW:
            samples.popleft()
        self._departure_report(now)

    def _filtered_battery(self):
        """The median of the recent off-charger samples, or None."""
        values = sorted(v for _, v in self.battery_samples)
        if not values:
            return None
        middle = len(values) // 2
        return values[middle] if len(values) % 2 else (values[middle - 1] + values[middle]) / 2

    def _off_charger_for(self, now):
        """Seconds since the robot left its charger, None while on it or when unknown."""
        if self.charger_since is not None:
            return now - self.charger_off_at if self.charger_off_at is not None else None
        return now - self.departure['at'] if self.departure is not None else None

    def _departure_report(self, now):
        d = self.departure
        if d is None or self.charger_since is not None:
            return
        for after in self.DEPARTURE_REPORTS:
            key = 'tension_{:.0f}s_v'.format(after)
            if key in d['voltages'] or now - d['at'] < after:
                continue
            voltage = self._filtered_battery() if now - d['at'] < after + 5 else None
            d['voltages'][key] = round(voltage, 3) if voltage is not None else None
            if voltage is not None:
                self._event(_('Battery {seconds} s after leaving the charger: {voltage} (filtered voltage)',
                              seconds='{:.0f}'.format(after), voltage=volts(voltage)))

    def _battery_status(self, now):
        """What the companion decides on, for the validation: filtered voltage, this stay, the last departure."""
        filtered = self._filtered_battery()
        d = self.departure
        return {'filtered_voltage': round(filtered, 3) if filtered is not None else None,
                'on_charger_s': round(now - self.charger_since) if self.charger_since is not None else None,
                'charge_seen': self.charge_seen, 'longer_charge': self.weak_stay or self.weak_return_pending,
                'charge_ended_s': round(now - self.charge_ended_at) if self.charge_ended_at is not None else None,
                'off_charger_s': round(now - d['at']) if d is not None and self.charger_since is None else None,
                'last_stay_s': round(d['stay_s']) if d is not None else None,
                'departure_voltages': dict(d['voltages']) if d is not None else {}}

    def _low_battery_return(self, now):
        """The companion goes back to its charger for a low battery: soon after leaving it, charge longer next time."""
        off = self._off_charger_for(now)
        d = self.departure
        if d is not None and self.charger_since is None and d['low_return'] is None:
            d['low_return'] = {'after_s': off, 'voltage': self._filtered_battery()}
        if off is not None and off <= self.QUICK_RETURN and not self.weak_return_pending:
            self.weak_return_pending = True
            self._event(_('Low battery {duration} after leaving the charger: the next charge will be longer',
                          duration=duration(off)))

    def _return_data(self, now):
        """What the memory keeps of a return to the charger: the stay and the departure before it (diagnostics)."""
        d = self.departure
        if d is None:
            return None
        data = {'hors_chargeur_s': round(now - d['at']), 'charge_precedente_s': round(d['stay_s']),
                'charge_terminee': d['finished'], 'charge_longue': d['weak'],
                **{key: value for key, value in d['voltages'].items() if value is not None}}
        low = d['low_return']
        if self.home_purpose == 'rest':
            data['motif'] = 'repos'
        else:
            data['batterie_faible'] = low is not None
        if self.home_purpose != 'rest' and low is not None and low['voltage'] is not None:
            data['tension_retour_v'] = round(low['voltage'], 3)
        return data

    def _cliff_protection_ready(self):
        return bool(self.cliff_guard_receipt is not None and self.cliff_guard_receipt.is_set()
                    and self.cliff_guard_requested_at is not None and self.state_at is not None
                    and self.state_at > self.cliff_guard_requested_at)

    def _update_charger_edge(self, c, now):
        pose = self._navigation_pose()
        point = (pose.x_mm, pose.y_mm, pose.origin_id) if pose else None
        self.charger_edge.update(now, getattr(c, 'cliff_raw', None),
                                 bool(c.robot_status & (0x1000 | 0x2000)), point)
        if not self.charger_edge.void:
            self.charger_void_noted = False
        if self._near_charger(now) and (self.charger_edge.void or not self.charger_edge.available):
            reason = _('Real drop detected (raw sensor)') if self.charger_edge.void else _('Raw edge sensor unavailable')
            self._finish_charger_exit('failed', reason)
            self._finish_docking('failed', reason)
            self._finish_charger_search('failed', reason)
            self.motion.halt(c)

    def _near_charger(self, now):
        if self.charger_exit is not None:
            return True
        pose = self._navigation_pose()
        point = (pose.x_mm, pose.y_mm, pose.origin_id) if pose else None
        if self.charger_edge.near(now, point):
            return True
        if self.docking is not None and self.docking.get('phase') == 'reverse' and pose:
            return charger_frame((pose.x_mm, pose.y_mm), self.docking['home'])[0] < self.DOCK_CLIFF_IGNORE_MM
        run = self.charger_search
        if run and run.get('phase') in ('backup', 'seat', 'seated') and pose and run.get('dock'):
            return charger_frame((pose.x_mm, pose.y_mm), run['dock'])[0] < self.DOCK_CLIFF_IGNORE_MM
        return False

    def _edge_flags(self, c, now=None):
        flags = getattr(c, 'robot_status', 0)
        flags = flags if type(flags) is int else 0
        if self._near_charger(time.monotonic() if now is None else now):
            return (flags | 0x4000) if self.charger_edge.void else (flags & ~0x4000)
        return flags

    def _request_cliff_protection(self, c):
        self.cliff_guard_requested_at = time.monotonic()
        self.cliff_guard_receipt = None
        if hasattr(c, 'request_cliff_protection'):
            self.cliff_guard_receipt = c.request_cliff_protection()
        else:
            # Custom transports must provide a receipt before charger motion is allowed.
            from pycozmo.protocol_encoder import EnableStopOnCliff
            c.conn.send(EnableStopOnCliff(enable=True))

    def _charger_motion_problem(self, c, now):
        if self.motion.stop_latched:
            return _('Stop requested.')
        if (c is not self.client or self.phase != 'connected'
                or c.conn.state != c.conn.CONNECTED):
            return _('Link lost.')
        if (self.state_at is None or not 0 <= now - self.state_at < .5):
            return _('Telemetry unavailable or too old.')
        if not self._cliff_protection_ready():
            return _('Edge protection not confirmed: wait or reconnect Cozmo.')
        raw = getattr(c, 'cliff_raw', None)
        if type(raw) not in (int, float) or not math.isfinite(raw) or not 0 <= raw <= 65535:
            return _('Raw edge sensor unavailable.')
        state = self._migration_motion_state()
        if state['picked_up'] or state['falling'] or state['upside_down']:
            return _('Robot picked up, falling or lying down: put Cozmo flat.')
        return None

    def _start_charger_exit(self, c, now, *, origin='interface'):
        if problem := self._charger_motion_problem(c, now):
            raise RobotError(problem)
        if c.battery_voltage <= 0 or c.battery_voltage < self.brain.battery_low:
            raise RobotError(_('Battery too low to leave the charger.'))
        if not c.robot_status & 0x1000:
            raise RobotError(_('Cozmo is not on his charger.'))
        if c.robot_status & (0x8 | 0x20):
            raise RobotError(_('Put Cozmo back on his charger before driving him off it.'))
        pose = self._navigation_pose()
        if pose is None:
            raise RobotError(_('Robot position unavailable.'))
        from pycozmo.protocol_encoder import EnableStopOnCliff
        self._stop_search(_('Leaving the charger'))
        self._stop_companion(_('Leaving the charger'), keep_wanted=True)
        self.autonomy = False
        self.motion.halt(c)
        c.cancel_anim()
        self.charger_exit = {'client': c, 'motion_origin': origin, 'started': now, 'x': pose.x_mm, 'y': pose.y_mm,
                             'origin': pose.origin_id, 'off_at_mm': None, 'distance_mm': 0.0}
        self.charger_exit_result = {'state': 'running', 'reason': None, 'distance_mm': 0.0}
        try:
            c.conn.send(EnableStopOnCliff(enable=False))
            self._event(_('Leaving the charger; edge protection suspended'))
            self._require_motion(self.motion.wheels(origin, c, self.CHARGER_EXIT_SPEED, self.CHARGER_EXIT_SPEED))
            self.drive_deadline = now + 0.6
        except Exception:
            self._finish_charger_exit('failed', _('Cannot leave the charger'))
            raise

    def _finish_charger_exit(self, state, reason):
        run = self.charger_exit
        if run is None:
            return
        self._end_goal('charger_exit', state, 'exit_' + state)
        self.charger_exit = None
        self.drive_deadline = 0
        c = run['client']
        self.charger_exit_result = {'state': state, 'reason': reason,
                                    'distance_mm': round(run['distance_mm'], 1)}
        try:
            try:
                c.cancel_anim()
            finally:
                self.motion.halt(c)
        finally:
            try:
                self._request_cliff_protection(c)
            except Exception:
                self._event(_('Edge protection not restored: reconnect the robot'), level=Level.WARN)
                return
        if state == 'completed':
            # A deliberate exit is not a wake trigger: commit the charger change now.
            self.charger_present = self.charger_candidate = False
            self.pending_wake_after_put_down = False
        self._event(_('Leaving the charger: {reason} ({distance} mm); edge protection restored',
                      reason=reason, distance='{:.0f}'.format(run['distance_mm'])))

    def _charger_exit_tick(self, now):
        run = self.charger_exit
        if run is None:
            return
        c = self.client
        if self.charger_edge.void:
            self._finish_charger_exit('failed', _('Real drop detected (raw sensor)'))
            return
        if c is not run['client'] or self.phase != 'connected' or c.conn.state != c.conn.CONNECTED:
            self._finish_charger_exit('failed', _('Link lost'))
            return
        if problem := self._charger_motion_problem(c, now):
            self._finish_charger_exit('failed', problem)
            return
        # Cliff protection is off while leaving the charger: stay strict.
        if self.state_at is None or now - self.state_at > 0.5:
            self._finish_charger_exit('failed', _('Telemetry too old'))
            return
        if c.robot_status & (0x8 | 0x20):
            self._finish_charger_exit('failed', _('Robot picked up or falling'))
            return
        pose = self._navigation_pose()
        if pose is None or pose.origin_id != run['origin']:
            self._finish_charger_exit('failed', _('Position frame changed'))
            return
        run['distance_mm'] = math.hypot(pose.x_mm - run['x'], pose.y_mm - run['y'])
        on_charger = bool(c.robot_status & 0x1000)
        if not on_charger and run['off_at_mm'] is None:
            run['off_at_mm'] = run['distance_mm']
        if run['off_at_mm'] is not None and run['distance_mm'] >= min(
                self.CHARGER_EXIT_MAX_MM, run['off_at_mm'] + self.CHARGER_EXIT_EXTRA_MM):
            self._finish_charger_exit('completed', _('Left the charger'))
        elif on_charger and run['distance_mm'] >= self.CHARGER_EXIT_CONTACT_MM:
            self._finish_charger_exit('failed', _('Still on the charger'))
        elif run['distance_mm'] >= self.CHARGER_EXIT_MAX_MM:
            self._finish_charger_exit('failed', _('Maximum distance reached'))
        elif now - run['started'] > self.CHARGER_EXIT_TIMEOUT:
            self._finish_charger_exit('failed', _('Timed out'))
        else:
            self.motion.wheels(run.get('motion_origin', 'interface'), c, self.CHARGER_EXIT_SPEED, self.CHARGER_EXIT_SPEED)
            self.drive_deadline = now + 0.6
