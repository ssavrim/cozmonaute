"""Edge safety: safe turns, edge notes, cliff retreats, backing away.

Part of RobotSession; conventions in cozmonaute/session/__init__.py.
"""

import time
from ..edges import CliffRetreat, TableMemory
from .. import i18n
from ..i18n import _, N_


class EdgeSafetyMixin:
    """Edge safety: safe turns, edge notes, cliff retreats, backing away."""

    def _init_edge_safety_state(self):
        self.table = TableMemory()       # known edges and floor, for blind moves
        self.cliff_retreat = None        # CliffRetreat after the sensor saw a drop
        self.edge_note_at = 0.0          # last edge-safety event (rate limit)
        self.cliff_expressed = False
        self.edge_stuck = False          # a retreat could not clear the drop: wait for help
        self.edge_quiet_until = 0.0      # wheels still settling after a retreat
        self.edge_grace_until = 0.0      # held or just put down: the drop seen is the air, not an edge
        self.charger_void_noted = False

    # --- Table edges: blind moves only where they are safe -----------------
    def _turn_safe(self, now):
        """No known edge within reach of the body corners (edges are only known with a pose)."""
        pose = self._navigation_pose()
        return pose is None or self.table.can_turn(pose.x_mm, pose.y_mm, pose.origin_id, now)

    def _backup_room(self, limit_mm):
        pose = self._navigation_pose()
        if pose is None:
            return 0.0
        return self.table.backup_room(pose.x_mm, pose.y_mm, pose.heading_rad, pose.origin_id, limit_mm)

    def _edge_note(self, message, now, *, force=False):
        if force or now - self.edge_note_at >= 5.0:
            self.edge_note_at = now
            self._event(message)

    LIFT_EDGE_LEAD_S = 2.5            # the cliff bit can come this long before the lift bit
    PUT_DOWN_GRACE_S = 1.5            # after being put down, wheels settle on the table

    def _edge_guard_applies(self, flags):
        """Companion moves only; the charger approach, climb and exit handle the platform edge."""
        return (self.brain.enabled and self.lifecycle == 'awake' and not flags & (0x8 | 0x20 | 0x1000 | 0x2000)
                and self.docking is None and self.charger_exit is None and self.charger_search is None
                and self.fw_dock is None and not self.program.active and not self.game.active)

    def _halt_companion_motion(self, reason):
        self._end_goal('face_follow_until', 'stopped', 'motion_halted')
        self._end_goal('drive_deadline', 'stopped', 'motion_halted')
        self.face_follow_until = 0.0
        self._stop_explore(reason)
        self._stop_cube_search()
        self._stop_put_down()
        if self.cube_play is not None:
            self._stop_cube_play(reason)
        if self.navigation.active:
            self._stop_navigation('requested_stop')
        if self.searching:
            self._stop_search(reason)
        self.drive_deadline = 0
        self.search_wheels_active = False
        if self.client:
            self.motion.wheels('compagnon', self.client, 0, 0)

    def _edge_tick(self, now):
        c = self.client
        if c is None or self.phase != 'connected' or self.state_at is None or now - self.state_at > self.TELEMETRY_TIMEOUT:
            return
        if self.self_right_back or self.self_righting.active:
            return  # The inverted sensor sees air, not a usable table edge.
        flags = self._edge_flags(c)
        pose = self._navigation_pose()
        if pose is not None and not flags & (0x8 | 0x20):
            self.table.note_pose(pose.x_mm, pose.y_mm, pose.heading_rad, pose.origin_id)
        if flags & (0x8 | 0x20):
            # Lifted: the cliff sensor already saw "a drop" before the lift was reported, and sees
            # one again while being put down. None of that is a table edge.
            if now >= self.edge_grace_until:
                self.table.forget_edges_since(now - self.LIFT_EDGE_LEAD_S)
            self.edge_grace_until = now + self.PUT_DOWN_GRACE_S
        if self._near_charger(now):
            # Platform dips and contact flicker never create a retreat or a table edge.
            if self.charger_edge.void or self.cliff_retreat is not None:
                self.cliff_retreat = None
                self._halt_companion_motion(_('Real drop detected (raw sensor)') if self.charger_edge.void
                                            else _('Near the charger'))
                self.motion.halt(c)
            if self.charger_edge.void and not self.charger_void_noted:
                self.charger_void_noted = True
                self._edge_note(_('Real drop detected (raw sensor): I stop moving'), now, force=True)
            return
        # The charger platform edge looks like a drop while climbing on or off: not a table edge.
        if (flags & 0x4000 and pose is not None and not flags & (0x8 | 0x20 | 0x1000) and now >= self.edge_grace_until
                and self.charger_exit is None and self.docking is None and self.charger_search is None):
            self.table.note_edge(pose.x_mm, pose.y_mm, pose.heading_rad, pose.origin_id, now)
        if self.cliff_retreat is not None:
            self._cliff_retreat_tick(c, pose, flags, now)
            return
        if not flags & 0x4000 or flags & (0x8 | 0x20):
            self.edge_stuck = False
            self.cliff_expressed = False
        if not self._edge_guard_applies(flags) or now < self.edge_grace_until:
            return
        if flags & 0x4000:
            if self.explore is not None:
                return                     # exploration has its own edge reflex
            if (self.drive_deadline or now < self.face_follow_until or flags & 0x8000 or self.cube_play is not None
                    or self.cube_search is not None or self.navigation.active or self.searching):
                self._halt_companion_motion(_('Edge detected'))
            active = self.moteur.active if self.moteur is not None else None
            if flags & 0x40 and (active is None or active.kind != 'cliff'):
                if active is not None:
                    self.moteur.finish('interrupted_by_cliff_safety')
                c.cancel_anim()            # no lift or head swing with the front over a drop
            if pose is None or not self.companion_wheels or self.edge_stuck:
                if not self.companion_wheels and not self.cliff_expressed:
                    self.cliff_expressed = True
                    self._companion_react('cliff', c, now)
                self._edge_note(_('At the edge: I stop moving'), now)
                return
            self.cliff_retreat = CliffRetreat(pose.x_mm, pose.y_mm, pose.heading_rad, now,
                                              self._backup_room(CliffRetreat.BACKUP_MM))
            self._event(_('Edge detected: I back away'))
            self._run_retreat_commands(c, self.cliff_retreat.first(), now)
            return
        if pose is None or now < self.edge_quiet_until:
            return
        # Moves already under way: stop a blind one that leaves known floor or nears an edge.
        # Measured speeds: one tread starting before the other is neither a backup nor a turn yet.
        left, right = pose.left_mmps, pose.right_mmps
        if left < -5 and right < -5 and self._backup_room(15.0) < 10.0:
            message = _('Reversing stopped ({activity}): unknown floor behind', activity=self._moving_activity(now))
        elif left * right < -25 and not self._turn_safe(now):
            message = _('Turn stopped ({activity}): edge too close', activity=self._moving_activity(now))
        else:
            return
        self._halt_companion_motion(message)
        self._edge_note(message, now)

    def _moving_activity(self, now):
        for name, active in ((N_('exploration'), self.explore is not None), (N_('cube game'), self.cube_play is not None),
                             (N_('putting down'), self.put_down_run is not None), (N_('cube search'), self.cube_search is not None),
                             (N_('route'), self.navigation.active), (N_('face search'), self.searching),
                             (N_('face following'), now < self.face_follow_until)):
            if active:
                return i18n._(name)
        return _('reversing or turning')

    def _cliff_retreat_tick(self, c, pose, flags, now):
        run = self.cliff_retreat
        if (flags & (0x8 | 0x20 | 0x1000) or not self.brain.enabled or self.lifecycle != 'awake'
                or not self.companion_wheels or pose is None):
            self.cliff_retreat = None
            self.motion.wheels('securite', c, 0, 0)
            self.drive_deadline = 0
            return
        can_turn = self.table.can_turn(pose.x_mm, pose.y_mm, pose.origin_id, now)
        self._run_retreat_commands(c, run.step(pose.x_mm, pose.y_mm, pose.heading_rad, bool(flags & 0x4000),
                                               now, can_turn), now)

    def _run_retreat_commands(self, c, commands, now):
        for command in commands:
            kind = command[0]
            if kind == 'wheels':
                self.motion.wheels('securite', c, command[1], command[2])
                self.search_wheels_active = True
                self.drive_deadline = now + 0.6
            elif kind == 'stop':
                self.motion.wheels('securite', c, 0, 0)
                self.drive_deadline = 0
            # The planner can request expression before the pivot. Wait for done.
            elif kind == 'done':
                self.cliff_retreat = None
                self.drive_deadline = 0
                self.search_wheels_active = False
                self.edge_stuck = command[1] == 'stuck'
                self.edge_quiet_until = now + 0.8
                if not self.edge_stuck and not self.cliff_expressed:
                    self.cliff_expressed = True
                    self._companion_react('cliff', c, now)
                self._event({'safe': _('Away from the edge'), 'backed': _('Backed away from the edge (no room to turn)'),
                             'stuck': _('Still at the edge: I stop moving')}[command[1]])

    def _back_away(self, c, now):
        flags = self._edge_flags(c)
        if (not self.companion_wheels or flags & (0x8 | 0x20 | 0x1000 | 0x2000) or self.navigation.active
                or self.docking is not None or self.charger_search is not None):
            return
        # Blind (the cliff sensor looks forward): at most ~6 cm, onto floor already stood on.
        room = self._backup_room(60.0)
        if room < 20.0 or self.cliff_retreat is not None:
            return
        self._stop_search(_('Backing up'))
        self.motion.wheels('compagnon', c, -40.0, -40.0, deadline=self.motion.clock() + room / 40.0)
        self.search_wheels_active = True
        self.drive_deadline = now + room / 40.0
        return True

    FACE_TURN_MMPS = 22.0
    FACE_TURN_DEADBAND = .12           # fraction of the image width off-center

    def _follow_face_with_body(self, c, error, now):
        """Small in-place turns toward a face, while greeting or tracking it (not on the charger)."""
        flags = self._edge_flags(c)
        if (now >= self.face_follow_until or not self.brain.enabled or not self.companion_wheels
                or self._shake_priority(now)
                or self._hand_owns_motion()
                or flags & (0x8 | 0x20 | 0x1000 | 0x2000 | 0x4000) or self.explore is not None or self.searching
                or self.docking is not None or self.charger_search is not None or self.charger_exit is not None
                or self.navigation.active or self.cliff_retreat is not None or abs(error) <= self.FACE_TURN_DEADBAND
                or not self._turn_safe(now)):
            return
        # Face to the right of the image (error > 0): turn right (clockwise).
        sign = -1.0 if error > 0 else 1.0
        self.motion.wheels('compagnon', c, -self.FACE_TURN_MMPS * sign, self.FACE_TURN_MMPS * sign)
        self.search_wheels_active = True
        self.drive_deadline = time.monotonic() + .25
