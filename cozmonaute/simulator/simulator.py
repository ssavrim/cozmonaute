"""A simulated Cozmo that PyCozmo, and so Cozmonaute, connects to like a real robot.

``SimulatedCozmo`` listens on (host, 5551) and plays the robot's side of a PyCozmo
session: connection handshake, firmware signature and body information, NV reads,
then RobotState about every 33 ms after SyncTime, cube advertisements and radio
events, camera images, animation progress. Commands move the world of world.py;
every command received is kept in a log that tests can read back.

Several simulators can run at once on different loopback addresses (127.0.0.2,
127.0.0.3...): PyCozmo always uses port 5551.
"""
import json
import math
import struct
import threading
import time
from collections import Counter, deque
from dataclasses import dataclass, field

from pycozmo import protocol_encoder as pe

from . import render
from . import world as world_module
from .transport import ROBOT_PORT, RobotTransport

FIRMWARE_VERSION = 2381
DEFAULT_SERIAL = 0x51C0DE00
STATE_PERIOD = 0.033            # RobotState about 30 times a second
ADVERTISE_PERIOD = 1.0          # ObjectAvailable of each cube not connected
POWER_PERIOD = 10.0             # ObjectPowerLevel of each connected cube
ACCEL_PERIOD = 0.03             # ObjectAccel when streamed
CAMERA_FPS = 15.0
CHUNK_BYTES = 1000
ANIM_FRAME = 1.0 / 30.0
# In front of the charger (docked at the origin, facing +x), within the default table.
DEFAULT_CUBE_POSES = {1: (180.0, -70.0), 2: (230.0, 50.0), 3: (265.0, -20.0)}

# Status flags (pycozmo.robot.RobotStatusFlag).
IS_MOVING, IS_PICKED_UP, IS_FALLING, IS_ANIMATING = 0x1, 0x8, 0x20, 0x40
LIFT_IN_POS, HEAD_IN_POS = 0x100, 0x200
IS_ON_CHARGER, IS_CHARGING, CLIFF_DETECTED, ARE_WHEELS_MOVING = 0x1000, 0x2000, 0x4000, 0x8000

# Packets of the animation stream, also kept in the bounded command log.
ANIMATION_PACKETS = {'OutputAudio', 'OutputSilence', 'DisplayImage', 'AnimHead', 'AnimLift', 'AnimBody',
                     'AnimBackpackLights', 'AnimEvent', 'RecordHeading', 'TurnToRecordedHeading'}
AUDIO_PACKETS = {'OutputAudio', 'OutputSilence'}

# Camera intrinsics reported in the NV camera calibration (14 floats): fx, fy, cx, cy, skew,
# rows, columns, then distortion coefficients (none).
CAMERA_CALIBRATION = (render.FX, render.FY, render.CX, render.CY, 0.0, 240.0, 320.0) + (0.0,) * 7
CAMERA_TAG = 0x80000001
SAVED_CUBES_TAG = 0x197000

# The 2381 message schemas: the simulator speaks them through PyCozmo's own encoder.
SIGNATURE = {'version': FIRMWARE_VERSION, 'time': 1500000000, 'date': 'simulateur Cozmonaute',
             'build': 'SIMULATOR',
             'messageEngineToRobotHash': '9e4a965ace4e09d86997b87ba14235d5',
             'messageRobotToEngineHash': 'a259247f16231db440957215baba12ab'}


@dataclass(frozen=True)
class Command:
    """One packet received from the client."""
    at: float                 # time.monotonic() at reception
    sim_time: float           # world time at reception
    name: str                 # packet class name, e.g. 'DriveWheels'
    fields: dict = field(default_factory=dict)


def packet_fields(pkt):
    """Readable fields of a PyCozmo packet (enums by name, long payloads by length)."""
    result = {}
    for cls in type(pkt).__mro__:
        for slot in getattr(cls, '__slots__', ()):
            if not slot.startswith('_') or slot in ('_type', '_id'):
                continue
            name = slot[1:]
            if name in result or name in ('seq', 'ack'):
                continue
            try:
                value = getattr(pkt, name)
            except AttributeError:
                continue
            if hasattr(value, 'name') and hasattr(value, 'value'):
                value = value.name
            elif isinstance(value, (bytes, bytearray)) or (isinstance(value, (tuple, list)) and len(value) > 16):
                value = '<{} bytes>'.format(len(value))
            elif isinstance(value, (tuple, list)):
                value = tuple(packet_fields(v) if hasattr(v, '__slots__') else v for v in value)
            result[name] = value
    return result


