"""The simulated robot's small physical world: a table, a charger, up to three cubes.

World frame: millimetres, x and y on the table surface, z up, angles in radians
counter-clockwise. The robot pose origin sits near the front of the body, between
the front wheels (see cozmonaute/edges.py: 22 mm of body in front, 56 mm behind).

Everything here is pure and advanced by ``World.step(dt)``; the network side
(simulateur.py) reads it to fill RobotState and applies the commands it receives.
Values are approximations chosen to match what Cozmonaute reads on the real robot,
not a model of its mechanics.
"""
import math
from dataclasses import dataclass

from ..reactions import BATTERY_CURVE

# Body and sensors.
WHEEL_BASE_MM = 47.7            # distance between the treads, for the differential drive
CLIFF_SENSOR_MM = 20.0          # front cliff sensor, ahead of the pose origin (edges.SENSOR_MM)
CENTER_OF_MASS_MM = -17.0       # behind the origin: the robot falls once it is over the edge
CAMERA_HEIGHT_MM = 40.0         # camera above the table, at the pose origin (as perception.py assumes)
GRAVITY_MMPS2 = 9810.0

HEAD_MIN_RAD = math.radians(-25.0)
HEAD_MAX_RAD = math.radians(44.5)
LIFT_MIN_MM = 32.0
LIFT_MAX_MM = 92.0
LIFT_ARM_MM = 66.0
LIFT_PIVOT_MM = 45.0
HEAD_SPEED_LIMIT = 10.0         # rad/s
LIFT_SPEED_LIMIT = 10.0         # rad/s of the lift arm
HEAD_TOLERANCE = math.radians(1.0)
LIFT_TOLERANCE_MM = 1.0

# Battery.
CHARGER_VOLTAGE = 4.6           # what the robot reads on its charger, whatever its charge
IDLE_DISCHARGE_PER_S = 1.0 / 5400.0      # a full battery lasts about 90 min at rest
WHEEL_DISCHARGE_PER_S = 1.0 / 1800.0     # and three times faster with the wheels at full speed
LOAD_SAG_V = 0.06               # voltage dip with the wheels at full speed
FULL_WHEEL_SPEED = 200.0        # mm/s

# Charger: described by the robot pose when docked (it backs on and faces away).
CHARGER_CONTACT_MM = 15.0       # contacts touch until the robot has driven this far out
CHARGER_CONTACT_SIDE_MM = 12.0
CHARGER_CONTACT_HEADING = math.radians(25.0)
CHARGER_PLATFORM_FRONT_MM = 25.0   # front edge of the platform, ahead of the docked pose
CHARGER_PLATFORM_BACK_MM = 90.0
CHARGER_PLATFORM_HALF_WIDTH_MM = 40.0
CHARGER_MARKER_BEHIND_MM = 24.2    # marker plane behind the docked pose (perception.MARKER_TO_DOCK_MM)
CHARGER_MARKER_HEIGHT_MM = 30.0
CHARGER_MARKER_MM = (27.0, 20.0)

CUBE_SIZE_MM = 44.0
CUBE_MARKER_MM = 25.0
CUBE_FAMILIES = {1: 'I', 2: 'J', 3: 'K'}
DEFAULT_CUBE_IDS = {1: 0x4A1C0001, 2: 0x4A1C0002, 3: 0x4A1C0003}

ORIENTATIONS = ('upright', 'upside_down', 'on_back', 'on_face', 'on_left', 'on_right')


def angle(value):
    return math.atan2(math.sin(value), math.cos(value))


def lift_angle(height_mm):
    """Lift arm angle (rad) for a lift height, as PyCozmo's LiftPosition converts it."""
    ratio = (min(max(height_mm, LIFT_MIN_MM), LIFT_MAX_MM) - LIFT_PIVOT_MM) / LIFT_ARM_MM
    return math.asin(max(-1.0, min(1.0, ratio)))


def lift_height(angle_rad):
    return math.sin(angle_rad) * LIFT_ARM_MM + LIFT_PIVOT_MM


