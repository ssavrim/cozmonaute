"""

Motion safety layer of the client: bounded and checked motor commands, wheel leases, checked paths and
animations that move the wheels only with a fresh and safe robot state.

"""

from contextlib import nullcontext
from threading import Event, Lock, RLock, Timer
from typing import Any
import math
import time

from pycozmo import Client
from pycozmo import anim
from pycozmo import exception
from pycozmo import protocol_encoder
from pycozmo import robot
from pycozmo import util
from pycozmo.logger import logger

from . import anim_controller
from . import table_edges as edges
from .robot_state import RobotStateMixin


__all__ = [
    "MotionMixin",
]


_MOTION_POLL_INTERVAL = 0.05
_MAX_MOTION_SECONDS = 10.0
_MAX_PATH_DISTANCE_MM = 300.0
# A 300 mm line and a half turn take about 11.5 seconds at the path segment settings.
_MAX_PATH_SECONDS = 20.0
_MAX_WHEEL_ACCEL = robot.MAX_WHEEL_SPEED.mmps  # Allow reaching top speed in one second.
_MAX_TURN_SPEED = 2.0 * robot.MAX_WHEEL_SPEED.mmps / robot.TRACK_WIDTH.mm
_MAX_JOINT_RATE = 10.0  # Matches the default speed and acceleration of the position commands.
_ANIMATION_ACTIONS = (
    protocol_encoder.AnimHead, protocol_encoder.AnimLift, protocol_encoder.AnimBody,
    protocol_encoder.RecordHeading, protocol_encoder.TurnToRecordedHeading,
    protocol_encoder.AnimBackpackLights, protocol_encoder.AnimEvent,
)


class _PathEnd:
    """ Waits for the end of the path with an event ID, from PathFollowingEvent packets. """

    def __init__(self, path_id: int) -> None:
        self.path_id = path_id
        self.done = Event()
        self.result = protocol_encoder.PathEventType.PATH_STARTED

    def __call__(self, cli: Any, pkt: protocol_encoder.PathFollowingEvent) -> None:
        del cli
        if (not self.done.is_set() and pkt.event_id == self.path_id
                and pkt.event_type != protocol_encoder.PathEventType.PATH_STARTED):
            self.result = pkt.event_type
            self.done.set()


class _WheelCommandEnd:
    """ Stops the wheel command that a timer belongs to, when the timer expires. """

    def __init__(self, client: "MotionMixin") -> None:
        self.client = client
        self.timer: Timer | None = None

    def __call__(self) -> None:
        self.client._stop_wheel_command(self.timer)