class SimulatedCozmo:
    """Robot peer for PyCozmo over UDP, with a scenario API for tests.

    ``realtime=True`` (default): the world advances with the clock in the server
    thread. ``realtime=False``: it only advances through ``advance(seconds)``; the
    network keeps running.
    """

    def __init__(self, host='127.0.0.1', port=ROBOT_PORT, serial=DEFAULT_SERIAL, head_serial=None,
                 realtime=True, world=None, cubes=(1, 2, 3), markers=None, cube_slots=3, saved_cubes=(),
                 camera_fps=CAMERA_FPS, body_hw_version=5, body_color=pe.BodyColor.WHITE_v15, log_size=20000):
        self.host, self.port = host, int(port)
        self.serial = int(serial)
        self.head_serial = int(head_serial if head_serial is not None else serial ^ 0x5A5A0000)
        self.realtime = bool(realtime)
        self.world = world or world_module.World()
        if world is None:
            for number in cubes:
                x, y = DEFAULT_CUBE_POSES[number]
                self.world.add_cube(number, x=x, y=y)
        # False: no markers at all; None: look for a library; a path: that library.
        self.templates = None if markers is False else render.MarkerTemplates.load(markers)
        self.cube_slots = max(1, min(3, int(cube_slots)))
        self.saved_cubes = tuple(int(f) for f in saved_cubes)
        self.camera_fps = float(camera_fps)
        self.body_hw_version, self.body_color = int(body_hw_version), body_color
        self.lock = threading.RLock()
        self.log = deque(maxlen=log_size)
        self.counts = Counter()
        self.transport = None
        self._thread = None
        self._stop = threading.Event()
        self._events = threading.Condition(self.lock)
        self.sessions = 0
        self.disconnections = []        # (time.monotonic(), reason)
        self._reset_session()

    # --- Life cycle ---------------------------------------------------------

    @property
    def address(self):
        return self.host, self.port

    @property
    def markers_available(self):
        """Whether cube and charger markers are drawn in the camera images."""
        return self.templates is not None

    @property
    def connected(self):
        return bool(self.transport and self.transport.connected)

    def start(self):
        """Bind the UDP socket (OSError if not permitted) and serve in a background thread."""
        if self._thread is not None:
            return self
        self.transport = RobotTransport(self.host, self.port, on_connect=self._on_connect,
                                        on_packet=self._on_packet, on_disconnect=self._on_disconnect)
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name='SimulatedCozmo', daemon=True)
        self._thread.start()
        return self

    def stop(self):
        thread = self._thread
        if thread is None:
            return
        self._stop.set()
        thread.join(timeout=5)
        self._thread = None
        self.transport.close()

    def __enter__(self):
        return self.start()

    def __exit__(self, *_):
        self.stop()

    def _reset_session(self):
        self.enabled = False
        self.body_sent = False
        self.synced = False
        self.sync_time = 0.0
        self.sync_timestamp = 0
        self.origin = (0, 1)                       # (pose_frame_id, pose_origin_id)
        self.odometry = (0.0, 0.0, 0.0, 0.0, 0.0, 0.0)   # world (x, y, h) at SetOrigin -> odometry (x, y, h)
        self.anim_state = False
        self.anim_frames = deque()
        self.anim_current = None
        self.anim_next = 0.0
        self.animating = None
        self.anim_bytes_played = 0
        self.audio_frames_played = 0
        self.camera_mode = pe.ImageSendMode.Off
        self.camera_color = False
        self.camera_resolution = pe.ImageResolution.QVGA
        self.camera_next = 0.0
        self.image_id = 0
        self.images_sent = 0
        self.last_image = None                     # latest rendered camera view (PIL, grayscale)
        self.connected_cubes = {}                  # object_id -> cube number
        self.selected_object = None
        self.volume = None
        self.face_image = None
        self.face_images = 0
        self.next_state = self.next_advertise = self.next_power = self.next_accel = 0.0
        self.last_state_sent = None

    # --- Server thread ------------------------------------------------------

    def _run(self):
        last = time.monotonic()
        while not self._stop.is_set():
            now = time.monotonic()
            with self.lock:
                deadlines = [self.next_state] if self.synced else []
                if self._camera_streaming():
                    deadlines.append(self.camera_next)
            wait = min([0.005] + [d - now for d in deadlines])
            self.transport.poll(max(0.0, wait))
            now = time.monotonic()
            with self.lock:
                if self.realtime:
                    self.world.step(min(now - last, 0.25))
                last = now
                try:
                    self._periodic()
                except Exception:
                    # Keep serving: a scenario mistake must not take the robot down.
                    self.counts['internal_errors'] += 1
            self.transport.flush()

    def _send(self, pkt):
        if self.transport is not None:
            self.transport.send(pkt)

    def _timestamp(self):
        return int(max(0.0, self.world.time - self.sync_time) * 1000 + self.sync_timestamp) & 0xFFFFFFFF

    # --- Connection ---------------------------------------------------------

    def _on_connect(self):
        with self.lock:
            self._reset_session()
            self.sessions += 1
            # The robot introduces itself; PyCozmo answers with Enable.
            self._send(pe.HardwareInfo(serial_number_head=self.head_serial, hw_version=0x105))
            self._send(pe.FirmwareSignature(robot_id=self.head_serial & 0xFFFF,
                                            signature=json.dumps(SIGNATURE, separators=(',', ':'))))
            self._log('Connect', {})
            self._events.notify_all()

    def _on_disconnect(self, reason):
        with self.lock:
            self.disconnections.append((time.monotonic(), reason))
            self._log('Disconnect', {'reason': reason})
            # Like the robot, stop moving when the engine goes away.
            self.world.stop_all()
            self.world.robot.stop_on_cliff = False
            for number in self.connected_cubes.values():
                self.world.cubes[number].accel_stream = False
            self._reset_session()
            self._events.notify_all()

    def _log(self, name, fields):
        self.log.append(Command(time.monotonic(), self.world.time, name, fields))
        self.counts[name] += 1

    # --- Commands -----------------------------------------------------------

    def _on_packet(self, pkt):
        name = type(pkt).__name__
        with self.lock:
            self._log(name, packet_fields(pkt))
            if name in ANIMATION_PACKETS:
                self._queue_animation(name, pkt)
                self._events.notify_all()
                return
            handler = getattr(self, '_cmd_' + name, None)
            if handler is not None:
                handler(pkt)
            self._events.notify_all()

    def _cmd_Enable(self, pkt):
        self.enabled = True
        if not self.body_sent:
            self.body_sent = True
            self._send(pe.BodyInfo(serial_number=self.serial, body_hw_version=self.body_hw_version,
                                   body_color=self.body_color))

    def _cmd_SyncTime(self, pkt):
        self.synced = True
        self.sync_time, self.sync_timestamp = self.world.time, int(pkt.timestamp)
        self.next_state = self.next_advertise = self.next_power = self.next_accel = time.monotonic()

    def _cmd_SetOrigin(self, pkt):
        r = self.world.robot
        self.origin = (int(pkt.pose_frame_id), int(pkt.pose_origin_id))
        self.odometry = (r.x, r.y, r.heading, float(pkt.pose_x), float(pkt.pose_y), float(pkt.pose_angle_rad))

    def _cmd_NvStorageOp(self, pkt):
        tag = pkt.tag.value
        if pkt.op != pe.NvOperation.NVOP_READ:
            self._send(pe.NvStorageOpResult(tag=tag, length=0, op=pkt.op.value, result=pe.NvResult.NV_BAD_ARGS.value))
            return
        if tag == CAMERA_TAG:
            data = struct.pack('<14f', *CAMERA_CALIBRATION)
        elif tag == SAVED_CUBES_TAG:
            ids = list(self.saved_cubes[:3]) + [0] * (3 - len(self.saved_cubes[:3]))
            payload = struct.pack('<3I', *ids)
            entry = b'OMZC' + struct.pack('<IIH', 0, len(payload), 0) + b'\x00\x00' + payload
            size = max(16, min(int(pkt.length) or len(entry), 4096))
            data = (entry + b'\xff' * size)[:size]
        else:
            self._send(pe.NvStorageOpResult(tag=tag, length=0, op=0, result=pe.NvResult.NV_NOT_FOUND.value))
            return
        self._send(pe.NvStorageOpResult(tag=tag, length=len(data), op=0, result=pe.NvResult.NV_OKAY.value,
                                        data=data))

    def _cmd_DriveWheels(self, pkt):
        self.world.drive(pkt.lwheel_speed_mmps, pkt.rwheel_speed_mmps, pkt.lwheel_accel_mmps2, pkt.rwheel_accel_mmps2)

    def _cmd_DriveArc(self, pkt):
        # Radius 0 turns in place (speed in rad/s), 0x7fff drives straight, any other radius drives an arc
        # (positive to the left).
        if pkt.radius_mm == 0:
            self.world.turn_at(pkt.speed)
        elif pkt.radius_mm == 0x7fff:
            self.world.drive(pkt.speed, pkt.speed, pkt.accel, pkt.accel)
        else:
            half = pkt.speed * world_module.WHEEL_BASE_MM / (2 * pkt.radius_mm)
            self.world.drive(pkt.speed - half, pkt.speed + half, pkt.accel, pkt.accel)

    def _cmd_TurnInPlaceAtAngularSpeed(self, pkt):
        self.world.turn_at(pkt.speed_rad_per_sec)

    def _cmd_TurnInPlace(self, pkt):
        r = self.world.robot
        if pkt.is_absolute:
            target = pkt.angle_rad - self.odometry[5] + self.odometry[2]
        else:
            target = r.heading + pkt.angle_rad
        self.world.turn_to(target, pkt.speed_rad_per_sec or 2.0)

    def _cmd_StopAllMotors(self, pkt):
        self.world.stop_all()

    def _cmd_SetHeadAngle(self, pkt):
        self.world.set_head(pkt.angle_rad, pkt.max_speed_rad_per_sec, pkt.duration_sec)

    def _cmd_MoveHead(self, pkt):
        self.world.move_head(pkt.speed_rad_per_sec)

    def _cmd_SetLiftHeight(self, pkt):
        self.world.set_lift(pkt.height_mm, pkt.max_speed_rad_per_sec, pkt.duration_sec)

    def _cmd_MoveLift(self, pkt):
        self.world.move_lift(pkt.speed_rad_per_sec)

    def _cmd_EnableStopOnCliff(self, pkt):
        self.world.robot.stop_on_cliff = bool(pkt.enable)

    def _cmd_EnableCamera(self, pkt):
        self.camera_mode = pkt.image_send_mode
        self.camera_resolution = pkt.image_resolution
        self.camera_next = time.monotonic()

    def _cmd_EnableColorImages(self, pkt):
        self.camera_color = bool(pkt.enable)

    def _cmd_SetRobotVolume(self, pkt):
        self.volume = int(pkt.level)

    def _cmd_EnableAnimationState(self, pkt):
        self.anim_state = True

    def _cmd_StartAnimation(self, pkt):
        self._queue_animation('StartAnimation', pkt)

    def _cmd_EndAnimation(self, pkt):
        self._queue_animation('EndAnimation', pkt)

    def _cmd_SetPropSlot(self, pkt):
        object_id = pkt.slot
        if object_id not in (0, 1, 2):
            return
        if pkt.factory_id == 0:
            self._disconnect_cube(object_id)
            return
        cube = next((c for c in self.world.cubes.values() if c.factory_id == pkt.factory_id), None)
        if cube is None or not cube.available:
            return        # nothing answers: the engine times out, as with a cube out of range
        # A reduced capacity is only a fault-injection option; it never remaps slots.
        if object_id not in self.connected_cubes and len(self.connected_cubes) >= self.cube_slots:
            return
        for previous_slot, number in list(self.connected_cubes.items()):
            if number == cube.number and previous_slot != object_id:
                self._disconnect_cube(previous_slot)
        if self.connected_cubes.get(object_id) not in (None, cube.number):
            self._disconnect_cube(object_id)
        self.connected_cubes[object_id] = cube.number
        self._send(pe.ObjectConnectionState(object_id=object_id, factory_id=cube.factory_id,
                                            object_type=cube.number, connected=True))
        self._send(pe.ObjectPowerLevel(object_id=object_id, missed_packets=0, battery_level=cube.battery_raw))

    def _disconnect_cube(self, object_id):
        number = self.connected_cubes.pop(object_id, None)
        if number is None:
            return
        cube = self.world.cubes[number]
        cube.accel_stream = False
        self._send(pe.ObjectConnectionState(object_id=object_id, factory_id=cube.factory_id,
                                            object_type=cube.number, connected=False))

    def _cmd_StreamObjectAccel(self, pkt):
        number = self.connected_cubes.get(int(pkt.object_id))
        if number is not None:
            self.world.cubes[number].accel_stream = bool(pkt.enable)

    def _cmd_CubeId(self, pkt):
        self.selected_object = int(pkt.object_id)

    def _cmd_CubeLights(self, pkt):
        number = self.connected_cubes.get(self.selected_object)
        if number is not None:
            self.world.cubes[number].lights = tuple(packet_fields(state) for state in pkt.states)

    def _cmd_CheckLiftLoad(self, pkt):
        self._send(pe.LiftLoad(has_load=False))

    def _cmd_DockWithObject(self, pkt):
        # Not simulated: the robot's own docking reports a failure.
        self._send(pe.PickAndPlaceResult(timestamp=self._timestamp(), did_succeed=False, result=0, block_status=0))

    # --- Animation stream ---------------------------------------------------

    def _queue_animation(self, name, pkt):
        """Frames start with their audio packet; the robot plays one every 1/30 s."""
        size = len(pkt) + 1
        if name in AUDIO_PACKETS or self.anim_current is None:
            self.anim_current = []
            self.anim_frames.append(self.anim_current)
        self.anim_current.append((name, pkt, size))
        if name == 'DisplayImage':
            self.face_image = bytes(pkt.image)
            self.face_images += 1

    def _play_animation(self):
        now = time.monotonic()
        if not self.anim_frames:
            self.anim_next = now
            return
        if self.anim_next > now:
            return
        self.anim_next = max(self.anim_next + ANIM_FRAME, now - ANIM_FRAME)
        frame = self.anim_frames.popleft()
        if frame is self.anim_current:
            self.anim_current = None
        if any(name in AUDIO_PACKETS for name, _, _ in frame):
            self.audio_frames_played += 1
        for name, pkt, size in frame:
            self.anim_bytes_played += size
            if name == 'AnimHead':
                self.world.set_head(math.radians(pkt.angle_deg), duration=max(pkt.duration_ms, 1) / 1000)
            elif name == 'AnimLift':
                self.world.set_lift(pkt.height_mm, duration=max(pkt.duration_ms, 1) / 1000)
            elif name == 'StartAnimation':
                self.animating = int(pkt.anim_id)
                self._send(pe.AnimationStarted(anim_id=pkt.anim_id))
            elif name == 'EndAnimation':
                if self.animating is not None:
                    self._send(pe.AnimationEnded(anim_id=self.animating))
                self.animating = None
            elif name == 'AnimEvent':
                self._send(pe.AnimationEvent(timestamp=self._timestamp(), anim_id=self.animating or 0,
                                             event_id=pkt.event_id.value))

    # --- Periodic messages --------------------------------------------------

    def _camera_streaming(self):
        return self.synced and self.camera_mode != pe.ImageSendMode.Off

    def _periodic(self):
        if not self.connected:
            return
        w = self.world
        self._play_animation()
        while w.cliff_events:
            _, stopped = w.cliff_events.pop(0)
            self._send(pe.CliffEvent(timestamp=self._timestamp(), detected_flags=1, did_stop_for_cliff=stopped))
            self._send(pe.RobotStopped())
        if not self.synced:
            return
        # Messages follow the wall clock (telemetry keeps flowing when the world is
        # advanced by hand); their content follows the world.
        now = time.monotonic()
        if now >= self.next_state:
            self.next_state = max(self.next_state + STATE_PERIOD, now - STATE_PERIOD)
            self._send(self.robot_state())
            if self.anim_state:
                self._send(pe.AnimationState(timestamp=self._timestamp(), num_anim_bytes_played=self.anim_bytes_played,
                                             num_audio_frames_played=self.audio_frames_played,
                                             enabled_anim_tracks=0xFF, tag=self.animating or 0))
        if now >= self.next_advertise:
            self.next_advertise = now + ADVERTISE_PERIOD
            connected = set(self.connected_cubes.values())
            for cube in w.cubes.values():
                if cube.available and cube.number not in connected:
                    self._send(pe.ObjectAvailable(factory_id=cube.factory_id, object_type=cube.number, rssi=-50))
        if now >= self.next_power:
            self.next_power = now + POWER_PERIOD
            for object_id, number in self.connected_cubes.items():
                self._send(pe.ObjectPowerLevel(object_id=object_id, missed_packets=0,
                                               battery_level=w.cubes[number].battery_raw))
        if now >= self.next_accel:
            self.next_accel = max(self.next_accel + ACCEL_PERIOD, now - ACCEL_PERIOD)
            for object_id, number in self.connected_cubes.items():
                cube = w.cubes[number]
                if cube.accel_stream:
                    x, y, z = _axis_gravity(cube.up_axis)
                    self._send(pe.ObjectAccel(timestamp=self._timestamp(), object_id=object_id,
                                              accel_x=x, accel_y=y, accel_z=z))
        if self._camera_streaming() and now >= self.camera_next:
            self.camera_next = max(self.camera_next + 1.0 / self.camera_fps, now - 1.0 / self.camera_fps)
            self._send_image()
            if self.camera_mode == pe.ImageSendMode.SingleShot:
                self.camera_mode = pe.ImageSendMode.Off

    def odometry_pose(self):
        """(x, y, heading) the robot reports: the world pose in the frame set by SetOrigin."""
        r = self.world.robot
        wx, wy, wh, ox, oy, oh = self.odometry
        turn = oh - wh
        c, s = math.cos(turn), math.sin(turn)
        dx, dy = r.x - wx, r.y - wy
        return ox + c * dx - s * dy, oy + s * dx + c * dy, world_module.angle(r.heading + turn)

    def status_flags(self):
        w, r = self.world, self.world.robot
        flags = 0
        if w.wheels_moving():
            flags |= ARE_WHEELS_MOVING | IS_MOVING
        if not w.head_in_position() or not w.lift_in_position():
            flags |= IS_MOVING
        flags |= HEAD_IN_POS if w.head_in_position() else 0
        flags |= LIFT_IN_POS if w.lift_in_position() else 0
        flags |= IS_PICKED_UP if r.picked_up else 0
        flags |= IS_FALLING if r.falling else 0
        # Between StartAnimation and EndAnimation only: the face stream alone does not count.
        flags |= IS_ANIMATING if self.animating is not None else 0
        flags |= IS_ON_CHARGER if w.on_charger() else 0
        flags |= IS_CHARGING if w.charging() else 0
        flags |= CLIFF_DETECTED if w.cliff_detected() else 0
        return flags

    def robot_state(self):
        w, r = self.world, self.world.robot
        x, y, heading = self.odometry_pose()
        accel, gyro = w.imu()
        # Match the measured platform dip, distinct from a sustained table void.
        sx, sy = w.cliff_sensor_xy()
        cliff = (0 if not w.table.contains(sx, sy) or r.picked_up
                 else 160 if w.cliff_detected() else 920)
        moving = not r.picked_up and r.orientation == 'upright' and not r.fell_off
        state = pe.RobotState(
            timestamp=self._timestamp(), pose_frame_id=self.origin[0], pose_origin_id=self.origin[1],
            pose_x=x, pose_y=y, pose_z=0.0, pose_angle_rad=heading, pose_pitch_rad=w.pitch(),
            lwheel_speed_mmps=r.left if moving else 0.0, rwheel_speed_mmps=r.right if moving else 0.0,
            head_angle_rad=r.head, lift_height_rad=world_module.lift_angle(r.lift_mm),
            accel_x=accel[0], accel_y=accel[1], accel_z=accel[2], gyro_x=gyro[0], gyro_y=gyro[1], gyro_z=gyro[2],
            battery_voltage=w.battery_voltage(), status=self.status_flags(), cliff_data_raw=(cliff,) * 4,
            backpack_touch_sensor_raw=0, curr_path_segment=0)
        self.last_state_sent = state
        return state

    def _send_image(self):
        image = render.render(self.world, self.templates)
        if self.camera_color:
            data, encoding = render.encode_jpeg(image, True), pe.ImageEncoding.JPEGColor
        else:
            data, encoding = render.encode_minigray(image), pe.ImageEncoding.JPEGMinimizedGray
        chunks = [data[i:i + CHUNK_BYTES] for i in range(0, len(data), CHUNK_BYTES)]
        self.image_id = (self.image_id + 1) & 0xFFFFFFFF
        stamp = self._timestamp()
        for index, chunk in enumerate(chunks):
            self._send(pe.ImageChunk(frame_timestamp=stamp, image_id=self.image_id, chunk_debug=0,
                                     image_encoding=encoding.value, image_resolution=pe.ImageResolution.QVGA.value,
                                     image_chunk_count=len(chunks), chunk_id=index, status=0, data=chunk))
        self.images_sent += 1
        self.last_image = image

    # --- Scenario API (thread safe) ----------------------------------------

    def advance(self, seconds):
        """Move simulated time forward at once (both modes): motion, head and lift, battery, charge."""
        with self.lock:
            self.world.step(float(seconds))
            if self.connected:
                self._periodic()

    def place_robot(self, x, y, heading=0.0):
        with self.lock:
            self.world.place_robot(x, y, heading)

    def place_robot_on_charger(self):
        with self.lock:
            self.world.place_robot_on_charger()

    def place_charger(self, x, y, heading=0.0, present=True):
        with self.lock:
            self.world.place_charger(x, y, heading, present)

    def set_table(self, x_min, x_max, y_min, y_max):
        with self.lock:
            self.world.table = world_module.Table(x_min, x_max, y_min, y_max)

    def place_cube(self, number, x, y, yaw=0.0):
        with self.lock:
            cube = self.world.cubes.get(number) or self.world.add_cube(number)
            cube.x, cube.y, cube.yaw, cube.on_table = float(x), float(y), float(yaw), True
            return cube

    def set_cube_available(self, number, available=True):
        with self.lock:
            cube = self.world.cubes[number]
            cube.available = bool(available)
            if not available:
                for object_id, n in list(self.connected_cubes.items()):
                    if n == number:
                        self._disconnect_cube(object_id)

    def set_battery(self, charge=None, voltage=None):
        """Battery charge (0..1) or the off-charger voltage it gives."""
        with self.lock:
            if voltage is not None:
                charge = world_module.battery_charge(float(voltage))
            if charge is not None:
                self.world.robot.charge = max(0.0, min(1.0, float(charge)))

    def set_charge_duration(self, seconds):
        """How long IS_CHARGING stays on after the robot is put on its charger."""
        with self.lock:
            self.world.charge_duration = float(seconds)
            r = self.world.robot
            if r.on_charger_since is not None and r.charging_until is not None:
                r.charging_until = r.on_charger_since + float(seconds)

    def pick_up(self):
        with self.lock:
            self.world.robot.picked_up = True
            self.world.stop_all()

    def put_down(self, x=None, y=None, heading=None, orientation='upright'):
        """Back on the table; somewhere else if a pose is given (the client then resets its origin)."""
        with self.lock:
            r = self.world.robot
            if x is not None and y is not None:
                self.world.place_robot(x, y, r.heading if heading is None else heading)
            r.picked_up, r.falling, r.fell_off = False, False, False
            r.orientation = orientation

    def set_falling(self, falling=True):
        with self.lock:
            self.world.robot.falling = bool(falling)
            if falling:
                self._send(pe.FallingStarted())
            else:
                self._send(pe.FallingStopped(duration_ms=300, impact_intensity=1.0))

    def set_orientation(self, orientation):
        """'upright', 'upside_down', 'on_back', 'on_face', 'on_left' or 'on_right'."""
        if orientation not in world_module.ORIENTATIONS:
            raise ValueError('unknown orientation: {}'.format(orientation))
        with self.lock:
            self.world.robot.orientation = orientation
            if orientation != 'upright':
                self.world.stop_all()

    def tap_robot(self, duration=0.1):
        """A tap on the body: a short jolt of the IMU."""
        with self.lock:
            self.world.robot.tap_until = self.world.time + duration

    def poke(self):
        with self.lock:
            self._send(pe.RobotPoked())

    def _object_id(self, number):
        return next((o for o, n in self.connected_cubes.items() if n == number), None)

    def cube_object_id(self, number):
        """Object id of a connected cube, or None."""
        with self.lock:
            return self._object_id(number)

    def tap_cube(self, number, taps=1):
        """ObjectTapped from a connected cube; False if it is not connected."""
        with self.lock:
            object_id = self._object_id(number)
            if object_id is None:
                return False
            self._send(pe.ObjectTapped(timestamp=self._timestamp(), object_id=object_id, num_taps=taps,
                                       tap_time=20, tap_neg=-40, tap_pos=60))
            return True

    def move_cube(self, number, x=None, y=None, yaw=None, lifted=None):
        """The cube moves (ObjectMoved), and stops (ObjectStoppedMoving); its pose changes if given."""
        with self.lock:
            cube = self.world.cubes[number]
            if x is not None:
                cube.x = float(x)
            if y is not None:
                cube.y = float(y)
            if yaw is not None:
                cube.yaw = float(yaw)
            if lifted is not None:
                cube.on_table = not lifted
            object_id = self._object_id(number)
            if object_id is None:
                return False
            axis = pe.UpAxis[cube.up_axis].value
            self._send(pe.ObjectMoved(timestamp=self._timestamp(), object_id=object_id, active_accel_x=250.0,
                                      active_accel_y=-120.0, active_accel_z=world_module.GRAVITY_MMPS2, axis_of_accel=axis))
            if lifted is not True:
                self._send(pe.ObjectStoppedMoving(timestamp=self._timestamp() + 300, object_id=object_id))
            return True

    def flip_cube(self, number, axis):
        """Another face up: ObjectMoved, ObjectUpAxisChanged and ObjectStoppedMoving. ``axis``: UpAxis name."""
        pe.UpAxis[axis]
        with self.lock:
            cube = self.world.cubes[number]
            cube.up_axis = axis
            object_id = self._object_id(number)
            if object_id is None:
                return False
            stamp = self._timestamp()
            self._send(pe.ObjectMoved(timestamp=stamp, object_id=object_id, active_accel_x=900.0,
                                      active_accel_y=600.0, active_accel_z=0.0, axis_of_accel=pe.UpAxis[axis].value))
            self._send(pe.ObjectUpAxisChanged(timestamp=stamp + 200, object_id=object_id, axis=pe.UpAxis[axis].value))
            self._send(pe.ObjectStoppedMoving(timestamp=stamp + 400, object_id=object_id))
            return True

    def disconnect_client(self):
        """The robot drops the link (as on a Wi-Fi loss): it stops answering this client."""
        if self.transport is not None:
            self.transport._disconnect('robot')

    # --- Read back ----------------------------------------------------------

    def commands(self, name=None, since=None):
        """Commands received (oldest first), optionally of one packet name and after a time.monotonic()."""
        with self.lock:
            return [c for c in self.log if (name is None or c.name == name) and (since is None or c.at >= since)]

    def wait_for(self, predicate, timeout=5.0):
        """Wait until ``predicate(sim)`` is true (checked after every packet and every 50 ms); returns it."""
        deadline = time.monotonic() + timeout
        with self._events:
            while True:
                value = predicate(self)
                if value:
                    return value
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return value
                self._events.wait(min(remaining, 0.05))

    def wait_for_command(self, name, timeout=5.0, since=None, where=None):
        """The first command named ``name`` (received after ``since``, matching ``where(fields)``), or None."""
        def found(sim):
            return next((c for c in sim.commands(name, since) if where is None or where(c.fields)), None)
        return self.wait_for(found, timeout)

    def face(self):
        """The latest face image displayed (128 × 32 PIL image), or None."""
        with self.lock:
            data = self.face_image
        if data is None:
            return None
        from PIL import Image
        from pycozmo.image_encoder import ImageDecoder
        pixels = ImageDecoder(data).decode()
        return Image.frombytes('L', (128, 32), bytes(255 if p else 0 for p in pixels))

    def snapshot(self):
        """Plain view of the world and of the session, for assertions."""
        with self.lock:
            w, r = self.world, self.world.robot
            x, y, h = self.odometry_pose()
            return {
                'time': w.time, 'connected': self.connected, 'synced': self.synced, 'sessions': self.sessions,
                'robot': {'x': r.x, 'y': r.y, 'heading': r.heading, 'left': r.left, 'right': r.right,
                          'head_rad': r.head, 'lift_mm': r.lift_mm, 'picked_up': r.picked_up,
                          'falling': r.falling, 'orientation': r.orientation, 'fell_off': r.fell_off,
                          'charge': r.charge, 'voltage': w.battery_voltage(), 'stop_on_cliff': r.stop_on_cliff},
                'odometry': {'x': x, 'y': y, 'heading': h, 'frame_id': self.origin[0], 'origin_id': self.origin[1]},
                'status': self.status_flags(), 'on_charger': w.on_charger(), 'charging': w.charging(),
                'cliff': w.cliff_detected(),
                'cubes': {n: {'factory_id': c.factory_id, 'x': c.x, 'y': c.y, 'yaw': c.yaw, 'up_axis': c.up_axis,
                              'available': c.available, 'object_id': self._object_id(n), 'lights': c.lights,
                              'accel_stream': c.accel_stream} for n, c in w.cubes.items()},
                'camera': {'mode': self.camera_mode.name, 'color': self.camera_color, 'images': self.images_sent},
                'animation': {'frames_played': self.audio_frames_played, 'bytes_played': self.anim_bytes_played,
                              'queued': len(self.anim_frames), 'face_images': self.face_images,
                              'counts': {k: v for k, v in self.counts.items() if k in ANIMATION_PACKETS}},
                'volume': self.volume, 'markers': self.markers_available,
            }


def _axis_gravity(axis):
    g = world_module.GRAVITY_MMPS2
    return {'XNegative': (-g, 0, 0), 'XPositive': (g, 0, 0), 'YNegative': (0, -g, 0), 'YPositive': (0, g, 0),
            'ZNegative': (0, 0, -g), 'ZPositive': (0, 0, g)}.get(axis, (0, 0, g))
