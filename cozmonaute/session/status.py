"""Status and diagnostics for the interface, camera images and effects.

Part of RobotSession; conventions in cozmonaute/session/__init__.py.
"""

import io
import math
import time
from ..firmware import describe_firmware
from ..humeurs import MOODS
from ..reactions import battery_percent
from ..i18n import _
from ..monde import CUBES


class StatusMixin:
    """Status and diagnostics for the interface, camera images and effects."""

    def _init_status_state(self):
        self.raw_image = None
        self.raw_image_at = 0.0
        self.camera_reward = None
        self.camera_reward_serial = 0
        self.raw_image_ts = None           # robot timestamp of raw_image
        self.camera_continuous = False
        self.camera_paused_until = None
        self.camera_idle_since = None
        self.camera_viewed_at = -math.inf   # last time a browser fetched the camera image

    def _on_image(self, client, image):
        captured_at = time.monotonic()
        captured_pose = self._navigation_pose() if client is self.client else None
        captured_head = getattr(getattr(client, 'head_angle', None), 'radians', None)
        captured_reference = self.pose_reference
        with self.lock:
            # Docking needs every image quickly: no face detection meanwhile.
            detector = self.vision if client is self.client and self.fw_dock is None else None
        if detector:
            detector.submit(image)
        self._gaze_image(client, image, captured_at)
        self._hands_image(client, image, captured_at)
        out = io.BytesIO()
        image.save(out, format='JPEG', quality=88)
        with self.lock:
            # Frames still in flight when the camera is switched off must not
            # resurrect a stale image (hardware 2026-11-12: 2 of 3 off cycles).
            if client is self.client and self.camera_enabled:
                self.image = out.getvalue()
                self.raw_image, self.raw_image_at = image, captured_at
                self.raw_image_pose = captured_pose
                self.raw_image_head = captured_head
                self.raw_image_reference = captured_reference
                # The image chunks carry no usable timestamp on this firmware: robot clock at arrival.
                self.raw_image_ts = getattr(client, 'last_image_timestamp', None) or getattr(self, 'robot_ts', None)

    def _firmware_details(self):
        from pycozmo.protocol_declaration import FIRMWARE_VERSION
        return describe_firmware(getattr(self.client, 'robot_fw_sig', None), FIRMWARE_VERSION)

    def diagnostics(self):
        """Small allowlisted report for sharing; never copy status or device IDs."""
        from datetime import datetime, timezone
        from ..software import runtime_software
        software = runtime_software()
        with self.lock:
            now, c = time.monotonic(), self.client
            age = max(0, now - self.state_at) if self.state_at is not None else None
            flags = getattr(c, 'robot_status', None)
            linked = bool(c and c.conn.state == c.conn.CONNECTED)
            phase = self.phase
            if phase == 'connected' and (not linked or age is not None and age >= self.TELEMETRY_TIMEOUT):
                phase = 'lost'
            return {'format': 'cozmo-rea.diagnostics', 'version': 1,
                    'generated_at': datetime.now(timezone.utc).isoformat(),
                    'software': software,
                    'connection': {'phase': phase, 'lifecycle': self.lifecycle,
                                   'link_connected': linked,
                                   'telemetry_age_s': round(age, 2) if age is not None else None,
                                   'telemetry_fresh': bool(phase == 'connected' and linked and age is not None and age < self.TELEMETRY_TIMEOUT),
                                   'robot_flags': flags if type(flags) is int and 0 <= flags <= 0xffffffff else None},
                    'firmware': self._firmware_details(),
                    'features': {'companion': self.brain.state, 'game': self.game.state,
                                 'program': self.program.state, 'navigation': self.navigation.state,
                                 'camera_enabled': self.camera_enabled,
                                 'external_resources_enabled': self.media.external_enabled},
                    'limitations': [_('Declared metadata, with no proof of authenticity or hardware compatibility.'),
                                    _('The package version and the fingerprints of six sources prove neither the full revision nor the code actually running.')]}

    def _camera_reward(self, kind, now):
        """Ephemeral UI event, never written to memory or sent to image processing."""
        self.camera_reward_serial += 1
        self.camera_reward = {'kind': kind, 'id': self.camera_reward_serial, 'until': now + 4}

    def _camera_effects_status(self, now):
        reward = self.camera_reward
        return {'shaken': bool(self._shake_priority(now) or now < self._shake_motion_until),
                'reward': ({'kind': reward['kind'], 'id': reward['id'],
                            'remaining_s': max(0, reward['until'] - now)}
                           if reward and now < reward['until'] and not self.motion.stop_latched else None)}

    def _face_boxes_status(self, now):
        """Reuse recognised detections, clipped to the image; freshness is capture age."""
        age = now - self.face_capture_at
        if not self.vision or not self.camera_enabled or not 0 <= age < 2:
            return []
        width, height = self.face_width, self.hand_image_height
        names = self.face_names or ([self.face_name] if len(self.faces) == 1 else [])
        boxes = []
        for (x, y, w, h), name in zip(self.faces, names):
            if not name:
                continue
            left, top = max(0., min(1., x / width)), max(0., min(1., y / height))
            right, bottom = max(left, min(1., (x + w) / width)), max(top, min(1., (y + h) / height))
            if right > left and bottom > top:
                boxes.append({'name': name, 'x': left, 'y': top, 'width': right - left,
                              'height': bottom - top, 'remaining_s': 2 - age})
        return boxes

    def _freeplay_runtime(self):
        # Read session state only. Polling status must never load a catalog or advance a policy.
        original = self.moteur is not None
        lease = self.motion.active
        bandit = self.brain.bandit
        return {
            'engine': 'original' if original else 'alive' if self.brain.alive else 'historical',
            'episodes': 'unsupported' if self.episodes_requested else 'off',
            'alive_requested': self.brain.alive,
            'bandit_active': not original and bandit is not None,
            'curiosity_active': not original and bandit is not None and bandit.curiosity is not None,
            'wheels': self.companion_wheels,
            'exploration': self.companion_explore,
            'external_resources_enabled': self.media.external_enabled,
            'animation_library_loaded': self._trigger_library is not None,
            'marker_catalog_loaded': getattr(self, '_marker_catalog', None) is not None,
            'motion_owner': lease.origin if lease is not None else None,
        }

    def status(self):
        with self.lock:
            c = self.client
            now = time.monotonic()
            if self.rest_return_error and (now >= self.rest_return_error_until
                                          or c is not None and c.robot_status & 0x1000):
                self.rest_return_error = None
            result = {'phase': self.phase, 'error': self.error, 'telemetry': None,
                      'navigation': self.navigation.snapshot(),
                      'lifecycle': self.lifecycle,
                      'lifecycle_variant': self.lifecycle_variant if self.lifecycle == 'waking' else None,
                      'life': self._life_status(),
                      'vie': dict(self.life_info) if self.life_info else None,
                      'besoins': self._needs_status(),
                      'voice_variant': self.voice_variant,
                      'voix': self._voice_status(),
                      'regard': dict(self.regard_status),
                      'mains': self._hands_status(now),
                      'volume_percent': self.volume_percent,
                      'game': {**self._game_snapshot(), 'name': (self.game_preparation['name'] if self.game_preparation else self.game_name),
                               'preparation': ({key: value for key, value in self.game_preparation.items()
                                                if key in ('name', 'state', 'message')} if self.game_preparation else None),
                               'light_error': self.game_light_error},
                      'apprentissage': self._learning_status(now),
                      'progress': self.progress.snapshot(),
                      'memory': self._cached_memory_snapshot(),
                      'rencontre': self._meeting_status(),
                      'program': self.program.snapshot(),
                      'firmware_details': self._firmware_details(),
                      'camera_effects': self._camera_effects_status(now),
                      'companion': {'enabled': self.brain.enabled, 'stopped': self.motion.stop_latched,
                                    'resume_blockers': self._companion_resume_blockers(now),
                                    'rest_return': {'active': self.home_purpose == 'rest' and bool(
                                        self.pending_home or self.docking or self.charger_search),
                                                    'error': self.rest_return_error},
                                    'pause_reason': self._companion_pause_reason(now),
                                    'paused': bool(not self.brain.enabled or self.enrolling or self.hand_enrollment
                                                   or self.colour_pending), 'state': self.brain.state,
                                    'mood': {name: round(value, 3) for name, value in self.humeurs.values().items()},
                                    'mood_cause': {name: self.humeurs.cause(name) for name in MOODS},
                                    'reason': self.brain.reason, 'low_battery_voltage': self.low_battery_voltage,
                                    'wheels': self.companion_wheels, 'orientation': self.companion_orientation,
                                    'redressement': {'phase': self.self_righting.phase,
                                                     'attempts': self.self_righting.attempts,
                                                     'active': self.self_righting.active,
                                                     'debug': self.self_righting.debug,
                                                     'still_for': (round(now - self.self_righting.still_since, 1)
                                                                   if self.self_righting.still_since is not None else None),
                                                     'blockers': (self._self_right_diagnosis(now)
                                                                  if self.self_right_back else [])},
                                    'reacting': now < self.companion_busy_until,
                                    'exploring': self.explore is not None, 'explore': self.companion_explore,
                                    'cube_game': self.cube_play.game if self.cube_play else None,
                                    'cube_watch': {'codes': dict(self.look_counts), 'recent': list(self.look_recent),
                                                   'looks': self.cube_looks, 'error': self.cube_look_error,
                                                   'seen_age_s': round(now - self.cube_seen['at'], 1) if self.cube_seen else None,
                                                   'distance_mm': round(self.cube_seen['distance']) if self.cube_seen else None},
                                    'charger_known': self._valid_home() is not None,
                                    'battery_low_voltage': self.brain.battery_low,
                                    'battery_critical_voltage': self.brain.battery_critical,
                                    'battery': self._battery_status(now)},
                      'fw_dock': {'active': self.fw_dock is not None, 'log': self.fw_dock_log[-25:]},
                      'link_gaps': self.link_gaps[-10:],
                      'events': self.event_journal.records(),
                      'motion': bool(self.motion_at and now - self.motion_at < 1.5),
                      'objects': [{'factory_id': ident, 'type': o['type'], 'type_value': o['type_value'],
                                   'rssi': o['rssi'], 'age_s': round(now-o['seen_at'], 1),
                                   'saved': ident in self.saved_cubes,
                                   'connected': any(cube['factory_id'] == ident for cube in self.cube_connections.values())}
                                  for ident, o in self.objects.items() if now-o['seen_at'] < 30],
                      'freeplay': {'runtime': self._freeplay_runtime(),
                                   'enabled': self.brain.alive, 'boredom': self.brain.freeplay.boredom,
                                   'mood': getattr(self._trigger_library, 'mood', 'default'),
                                   'frustration': self.brain.freeplay.frustration(self.humeurs.values()['confiance']),
                                   'top': self.brain.freeplay.top},
                      'escape': {'active': self.escape_lease is not None, 'help': self.escape.blocked,
                                 'attempts': sum(now - at < 60 for at in self.escape.attempts)},
                      'cube_states': self._cube_states(now),
                      'reactions': self.reactions.snapshot(),
                      'saved_cubes': {'state': self.saved_cubes_state, 'count': len(self.saved_cubes)},
                      'world': {name[-5:].lower(): self.world.where(name, now) for name in CUBES},
                      'cubes_multi': self._cubes_multi_snapshot(now),
                      'cubes': [{'object_id': object_id, **cube} for object_id, cube in self.cube_connections.items()]}
            result['cube_diagnostics'] = list(self.cube_diagnostics)
            result['charger_exit'] = dict(self.charger_exit_result, active=self.charger_exit is not None)
            result['charger_search'] = dict(self.charger_search_result, active=self.charger_search is not None)
            result['docking'] = dict(self.docking_result, active=self.docking is not None,
                                     home_known=self._valid_home() is not None)
            if self.phase == 'connected' and c:
                if c.conn.state != c.conn.CONNECTED or (self.state_at is not None and time.monotonic() - self.state_at > self.TELEMETRY_TIMEOUT):
                    result['phase'] = 'lost'
                    return result
                if self.state_at is not None:
                    pose = self._navigation_pose()
                    result['telemetry'] = {
                        'battery_voltage': c.battery_voltage,
                        'head_deg': math.degrees(c.head_angle.radians),
                        'lift_mm': c.lift_position.height.mm,
                        'left_mmps': c.left_wheel_speed.mmps,
                        'right_mmps': c.right_wheel_speed.mmps,
                        'x_mm': c.pose.position.x, 'y_mm': c.pose.position.y,
                        'heading_rad': pose.heading_rad if pose else None,
                        'origin_id': pose.origin_id if pose else None,
                        'pose_frame_id': pose.frame_id if pose else None,
                        'pose_reference': self.pose_reference if pose else None,
                        'status': c.robot_status,
                        'age_s': round(time.monotonic() - self.state_at, 1),
                        'accel_mmps2': self._accel(c),
                        'gyro': self._gyro(c),
                        # On the charger the voltage reflects the charger, not the battery.
                        'battery_percent': None if c.robot_status & 0x1000 else battery_percent(c.battery_voltage),
                        'charging': bool(c.robot_status & 0x2000),
                        'touch_raw': getattr(c, 'backpack_touch', None),
                        'cliff_raw': getattr(c, 'cliff_raw', None),
                        'pitch_rad': getattr(getattr(c, 'pose_pitch', None), 'radians', None),
                    }
                result['firmware'] = result['firmware_details']['version']
                # Keep browser subscriptions alive through a temporary wire pause.
                result['camera'] = self.camera_enabled or self.camera_paused_until is not None
                result['camera_paused'] = self.camera_paused_until is not None
                result['vision'] = {'enabled': self.vision is not None,
                                    'boxes': self._face_boxes_status(now),
                                    'faces': len(self.faces) if time.monotonic() - self.face_time < 2 else 0,
                                    'name': self.face_name if time.monotonic() - self.face_time < 2 else None,
                                    'autonomy': self.autonomy,
                                    'searching': self.searching,
                                    'search_reason': self.search_reason}
            return result