def battery_voltage(charge):
    """Off-charger voltage for a charge between 0 and 1 (Cozmonaute's curve, inverted)."""
    percent = max(0.0, min(1.0, charge)) * 100.0
    for (v0, p0), (v1, p1) in zip(BATTERY_CURVE, BATTERY_CURVE[1:]):
        if p0 <= percent <= p1:
            return v0 + (v1 - v0) * (percent - p0) / ((p1 - p0) or 1)
    return BATTERY_CURVE[-1][0]


def battery_charge(voltage):
    """Inverse of battery_voltage."""
    points = BATTERY_CURVE
    if voltage <= points[0][0]:
        return 0.0
    for (v0, p0), (v1, p1) in zip(points, points[1:]):
        if v0 <= voltage <= v1:
            return (p0 + (p1 - p0) * (voltage - v0) / (v1 - v0)) / 100.0
    return 1.0


@dataclass
class Table:
    """Rectangular table top; beyond it the cliff sensor sees a drop."""
    x_min: float = -300.0
    x_max: float = 300.0
    y_min: float = -200.0
    y_max: float = 200.0

    def contains(self, x, y, margin=0.0):
        return (self.x_min + margin <= x <= self.x_max - margin
                and self.y_min + margin <= y <= self.y_max - margin)


@dataclass
class Charger:
    x: float = 0.0
    y: float = 0.0
    heading: float = 0.0          # heading of the docked robot (facing away from the charger)
    present: bool = True

    def local(self, x, y):
        """(along, side) of a point in the charger frame: along > 0 is out of the charger."""
        dx, dy = x - self.x, y - self.y
        c, s = math.cos(self.heading), math.sin(self.heading)
        return dx * c + dy * s, -dx * s + dy * c

    def on_platform(self, x, y):
        along, side = self.local(x, y)
        return (self.present and -CHARGER_PLATFORM_BACK_MM <= along <= CHARGER_PLATFORM_FRONT_MM
                and abs(side) <= CHARGER_PLATFORM_HALF_WIDTH_MM)


@dataclass
class Cube:
    number: int                   # 1, 2 or 3: Block_LIGHTCUBE1..3
    factory_id: int
    x: float = 150.0
    y: float = 0.0
    yaw: float = 0.0
    available: bool = True        # advertising over the radio (battery in, in range)
    up_axis: str = 'ZPositive'    # pycozmo UpAxis name of the face up
    battery_raw: int = 200
    on_table: bool = True         # False while lifted by a person (not drawn)
    lights: tuple = ()            # last CubeLights states received while selected
    accel_stream: bool = False

    @property
    def family(self):
        return CUBE_FAMILIES[self.number]


@dataclass
class Robot:
    x: float = 0.0
    y: float = 0.0
    heading: float = 0.0
    # Wheels: commanded and actual speeds (mm/s), acceleration toward the command (0: at once).
    left_cmd: float = 0.0
    right_cmd: float = 0.0
    left_accel: float = 0.0
    right_accel: float = 0.0
    left: float = 0.0
    right: float = 0.0
    # Turn in place at an angular speed, or toward an angle (TurnInPlace).
    turn_speed: float = 0.0
    turn_target: float = None
    # Head and lift.
    head: float = 0.0
    head_target: float = 0.0
    head_speed: float = HEAD_SPEED_LIMIT
    head_move: float = 0.0        # MoveHead speed, rad/s (0: hold or go to the target)
    lift_mm: float = LIFT_MIN_MM
    lift_target_mm: float = LIFT_MIN_MM
    lift_speed: float = LIFT_SPEED_LIMIT
    lift_move: float = 0.0
    # Body state, set by tests.
    picked_up: bool = False
    falling: bool = False
    orientation: str = 'upright'
    fell_off: bool = False        # drove off the table (falling, then lying on the floor)
    # Battery: charge 0..1; charging until this world time.
    charge: float = 0.8
    charging_until: float = None
    on_charger_since: float = None
    stop_on_cliff: bool = False
    cliff_stopped_at: float = None
    tap_until: float = 0.0        # a tap on the body shakes the IMU until then


