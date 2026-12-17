"""Firmware cube docking, putting a cube down and lift checks.

Part of RobotSession; conventions in cozmonaute/session/__init__.py.
"""

import math
import os
import threading
import time
from ..i18n import _
from ..navigation import angle
from .common import RobotError


class FirmwareDockMixin:
    """Firmware cube docking, putting a cube down and lift checks."""

    # --- Experimental: docking with the robot's own controller -------------
    FW_DOCK_ACTIONS = {'pickup_low': 0, 'pickup_high': 1, 'place_low': 3, 'roll_low': 5, 'align': 10}
    FW_DOCK_TIMEOUT = 30.0

    def _init_fw_dock_state(self):
        self.fw_dock = None                # experimental docking with the robot's own controller
        self.fw_dock_log = []
        self.fw_dock_result = None         # latest PickAndPlaceResult: {'at', 'success', 'result'}
        self.lift_load = None              # latest LiftLoad answer: {'at', 'has_load'}
        self.lift_check_due = None
        self.put_down_run = None
        self.robot_ts = None               # latest robot clock from RobotState

    def _marker_catalog_names(self):
        catalog = self._marker_catalog
        return {v['name'] for v in getattr(catalog, 'variants', {}).values()} if catalog is not None else set()

    def _fw_log(self, entry):
        self.fw_dock_log = (self.fw_dock_log + [dict(entry, at=round(time.monotonic(), 2))])[-60:]

    def _on_robot_state_packet(self, client, packet):
        # Robot clock (ms), to stamp what is sent about a camera image.
        self.robot_ts = int(getattr(packet, 'timestamp', 0) or 0)

    def _on_dock_event(self, client, packet):
        with self.lock:
            if not self._owns_packet_source(client):
                return
            fields = {}
            for slot in getattr(type(packet), '__slots__', ()):
                value = getattr(packet, slot.lstrip('_'), None)
                fields[slot.lstrip('_')] = value.name if hasattr(value, 'name') else value
            name = type(packet).__name__
            self._fw_log({'event': name, **fields})
            self._event(_('Robot docking: {event} {fields}', event=name, fields=fields))
            if name == 'LiftLoad':
                self.lift_load = {'at': time.monotonic(), 'has_load': bool(fields.get('has_load'))}
            if name == 'PickAndPlaceResult':
                self.fw_dock_result = {'at': time.monotonic(), 'success': bool(fields.get('did_succeed')),
                                       'result': fields.get('result')}
                if fields.get('did_succeed') and getattr(self, 'cube_play_dock_kind', 'pickup') != 'roll':
                    # The firmware also reports success with an empty lift (seen 2026-11-14): ask once
                    # the lift has finished rising (a moving lift could mislead the load reading).
                    self.lift_check_due = time.monotonic() + 0.8
                if self.fw_dock is not None:
                    self.fw_dock['done'] = _('Result received')

    def _start_fw_dock(self, c, data, keep_companion=False):
        from pycozmo import protocol_encoder as pe
        if not hasattr(pe, 'DockWithObject'):
            raise RobotError(_('PyCozmo without docking messages.'))
        if c.robot_status & (0x8 | 0x20 | 0x1000):
            raise RobotError(_('Put Cozmo down flat, off the charger.'))
        if self._marker_catalog_loaded() is None:
            raise RobotError(_('Marker catalog unavailable.'))
        action = data.get('action', 'pickup_low')
        if action not in self.FW_DOCK_ACTIONS:
            raise ValueError(_('Unknown docking action.'))
        method = data.get('method', 2)
        if type(method) is not int or not 0 <= method <= 3:
            raise ValueError(_('Invalid docking method.'))
        self._stop_search(_('Docking with the cube'))
        if not keep_companion:
            self._stop_companion(_('Docking with the cube'))
            self.autonomy = False
        origin = 'compagnon' if keep_companion else 'interface'
        self.motion.halt(c)
        self.motion.lift(origin, c, 32)
        self.cube_carried = self.cube_put_down_due = False
        self.motion.head(origin, c, math.radians(-15))
        self._set_camera(c, True)
        from ..firmware_dock import DISTANCE_SCALE
        try:
            c.conn.send(pe.SetCarryState(state=pe.CarryState.CARRY_NONE))
        except AttributeError:
            pass
        run = {'client': c, 'motion_origin': origin, 'action': self.FW_DOCK_ACTIONS[action], 'method': method, 'sent': False,
               'started': time.monotonic(), 'done': None, 'frames': 0, 'signals': 0, 'tracked': 0, 'detected': 0,
               'speed': float(data.get('speed', 60.0)), 'scale': float(data.get('scale', DISTANCE_SCALE)),
               'x_offset': float(data.get('x_offset', 0.0)), 'load_check': bool(data.get('load_check', False)),
               # The marker's yaw from a single small marker is too noisy: the controller then swings
               # out to square up and loses the cube (hardware 2026-11-14). With 0 it drives straight
               # at the marker, correcting only sideways; the first real pickup came that way.
               'angle_sign': 1.0 if data.get('angle') == 'measured' else 0.0}
        self.fw_dock = run
        self.fw_dock_log = []
        self._event(_('Cube docking by the robot (trial)'))
        threading.Thread(target=self._fw_dock_worker, args=(run,), daemon=True).start()

    def _stop_fw_dock(self, reason, abort=True):
        run = self.fw_dock
        if run is None:
            return
        self.fw_dock = None
        if abort:
            try:
                from pycozmo import protocol_encoder as pe
                self.motion.send('compagnon', run['client'], pe.AbortDocking())
                self.motion.halt(run['client'])
            except Exception:
                pass
        lease = run.get('lease')
        if lease:
            self.motion.finish(lease, stop=abort)
        self._fw_log({'end': reason, 'frames': run['frames'], 'signals': run['signals'],
                      'tracked': run['tracked'], 'detected': run['detected']})
        self._event(_('Docking with the cube: {reason}', reason=reason))

    def _pickup_verdict(self, result, now):
        """'success' only when something confirms the cube is on the lift: the robot's lift-load
        answer, else the cube itself reporting motion during the pickup. None while waiting."""
        if not result['success']:
            return 'failed'
        if getattr(self, 'cube_play_dock_kind', 'pickup') == 'roll':
            return 'success'
        load = self.lift_load
        if load is not None and load['at'] >= result['at']:
            verdict = 'success' if load['has_load'] else 'failed'
        elif now - result['at'] < 4.0:
            return None
        else:
            target = self._target_cube_id()
            moved_at = self.cube_moved_at.get(target)
            verdict = 'success' if (target is not None and moved_at is not None
                                    and self.cube_play_pickup_at is not None
                                    and moved_at >= self.cube_play_pickup_at) else 'failed'
        if verdict == 'failed' and not getattr(self, '_empty_lift_noted', None) == result['at']:
            self._empty_lift_noted = result['at']
            self._event(_('Lift raised empty: pickup missed'))
        return verdict

    def _start_put_down(self, c, *, origin='interface'):
        """Lower the lift to the floor, tell the robot it no longer carries anything, back off."""
        from pycozmo import protocol_encoder as pe
        result = self.motion.lift(origin, c, 32)
        self.put_down_run = {'lowered': result is None or bool(result), 'client': c, 'motion_origin': origin, 'phase': 'lowering', 'until': time.monotonic() + 1.2, 'from': None}
        self._event(_('I am putting the cube down'))

    def _lift_check_tick(self, now):
        due, c = self.lift_check_due, self.client
        if due is None or c is None or now < due:
            return
        flags = self._edge_flags(c)
        if flags & 0x100 or now > due + 2.0:        # lift in position (or give up waiting)
            self.lift_check_due = None
            try:
                from pycozmo import protocol_encoder as pe
                self.motion.send('compagnon', c, pe.CheckLiftLoad())
            except Exception:
                pass

    def _stop_put_down(self):
        run, self.put_down_run = self.put_down_run, None
        if run is not None and run['phase'] == 'backing' and run['client'] is self.client and self.client:
            self.motion.wheels('compagnon', self.client, 0, 0)
            self.drive_deadline = 0

    def _carried_cube_tick(self, now):
        """Put down a cube left on the lift by an interrupted game, through the motion gate."""
        if self.motion.stop_latched:
            self.cube_put_down_due = False      # Stop: no automatic movement, even after Resume
        c = self.client
        if (not self.cube_put_down_due or c is None or self.phase != 'connected' or self.lifecycle != 'awake'
                or not self.brain.enabled or self.state_at is None or now - self.state_at >= self.TELEMETRY_TIMEOUT
                or self.cube_play is not None or self.fw_dock is not None or self.motion.active
                or self.program.active or self.game.active or self.navigation.active or self.cliff_retreat
                or self._edge_flags(c) & (0x8 | 0x20 | 0x1000 | 0x2000 | 0x4000)):
            return
        self._start_put_down(c, origin='compagnon')

    PUT_DOWN_BACKUP_MM = 50.0

    def _put_down_tick(self, now):
        from pycozmo import protocol_encoder as pe
        run = self.put_down_run
        if run is None:
            return self._carried_cube_tick(now)
        c = run['client']
        if c is not self.client or self.phase != 'connected':
            self.put_down_run = None
            return
        flags = self._edge_flags(c)
        if flags & (0x8 | 0x20 | 0x1000 | 0x4000):
            self._stop_put_down()
            return
        pose = self._navigation_pose()
        if run['phase'] == 'lowering' and now >= run['until']:
            try:
                c.conn.send(pe.SetCarryState(state=pe.CarryState.CARRY_NONE))
            except AttributeError:
                pass
            if run['lowered']:
                self.cube_carried = self.cube_put_down_due = False
            # Backing up is blind: only over floor already stood on.
            run.update(phase='backing', until=now + 3.0, start=pose and (pose.x_mm, pose.y_mm),
                       goal=min(self.PUT_DOWN_BACKUP_MM, self._backup_room(self.PUT_DOWN_BACKUP_MM + 20) - 20))
        elif run['phase'] == 'backing':
            moved = (math.hypot(pose.x_mm - run['start'][0], pose.y_mm - run['start'][1])
                     if pose is not None and run['start'] else 0.0)
            if moved >= run['goal'] or now >= run['until'] or run['goal'] < 10:   # no room: put down in place
                self.motion.wheels(run.get('motion_origin', 'interface'), c, 0, 0)
                self.drive_deadline = 0
                self.put_down_run = None
                self._event(_('Cube put down'))
            else:
                self.motion.wheels(run.get('motion_origin', 'interface'), c, -30.0, -30.0)
                self.drive_deadline = now + 0.6

    def _fw_record(self, run, image, arrived, head, pose, nearest, signal):
        """With COZMO_SEARCH_DEBUG set, keep every docking image and what was made of it."""
        folder = os.environ.get('COZMO_SEARCH_DEBUG')
        if not folder:
            return
        try:
            import json
            name = f'dock-{run["started"]:.0f}-{run["frames"]:03d}.png'
            image.save(os.path.join(folder, name))
            with open(os.path.join(folder, f'dock-{run["started"]:.0f}.jsonl'), 'a') as out:
                out.write(json.dumps({'image': name, 'at': arrived, 'head': head,
                                      'pose': pose and [pose.x_mm, pose.y_mm, pose.heading_rad],
                                      'corners': nearest and nearest['corners_xy'],
                                      'how': run.get('how'), 'signal': signal and list(signal.__dict__.values())}) + '\n')
        except Exception:
            pass

    def _fw_dock_worker(self, run):
        from pycozmo import protocol_encoder as pe
        from ..firmware_dock import error_signal, predict_corners
        last_ts = None
        while True:
            with self.lock:
                if self.fw_dock is not run:
                    return
                if run['done']:
                    self._stop_fw_dock(run['done'], abort=False)
                    return
                lease = run.get('lease')
                if lease is not None and not lease.active:
                    self._stop_fw_dock(lease.reason, abort=False)
                    return
                if time.monotonic() - run['started'] > self.FW_DOCK_TIMEOUT:
                    self._stop_fw_dock(_('timed out'))
                    return
                image, ts, arrived, c = self.raw_image, self.raw_image_ts, self.raw_image_at, run['client']
                image_pose, image_head, image_reference = self.raw_image_pose, self.raw_image_head, self.raw_image_reference
                head = c.head_angle.radians
                pose = self._navigation_pose()
            if image is None or ts is None or arrived == last_ts:
                time.sleep(.02)
                continue
            last_ts = arrived
            gray = image.convert('L')
            nearest = None
            track = run.get('track')
            if track is not None and arrived - track['at'] < 0.8 and pose is not None:
                # Follow the cube from the previous image (fast), like the app's tracker, starting
                # from where the robot's own motion says it should now be.
                dx, dy = pose.x_mm - track['pose'][0], pose.y_mm - track['pose'][1]
                travelled = dx * math.cos(track['pose'][2]) + dy * math.sin(track['pose'][2])
                turned = angle(pose.heading_rad - track['pose'][2])
                guess = predict_corners(track['corners'], track['distance'], travelled, turned,
                                        head - track['head'])
                try:
                    nearest = self._marker_catalog.track_quad(gray, guess, track['code'], shift_px=6, max_error=.24)
                except Exception:
                    nearest = None
                run['tracked'] += nearest is not None
                run['how'] = 'tracked' if nearest is not None else None
            if nearest is None:
                try:
                    names = {n for n in self._marker_catalog_names() if 'LIGHTCUBE' in n}
                    found = [o for o in self._marker_catalog.detect(gray, refine=True, refine_names=names,
                                                                    refine_limit=1)['observations']
                             if 'LIGHTCUBE' in o['match'].get('name', '')
                             and not o['match']['name'].endswith(('_TOP', '_BOTTOM'))]
                except Exception:
                    found = []
                if found:
                    nearest = max(found, key=lambda o: abs(o['corners_xy'][1][0] - o['corners_xy'][0][0]))
                    run['detected'] += 1
                    run['how'] = 'detected'
            signal = None
            if nearest is not None:
                signal = error_signal(nearest['corners_xy'], head, previous_angle=run.get('angle'),
                                      scale=run['scale'], x_offset_mm=run['x_offset'])
            if signal is not None and pose is not None:
                run['angle'] = signal.angle_rad
                run['track'] = {'corners': nearest['corners_xy'], 'code': nearest['match']['code'], 'at': arrived,
                                'pose': (pose.x_mm, pose.y_mm, pose.heading_rad), 'distance': signal.x_mm,
                                'head': head}
            self._fw_record(run, image, arrived, head, pose, nearest, signal)
            with self.lock:
                if self.fw_dock is not run:
                    return
                run['frames'] += 1
                if signal is None:
                    continue
                try:
                    if not run['sent']:
                        packet = pe.DockWithObject(speed_mmps=run['speed'], accel_mmps2=200.0, decel_mmps2=500.0,
                            action=run['action'], do_lift_load_check=run['load_check'], num_retries=0,
                            docking_method=run['method'], back_up_while_lifting_cube=False)
                        lease = self.motion.send(run.get('motion_origin', 'interface'), c, packet,
                            deadline=self.motion.clock() + max(0, self.FW_DOCK_TIMEOUT
                                - (time.monotonic() - run['started'])))
                        if not lease:
                            self._stop_fw_dock(lease.reason)
                            return
                        run['lease'] = lease
                        run['sent'] = True
                        self._fw_log({'sent': 'DockWithObject', 'action': run['action'], 'method': run['method']})
                    self.motion.send(run.get('motion_origin', 'interface'), c,
                        pe.DockingErrorSignal(timestamp=ts, x_dist_err_mm=signal.x_mm, y_hor_err_mm=signal.y_mm,
                            z_height_mm=signal.z_mm, angle_err_rad=run['angle_sign'] * signal.angle_rad,
                            is_approximate=False, did_tracking_succeed=True))
                except Exception as exc:
                    self._stop_fw_dock(_('Cannot send: {error}', error=(str(exc) or type(exc).__name__)[:160]))
                    return
                run['signals'] += 1
                if run['signals'] % 3 == 1:
                    self._fw_log({'signal': [round(signal.x_mm), round(signal.y_mm), round(math.degrees(signal.angle_rad), 1)],
                                  'ts': ts})