class MotionMixin(RobotStateMixin):
    """ Motor commands with limits and checks, see docs/specs/pycozmo/table-edges.md. """

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        self._motor_lock = RLock()
        self._wheels_driving = False
        self._wheel_timer: Timer | None = None
        self._path_lock = Lock()
        self._path_cancelled = Event()
        self._next_path_event_id = 1
        super().__init__(*args, **kwargs)
        # PyCozmo's controller neither keeps a lead of frames on the robot nor supervises the wheels.
        requested = self.anim_controller
        self.anim_controller = anim_controller.AnimationController(self)
        self.anim_controller.enable_animations(requested.animations_enabled)
        self.anim_controller.enable_procedural_face(requested.procedural_face_enabled)

    def stop(self) -> None:
        """ Stop the connection and animation threads. """
        self._end_motion_session()
        super().stop()

    def disconnect(self) -> None:
        """ Disconnect from the robot. """
        self._end_motion_session()
        super().disconnect()

    def _end_motion_session(self) -> None:
        with self._state_lock:
            self._state_current = False
        self.anim_controller.cancel_wheel_animation()
        with self._motor_lock:
            if self._wheels_driving or self._path_lock.locked():
                self.stop_all_motors()

    def set_head_angle(self, angle: float, accel: float = 10.0, max_speed: float = 10.0,
                       duration: float = 0.0) -> None:
        """ Move the head to an angle in radians, with acceleration and maximum speed in rad/s^2 and rad/s. """
        _finite(angle, accel, max_speed)
        angle = max(robot.MIN_HEAD_ANGLE.radians, min(robot.MAX_HEAD_ANGLE.radians, angle))
        super().set_head_angle(angle, accel=_limit_rate(accel, _MAX_JOINT_RATE),
                               max_speed=_limit_rate(max_speed, _MAX_JOINT_RATE),
                               duration=_bounded_duration(duration))

    def move_head(self, speed: float) -> None:
        """ Move the head at a speed in rad/s. Negative values move it down. """
        _finite(speed)
        super().move_head(_limit_rate(speed, _MAX_JOINT_RATE))

    def set_lift_height(self, height: float, accel: float = 10.0, max_speed: float = 10.0,
                        duration: float = 0.0) -> None:
        """ Move the lift to a height in mm, with acceleration and maximum speed in rad/s^2 and rad/s. """
        _finite(height, accel, max_speed)
        height = max(robot.MIN_LIFT_HEIGHT.mm, min(robot.MAX_LIFT_HEIGHT.mm, height))
        super().set_lift_height(height, accel=_limit_rate(accel, _MAX_JOINT_RATE),
                                max_speed=_limit_rate(max_speed, _MAX_JOINT_RATE),
                                duration=_bounded_duration(duration))

    def move_lift(self, speed: float) -> None:
        """ Move the lift at a speed in rad/s. Negative values move it down. """
        _finite(speed)
        super().move_lift(_limit_rate(speed, _MAX_JOINT_RATE))

    def drive_wheels(self, lwheel_speed: float, rwheel_speed: float,
                     lwheel_acc: float = 0.0, rwheel_acc: float = 0.0,
                     duration: float | None = None, *, lease: float | None = None) -> None:
        """
        Drive the wheels, at speeds clamped to robot.MAX_WHEEL_SPEED.

        With a duration, capped at 10 seconds, block and then stop the motors, also when interrupted. Without one,
        return immediately: the wheels run until stop_all_motors() or disconnect(). A lease (in seconds, capped at 10)
        makes the client stop the motors unless another wheel command replaces this one before it expires.
        Neither protects against the death or suspension of the whole process.
        """
        _finite(lwheel_speed, rwheel_speed, lwheel_acc, rwheel_acc)
        pkt = protocol_encoder.DriveWheels(
            lwheel_speed_mmps=_limit_rate(lwheel_speed, robot.MAX_WHEEL_SPEED.mmps),
            rwheel_speed_mmps=_limit_rate(rwheel_speed, robot.MAX_WHEEL_SPEED.mmps),
            lwheel_accel_mmps2=_limit_rate(lwheel_acc, _MAX_WHEEL_ACCEL),
            rwheel_accel_mmps2=_limit_rate(rwheel_acc, _MAX_WHEEL_ACCEL))
        if duration is not None and lease is not None:
            raise ValueError("Use either a duration or a lease.")
        seconds = _bounded_duration(duration) if duration is not None else None
        if lease is not None:
            lease = _bounded_duration(lease)
        if duration is not None and seconds != duration:
            logger.warning("Wheel drive duration of %g seconds was capped at %g seconds.", duration, seconds)
        self._send_wheel_command(pkt, seconds, lease, moving=bool(lwheel_speed or rwheel_speed))

    def drive_straight(self, distance_mm: float, speed_mmps: float) -> None:
        """
        Drive straight for a distance (negative to drive backwards) and stop. Blocks until done.

        Like drive_wheels(), the speed is clamped to robot.MAX_WHEEL_SPEED and the drive lasts at most 10 seconds.
        """
        _finite(distance_mm, speed_mmps)
        super().drive_straight(distance_mm, speed_mmps)

    def drive_arc(self, speed_mmps: float, radius_mm: int, accel_mmps2: float = 0.0,
                  duration: float | None = None, *, lease: float | None = None) -> None:
        """
        Drive along an arc with the given turning radius (positive to turn left, negative to turn right).
        Use robot.RADIUS_STRAIGHT to drive straight. If duration is given, stop after it.

        As with drive_wheels(), the speed is clamped to robot.MAX_WHEEL_SPEED, a duration is capped at 10 seconds and
        a lease (in seconds, capped at 10) stops the motors unless another wheel command replaces this one.
        """
        if radius_mm == robot.RADIUS_TURN_IN_PLACE:
            raise ValueError("Use turn_in_place_at_speed() to turn in place.")
        _finite(speed_mmps, accel_mmps2)
        if duration is not None and lease is not None:
            raise ValueError("Use either a duration or a lease.")
        seconds = _bounded_duration(duration) if duration is not None else None
        if lease is not None:
            lease = _bounded_duration(lease)
        pkt = protocol_encoder.DriveArc(speed=_limit_rate(speed_mmps, robot.MAX_WHEEL_SPEED.mmps),
                                        accel=_limit_rate(accel_mmps2, _MAX_WHEEL_ACCEL), radius_mm=radius_mm)
        self._send_wheel_command(pkt, seconds, lease, moving=bool(speed_mmps))

    def turn_in_place_at_speed(self, speed_rad_per_sec: float, accel_rad_per_sec2: float = 50.0,
                               duration: float | None = None, *, lease: float | None = None) -> None:
        """
        Turn in place at a speed (positive to turn left, negative to turn right), up to robot.MAX_TURN_SPEED.
        If duration is given, stop after it.

        Speed and acceleration are clamped like those of turn_in_place_at_angular_speed(); a duration is capped at
        10 seconds and a lease (in seconds, capped at 10) stops the motors unless another wheel command replaces this
        one.
        """
        _finite(speed_rad_per_sec, accel_rad_per_sec2)
        if duration is not None and lease is not None:
            raise ValueError("Use either a duration or a lease.")
        seconds = _bounded_duration(duration) if duration is not None else None
        if lease is not None:
            lease = _bounded_duration(lease)
        pkt = protocol_encoder.DriveArc(speed=_limit_rate(speed_rad_per_sec, _MAX_TURN_SPEED),
                                        accel=_limit_rate(accel_rad_per_sec2, _MAX_TURN_SPEED),
                                        radius_mm=robot.RADIUS_TURN_IN_PLACE)
        self._send_wheel_command(pkt, seconds, lease, moving=bool(speed_rad_per_sec))

    def turn_in_place(self, angle_rad: float, speed_rad_per_sec: float = math.radians(100.0),
                      accel_rad_per_sec2: float = 50.0, angle_tolerance_rad: float = math.radians(2.0),
                      is_absolute: bool = False) -> None:
        """
        Turn in place by an angle (positive to turn left), or to an absolute heading.
        The speed is limited to robot.MAX_TURN_SPEED.

        Speed and acceleration are clamped like those of turn_in_place_at_angular_speed().
        """
        _finite(angle_rad, speed_rad_per_sec, accel_rad_per_sec2, angle_tolerance_rad)
        pkt = protocol_encoder.TurnInPlace(angle_rad=angle_rad,
                                           speed_rad_per_sec=_limit_rate(speed_rad_per_sec, _MAX_TURN_SPEED),
                                           accel_rad_per_sec2=_limit_rate(accel_rad_per_sec2, _MAX_TURN_SPEED),
                                           angle_tolerance_rad=angle_tolerance_rad, is_absolute=is_absolute)
        self._send_wheel_command(pkt, None, None, moving=True)

    def turn_in_place_at_angular_speed(self, speed: util.Angle, accel: float = 10.0, *,
                                       lease: float | None = None) -> None:
        """
        Turn on the spot at an angular speed per second (positive: counterclockwise) until stop_all_motors().

        A lease (in seconds, capped at 10) makes the client stop the motors unless another wheel command replaces
        this one before it expires.

        The firmware drives the treads: wheel speeds computed from the width of the robot turn it less than half as far.
        """
        _finite(speed.radians, accel)
        if lease is not None:
            lease = _bounded_duration(lease)
        pkt = protocol_encoder.TurnInPlaceAtAngularSpeed(
            speed_rad_per_sec=_limit_rate(speed.radians, _MAX_TURN_SPEED),
            accel_rad_per_sec2=_limit_rate(accel, _MAX_TURN_SPEED))
        self._send_wheel_command(pkt, None, lease, moving=bool(speed.radians))

    def _send_wheel_command(self, pkt: protocol_encoder.Packet, duration: float | None, lease: float | None, *,
                            moving: bool) -> None:
        expiry = duration if duration is not None else lease if moving else None
        timer: Timer | None = None
        if expiry is not None:
            end = _WheelCommandEnd(self)
            timer = Timer(expiry, end)
            end.timer = timer
            timer.daemon = True
        with self._motor_lock:
            self._release_wheel_timer()
            self._wheel_timer = timer
            self._wheels_driving = moving
            try:
                self.conn.send(pkt)
                if timer is not None:
                    timer.start()
            except BaseException:
                self.stop_all_motors()
                raise
        if duration is not None:
            try:
                time.sleep(duration)
            finally:
                self._stop_wheel_command(timer)

    def _stop_wheel_command(self, timer: Timer | None) -> None:
        """Stop the motors, unless a newer command has replaced the one that this timer belongs to."""
        with self._motor_lock:
            if self._wheel_timer is timer:
                self.stop_all_motors()

    def _release_wheel_timer(self) -> None:
        if self._wheel_timer is not None:
            self._wheel_timer.cancel()
            self._wheel_timer = None

    def _end_wheel_command(self) -> None:
        self._release_wheel_timer()
        self._wheels_driving = False
        self._path_cancelled.set()

    def _stop_wheels(self) -> None:
        """Stop the wheels, leaving head and lift movements running."""
        with self._motor_lock:
            self._end_wheel_command()
            self.conn.send(protocol_encoder.DriveWheels())

    def stop_all_motors(self) -> None:
        """ Stop all motors. """
        with self._motor_lock:
            self._end_wheel_command()
            super().stop_all_motors()

    def go_to_pose(self, pose: util.Pose, relative_to_robot: bool = False, *,
                   timeout: float = _MAX_PATH_SECONDS) -> None:
        """Move up to 300 mm with fresh robot state and a timeout of at most 20 seconds.

        Wait up to a second for a fresh state first.

        Raise InvalidOperation if the path is cancelled or interrupted, or Timeout if it takes too long.
        """
        timeout = _bounded_duration(timeout, _MAX_PATH_SECONDS)
        _finite(*pose.position.x_y_z, *pose.rotation.q0_q1_q2_q3)
        if not self._path_lock.acquire(blocking=False):
            raise exception.InvalidOperation("A path is already in progress.")
        try:
            self._await_fresh_state()
            self._go_to_pose(pose, relative_to_robot, timeout)
        finally:
            self._path_lock.release()

    def _go_to_pose(self, pose: util.Pose, relative_to_robot: bool, timeout: float) -> None:
        with self._state_lock:
            current = self.pose
            if relative_to_robot:
                pose = current.define_pose_relative_this(pose)
            _finite(*pose.position.x_y_z)
            x, y = current.position.x, current.position.y
            dx, dy = pose.position.x - x, pose.position.y - y
            distance = math.hypot(dx, dy)
            if distance > _MAX_PATH_DISTANCE_MM:
                raise ValueError(f"Path exceeds {_MAX_PATH_DISTANCE_MM:g} mm.")
            reason = self._wheel_motion_error()
            if reason:
                raise exception.InvalidOperation(reason)
            # Cover the line with overlapping footprint margins, including the final turn.
            steps = max(1, math.ceil(distance / 10.0))
            clearance = edges.SWEEP_MM + edges.TURN_MARGIN_MM + distance / (2 * steps)
            now = time.monotonic()
            for step in range(steps + 1):
                if self._table_memory.edge_distance(x + dx * step / steps, y + dy * step / steps,
                                                    current.origin_id, now) < clearance:
                    raise exception.InvalidOperation("The path passes too close to a known edge.")

        try:
            heading = pose.rotation.angle_z.radians
            _finite(heading)
            line = protocol_encoder.AppendPathSegLine(from_x=x, from_y=y, to_x=pose.position.x, to_y=pose.position.y,
                                                      speed_mmps=100.0, accel_mmps2=20.0, decel_mmps2=20.0)
            turn = protocol_encoder.AppendPathSegPointTurn(x=pose.position.x, y=pose.position.y, angle_rad=heading,
                                                           angle_tolerance_rad=0.01, speed_mmps=40.0,
                                                           accel_mmps2=20.0, decel_mmps2=20.0)
            line.to_bytes()
            turn.to_bytes()
        except OverflowError as exc:
            raise ValueError("Pose is outside the protocol's numeric range.") from exc

        path_id = self._next_path_event_id
        self._next_path_event_id = path_id % 65535 + 1
        path_end = _PathEnd(path_id)
        done = path_end.done

        handler = self.add_handler(protocol_encoder.PathFollowingEvent, path_end)
        started = False
        completed = False
        try:
            with self._motor_lock:
                reason = self._wheel_motion_error(current.origin_id)
                if reason:
                    raise exception.InvalidOperation(reason)
                if self._wheels_driving:
                    self.stop_all_motors()
                self._path_cancelled.clear()
                started = True
                self.conn.send(protocol_encoder.ClearPath())
                self.conn.send(line)
                self.conn.send(turn)
                self.conn.send(protocol_encoder.ExecutePath(event_id=path_id))
            deadline = time.monotonic() + timeout
            while not done.is_set() and not self._path_cancelled.is_set():
                reason = self._wheel_motion_error(current.origin_id)
                if reason:
                    raise exception.InvalidOperation(reason)
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise exception.Timeout("Timed out waiting for the path to finish.")
                done.wait(min(remaining, _MOTION_POLL_INTERVAL))
            if self._path_cancelled.is_set():
                raise exception.InvalidOperation("The path was cancelled.")
            if path_end.result != protocol_encoder.PathEventType.PATH_COMPLETED:
                raise exception.InvalidOperation(f"The path ended with {path_end.result.name}.")
            completed = True
        finally:
            self.del_handler(protocol_encoder.PathFollowingEvent, handler)
            if started and not completed:
                try:
                    self.stop_all_motors()
                finally:
                    self.conn.send(protocol_encoder.ClearPath())

    def play_anim_ppclip(self, ppclip: anim.PreprocessedClip,
                         audio_pkts: list[protocol_encoder.OutputAudio] | None = None, *,
                         ignore_body_track: bool = False, ignore_head_track: bool = False,
                         ignore_lift_track: bool = False, supervised: bool = False) -> None:
        """
        Play a prepared clip of up to 30 seconds, including any supplied wheel keyframes.

        Ignored tracks are not played, as in upstream's method: a clip whose body track is ignored does not move the
        wheels.

        A clip that moves the wheels raises InvalidOperation without a fresh, safe robot state (waiting up to a
        second for one), and is cancelled when the state stops being safe or the calling thread exits.

        With supervised=True those checks are skipped, for movements that need an unsafe state, such as turning
        the robot back on its tracks. The caller must then watch the robot and call cancel_anim() or
        stop_all_motors() itself. The length limit, the playback timeout and the final wheel stop still apply.

        audio_pkts are the sound, one packet per animation frame from the start of the clip. The animation is extended
        until the sound ends. A sound longer than the length limit is cut.

        A keyframe goes in the frame of 1000/30 ms that is closest to its time. An OutputAudio packet of the clip that
        falls in a frame that already has one goes in the next frame without one, with a warning.
        """
        # This method doesn't call super(): it replaces upstream's, and test doubles call it on objects that are not
        # a Client.
        get_audio_pkt = Client._get_audio_pkt
        audio_pkts = audio_pkts or []
        ignored: tuple[type[protocol_encoder.Packet], ...] = ()
        if ignore_body_track:
            ignored += anim.BODY_TRACK_PACKETS
        if ignore_head_track:
            ignored += anim.HEAD_TRACK_PACKETS
        if ignore_lift_track:
            ignored += anim.LIFT_TRACK_PACKETS
        # Send frames to the animation controller, one per 1/30 s. Keyframes whose trigger
        # times fall in the same frame share it: a frame per keyframe stretched the animation
        # and put silent frames between consecutive audio frames (choppy sound).
        frames: dict[int, list[Any]] = {}
        if not all(isinstance(at, int) for at in ppclip.keyframes):
            raise ValueError("Animation keyframe times must be integer milliseconds.")
        times = sorted(ppclip.keyframes)
        # The sound starts at the start of the clip, which can come before its first keyframe.
        start = times[0] if times and not audio_pkts else 0
        max_seconds = anim_controller.AnimationController.MAX_ANIMATION_SECONDS
        if times and times[-1] - start >= max_seconds * 1000:
            raise ValueError(f"Animation exceeds {max_seconds:g} seconds.")
        moved_audio = 0
        for at in times:
            index = round((at - start) * robot.FRAME_RATE / 1000)
            frame = frames.setdefault(index, [None, None, {}])
            for action in ppclip.keyframes[at]:
                if isinstance(action, protocol_encoder.OutputAudio):
                    if frame[0] is None:
                        frame[0] = action
                        continue
                    # A frame plays one audio packet: rather than drop 1/30 s of sound, play it in the next frame
                    # that has none. Keyframes on a 33 ms grid fall twice in the same frame about every 100 frames.
                    free = index + 1
                    while frames.get(free, (None,))[0] is not None:
                        free += 1
                    frames.setdefault(free, [None, None, {}])[0] = action
                    moved_audio += 1
                elif isinstance(action, protocol_encoder.DisplayImage):
                    frame[1] = action
                elif isinstance(action, ignored):
                    pass
                elif isinstance(action, _ANIMATION_ACTIONS):
                    # The robot takes one keyframe of each kind per frame: the latest wins.
                    frame[2].pop(type(action), None)
                    frame[2][type(action)] = action
                else:
                    raise ValueError("Unsupported packet in animation: {}.".format(type(action).__name__))
        if moved_audio:
            logger.warning("%d audio packet(s) of the animation fell in a frame that already had one and were moved "
                           "to the next free frame. Frames are %.2f ms long.", moved_audio, 1000 / robot.FRAME_RATE)
        num_frames = max(frames) + 1 if frames else 0
        if num_frames + 2 > min(max_seconds * robot.FRAME_RATE, anim_controller.AnimationQueue.MAXLEN):
            raise ValueError(f"Animation exceeds the {max_seconds:g}-second playback limit.")

        # Let the last keyframes and the sound finish before ending the animation: the end of the clip can come after
        # its last keyframe starts (e.g. a final TurnToRecordedHeading).
        tail_ms = getattr(ppclip, "duration_ms", 0) - (times[-1] if times else 0)
        tail_frames = 0
        elapsed_ms = 33
        while elapsed_ms < tail_ms:
            tail_frames += 1
            elapsed_ms += 33
        if num_frames + tail_frames + 2 > min(max_seconds * robot.FRAME_RATE, anim_controller.AnimationQueue.MAXLEN):
            raise ValueError(f"Animation exceeds the {max_seconds:g}-second playback limit.")
        max_frames = int(min(max_seconds * robot.FRAME_RATE, anim_controller.AnimationQueue.MAXLEN)) - 2
        audio_pkts = audio_pkts[:max_frames]
        tail_frames = max(tail_frames, len(audio_pkts) - num_frames)

        moves_wheels = False
        playback_frames = num_frames + tail_frames + 2
        for index, (_, _, actions) in frames.items():
            for action in actions.values():
                if isinstance(action, (protocol_encoder.AnimHead, protocol_encoder.AnimLift)):
                    end_time = index / robot.FRAME_RATE + action.duration_ms / 1000
                    if end_time > max_seconds:
                        raise ValueError(f"Animation exceeds {max_seconds:g} seconds.")
                    # The robot can still be executing the joint move after its keyframe has streamed.
                    playback_frames = max(playback_frames, math.ceil(end_time * robot.FRAME_RATE) + 1)
                if isinstance(action, protocol_encoder.TurnToRecordedHeading) or (
                        isinstance(action, protocol_encoder.AnimBody) and action.speed != 0):
                    moves_wheels = True

        # Older frame sinks can still accept individual frames. The built-in controller holds
        # its stream lock across cancellation and the complete submission.
        submission = getattr(self.anim_controller, "animation_submission", None)
        if moves_wheels and not supervised and submission is not None:
            # Before taking the stream lock: the thread that processes reports also takes it.
            self._await_fresh_state()
        with submission(moves_wheels, playback_frames, supervised) if submission is not None else nullcontext():
            self.cancel_anim()
            start_pkt = protocol_encoder.StartAnimation(anim_id=self._next_anim_id)
            self.anim_controller.anim_id = self._next_anim_id
            self.anim_controller.play_anim_frame(None, None, (start_pkt,))
            for index in range(num_frames):
                audio_pkt, image_pkt, pkts = frames.get(index, (None, None, {}))
                audio_pkt = audio_pkt or get_audio_pkt(audio_pkts, index)
                self.anim_controller.play_anim_frame(audio_pkt, image_pkt, list(pkts.values()))
            for index in range(num_frames, num_frames + tail_frames):
                self.anim_controller.play_anim_frame(get_audio_pkt(audio_pkts, index), None, None)
            end_packets: list[protocol_encoder.Packet] = []
            if moves_wheels:
                end_packets.append(protocol_encoder.AnimBody(speed=0, radius_mm=robot.RADIUS_STRAIGHT))
            end_packets.append(protocol_encoder.EndAnimation())
            self.anim_controller.play_anim_frame(None, None, end_packets)
            self._next_anim_id = self._next_anim_id % 255 + 1


def _finite(*values: float) -> None:
    if not all(math.isfinite(value) for value in values):
        raise ValueError("Motion values must be finite.")


def _bounded_duration(duration: float, limit: float = _MAX_MOTION_SECONDS) -> float:
    if not math.isfinite(duration) or duration < 0:
        raise ValueError("Duration must be finite and non-negative.")
    return min(duration, limit)


def _limit_rate(value: float, limit: float) -> float:
    return max(-limit, min(limit, value))