class World:
    """Pure world state; ``step`` integrates it."""

    def __init__(self, table=None, charger=None, charge_duration=1800.0):
        self.time = 0.0
        self.table = table or Table()
        self.charger = charger or Charger()
        self.robot = Robot()
        self.cubes = {}
        self.charge_duration = float(charge_duration)
        self.cliff_events = []            # (time, did_stop) for the network side to report
        self.place_robot_on_charger()

    # --- Placement ----------------------------------------------------------

    def place_robot(self, x, y, heading=0.0):
        r = self.robot
        r.x, r.y, r.heading = float(x), float(y), angle(heading)
        self._stop_wheels()
        r.fell_off = False
        self._update_contacts()

    def place_robot_on_charger(self):
        c = self.charger
        self.place_robot(c.x, c.y, c.heading)

    def place_charger(self, x, y, heading=0.0, present=True):
        self.charger = Charger(float(x), float(y), angle(heading), bool(present))
        self._update_contacts()

    def add_cube(self, number, factory_id=None, x=150.0, y=0.0, yaw=0.0, available=True):
        if number not in CUBE_FAMILIES:
            raise ValueError('cube number must be 1, 2 or 3')
        cube = Cube(number, int(factory_id if factory_id is not None else DEFAULT_CUBE_IDS[number]),
                    float(x), float(y), float(yaw), bool(available))
        self.cubes[number] = cube
        return cube

    # --- Commands -----------------------------------------------------------

    def drive(self, left, right, left_accel=0.0, right_accel=0.0):
        r = self.robot
        r.left_cmd, r.right_cmd = float(left), float(right)
        r.left_accel, r.right_accel = max(0.0, float(left_accel)), max(0.0, float(right_accel))
        r.turn_speed, r.turn_target = 0.0, None

    def turn_at(self, speed_rad_s):
        r = self.robot
        r.turn_speed, r.turn_target = float(speed_rad_s), None
        r.left_cmd = r.right_cmd = 0.0

    def turn_to(self, target_rad, speed_rad_s):
        r = self.robot
        r.turn_target = angle(target_rad)
        r.turn_speed = abs(float(speed_rad_s)) or 2.0
        r.left_cmd = r.right_cmd = 0.0

    def stop_all(self):
        r = self.robot
        self._stop_wheels()
        r.head_move = r.lift_move = 0.0
        r.head_target, r.lift_target_mm = r.head, r.lift_mm

    def _stop_wheels(self):
        r = self.robot
        r.left_cmd = r.right_cmd = r.left = r.right = 0.0
        r.turn_speed, r.turn_target = 0.0, None

    def set_head(self, angle_rad, max_speed=HEAD_SPEED_LIMIT, duration=0.0):
        r = self.robot
        r.head_move = 0.0
        r.head_target = min(max(float(angle_rad), HEAD_MIN_RAD), HEAD_MAX_RAD)
        speed = abs(float(max_speed)) or HEAD_SPEED_LIMIT
        if duration and duration > 0:
            speed = abs(r.head_target - r.head) / duration
        r.head_speed = min(max(speed, 0.05), HEAD_SPEED_LIMIT)

    def move_head(self, speed_rad_s):
        self.robot.head_move = max(-HEAD_SPEED_LIMIT, min(HEAD_SPEED_LIMIT, float(speed_rad_s)))
        if not speed_rad_s:
            self.robot.head_target = self.robot.head

    def set_lift(self, height_mm, max_speed=LIFT_SPEED_LIMIT, duration=0.0):
        r = self.robot
        r.lift_move = 0.0
        r.lift_target_mm = min(max(float(height_mm), LIFT_MIN_MM), LIFT_MAX_MM)
        speed = abs(float(max_speed)) or LIFT_SPEED_LIMIT
        if duration and duration > 0:
            speed = abs(lift_angle(r.lift_target_mm) - lift_angle(r.lift_mm)) / duration
        r.lift_speed = min(max(speed, 0.05), LIFT_SPEED_LIMIT)

    def move_lift(self, speed_rad_s):
        self.robot.lift_move = max(-LIFT_SPEED_LIMIT, min(LIFT_SPEED_LIMIT, float(speed_rad_s)))
        if not speed_rad_s:
            self.robot.lift_target_mm = self.robot.lift_mm

    # --- Sensors ------------------------------------------------------------

    def cliff_sensor_xy(self):
        r = self.robot
        return (r.x + CLIFF_SENSOR_MM * math.cos(r.heading), r.y + CLIFF_SENSOR_MM * math.sin(r.heading))

    def cliff_detected(self):
        r = self.robot
        if r.picked_up or r.orientation != 'upright':
            return r.picked_up        # lifted, the sensor sees the air
        if r.fell_off:
            return False              # lying on the floor
        sx, sy = self.cliff_sensor_xy()
        if not self.table.contains(sx, sy):
            return True
        # On the charger platform, its front edge reads as a drop (about 22 mm).
        return self.charger.on_platform(r.x, r.y) and not self.charger.on_platform(sx, sy)

    def on_charger(self):
        r, c = self.robot, self.charger
        if not c.present or r.picked_up or r.orientation != 'upright' or r.fell_off:
            return False
        along, side = c.local(r.x, r.y)
        return (-5.0 <= along <= CHARGER_CONTACT_MM and abs(side) <= CHARGER_CONTACT_SIDE_MM
                and abs(angle(r.heading - c.heading)) <= CHARGER_CONTACT_HEADING)

    def charging(self):
        r = self.robot
        return self.on_charger() and r.charging_until is not None and self.time < r.charging_until

    def battery_voltage(self):
        r = self.robot
        if self.on_charger():
            return CHARGER_VOLTAGE
        load = min(1.0, (abs(r.left) + abs(r.right)) / (2 * FULL_WHEEL_SPEED))
        return battery_voltage(r.charge) - LOAD_SAG_V * load

    def wheels_moving(self):
        r = self.robot
        return abs(r.left) > 0.5 or abs(r.right) > 0.5

    def head_in_position(self):
        r = self.robot
        return not r.head_move and abs(r.head - r.head_target) <= HEAD_TOLERANCE

    def lift_in_position(self):
        r = self.robot
        return not r.lift_move and abs(r.lift_mm - r.lift_target_mm) <= LIFT_TOLERANCE_MM

    def body_gravity(self):
        """What the accelerometer reads in the body frame (x forward, y left, z up), mm/s².

        The axes follow Cozmonaute's reactions.orientation(): z up when upright,
        +y lying on the left side, +x nose down (on its face).
        """
        g = GRAVITY_MMPS2
        return {'upright': (0.0, 0.0, g), 'upside_down': (0.0, 0.0, -g), 'on_left': (0.0, g, 0.0),
                'on_right': (0.0, -g, 0.0), 'on_face': (g, 0.0, 0.0), 'on_back': (-g, 0.0, 0.0)}[self.robot.orientation]

    def pitch(self):
        return {'on_back': math.pi / 2, 'on_face': -math.pi / 2}.get(self.robot.orientation, 0.0)

    def imu(self):
        """(accel, gyro) in the head frame, as RobotState reports them."""
        r = self.robot
        bx, by, bz = self.body_gravity()
        yaw_rate = 0.0 if r.picked_up else (r.right - r.left) / WHEEL_BASE_MM
        if r.falling:
            bx, by, bz = bx * 0.1, by * 0.1, bz * 0.1     # free fall: almost no specific force
        if self.time < r.tap_until:
            # A jolt: well above the tap thresholds of PyCozmo and Cozmonaute.
            bz += 1500.0
            yaw_rate += 0.25
        h = r.head
        c, s = math.cos(h), math.sin(h)
        accel = (bx * c + bz * s, by, -bx * s + bz * c)
        gyro = (yaw_rate * s, 0.0, yaw_rate * c)
        return accel, gyro

    # --- Integration --------------------------------------------------------

    def step(self, dt):
        """Advance the world by ``dt`` seconds (sub-stepped)."""
        while dt > 1e-9:
            h = min(dt, 0.005)
            self._step(h)
            dt -= h

    def _step(self, dt):
        r = self.robot
        self.time += dt
        # Wheels toward their command.
        for side in ('left', 'right'):
            target, accel, current = getattr(r, side + '_cmd'), getattr(r, side + '_accel'), getattr(r, side)
            if accel <= 0:
                current = target
            else:
                delta = target - current
                current += max(-accel * dt, min(accel * dt, delta))
            setattr(r, side, current)
        if r.turn_target is not None or r.turn_speed:
            omega = r.turn_speed
            if r.turn_target is not None:
                error = angle(r.turn_target - r.heading)
                if abs(error) < 0.01:
                    r.turn_target, r.turn_speed, omega = None, 0.0, 0.0
                else:
                    omega = math.copysign(min(abs(r.turn_speed), abs(error) / dt), error)
            r.left, r.right = -omega * WHEEL_BASE_MM / 2, omega * WHEEL_BASE_MM / 2
        # Body motion: none while lifted, lying down or fallen.
        if not r.picked_up and r.orientation == 'upright' and not r.fell_off:
            if r.stop_on_cliff and self.cliff_detected() and (r.left + r.right) > 0:
                self._cliff_stop()
            v = (r.left + r.right) / 2
            omega = (r.right - r.left) / WHEEL_BASE_MM
            r.heading = angle(r.heading + omega * dt)
            r.x += v * math.cos(r.heading) * dt
            r.y += v * math.sin(r.heading) * dt
            if r.stop_on_cliff and self.cliff_detected() and (r.left + r.right) > 0:
                self._cliff_stop()
            cx = r.x + CENTER_OF_MASS_MM * math.cos(r.heading)
            cy = r.y + CENTER_OF_MASS_MM * math.sin(r.heading)
            if not self.table.contains(cx, cy):
                r.fell_off = True
                self._stop_wheels()
        # Head and lift.
        if r.head_move:
            r.head = min(max(r.head + r.head_move * dt, HEAD_MIN_RAD), HEAD_MAX_RAD)
            r.head_target = r.head
        else:
            delta = r.head_target - r.head
            r.head += max(-r.head_speed * dt, min(r.head_speed * dt, delta))
        current = lift_angle(r.lift_mm)
        if r.lift_move:
            r.lift_mm = lift_height(min(max(current + r.lift_move * dt, lift_angle(LIFT_MIN_MM)),
                                        lift_angle(LIFT_MAX_MM)))
            r.lift_target_mm = r.lift_mm
        else:
            delta = lift_angle(r.lift_target_mm) - current
            r.lift_mm = lift_height(current + max(-r.lift_speed * dt, min(r.lift_speed * dt, delta)))
        # Battery.
        self._update_contacts()
        if self.charging():
            r.charge = min(1.0, r.charge + dt / max(self.charge_duration, 1e-3))
        elif not self.on_charger():
            load = min(1.0, (abs(r.left) + abs(r.right)) / (2 * FULL_WHEEL_SPEED))
            r.charge = max(0.0, r.charge - dt * (IDLE_DISCHARGE_PER_S + WHEEL_DISCHARGE_PER_S * load))

    def _cliff_stop(self):
        r = self.robot
        self._stop_wheels()
        r.cliff_stopped_at = self.time
        self.cliff_events.append((self.time, True))

    def _update_contacts(self):
        r = self.robot
        if self.on_charger():
            if r.on_charger_since is None:
                r.on_charger_since = self.time
                r.charging_until = self.time + self.charge_duration if r.charge < 0.999 else self.time
        else:
            r.on_charger_since = None
            r.charging_until = None
