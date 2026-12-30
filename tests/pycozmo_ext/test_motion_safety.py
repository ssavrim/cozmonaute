"""Offline regression tests for Client motion and animation safety."""

import math
from collections.abc import Iterator
from threading import Event, Thread, Timer
from unittest.mock import Mock, patch

import pytest

from pycozmo import anim, event, exception, protocol_encoder as pe, robot, util
from ext_client import Client
from cozmonaute.pycozmo_ext.anim_controller import AnimationQueue


@pytest.fixture
def client() -> Iterator[Client]:
    with patch("pycozmo.client.conn.Connection", return_value=Mock()):
        cli = Client(enable_procedural_face=False)
    with patch("cozmonaute.pycozmo_ext.robot_state._STATE_WAIT_SECONDS", 0.0):
        yield cli
        cli._end_motion_session()


def report(cli: Client, **kwargs: float) -> None:
    cli._on_robot_state(cli, pe.RobotState(cliff_data_raw=[0] * 4, **kwargs))  # type: ignore[arg-type]


def sent(cli: Client) -> list[pe.Packet]:
    send = cli.conn.send
    assert isinstance(send, Mock)
    return [call.args[0] for call in send.call_args_list]


@pytest.mark.parametrize("field", ["pose_z", "pose_angle_rad", "pose_pitch_rad", "head_angle_rad", "lift_angle_rad",
                                   "lwheel_speed_mmps", "rwheel_speed_mmps", "accel_x", "gyro_z", "battery_voltage"])
def test_invalid_state_does_not_replace_state_or_refresh_age(client: Client, field: str) -> None:
    with patch("cozmonaute.pycozmo_ext.robot_state.time.monotonic", return_value=10.0) as clock:
        assert math.isinf(client.state_age())
        updates = Mock()
        client.add_handler(event.EvtRobotStateUpdated, updates)
        report(client, pose_x=12, status=robot.RobotStatusFlag.CLIFF_DETECTED)
        clock.return_value = 10.25
        report(client, **{field: math.nan})
        assert client.pose.position.x == 12
        assert client.robot_status == robot.RobotStatusFlag.CLIFF_DETECTED
        assert client.state_age() == 0.25
        updates.assert_called_once_with(client)


@pytest.mark.parametrize("duration", [-1.0, math.nan, math.inf, -math.inf])
def test_invalid_motor_durations_send_no_packets(client: Client, duration: float) -> None:
    for command in (lambda: client.drive_wheels(10, 10, duration=duration),
                    lambda: client.set_head_angle(0, duration=duration),
                    lambda: client.set_lift_height(40, duration=duration),
                    lambda: client.go_to_pose(util.Pose(1, 0, 0, angle_z=util.Angle(radians=0)), timeout=duration)):
        with pytest.raises(ValueError):
            command()
    assert sent(client) == []


def test_invalid_motion_values_send_no_packets(client: Client) -> None:
    commands = (
        lambda: client.drive_wheels(math.nan, 10),
        lambda: client.drive_wheels(10, math.inf),
        lambda: client.drive_wheels(10, 10, rwheel_acc=math.nan),
        lambda: client.turn_in_place_at_angular_speed(util.Angle(radians=math.inf)),
        lambda: client.turn_in_place_at_angular_speed(util.Angle(radians=1), accel=math.nan),
        lambda: client.set_head_angle(math.nan),
        lambda: client.set_head_angle(0, accel=math.inf),
        lambda: client.set_lift_height(40, max_speed=math.inf),
        lambda: client.move_head(math.nan),
        lambda: client.move_lift(math.inf),
        lambda: client.go_to_pose(util.Pose(1, 2, math.inf, angle_z=util.Angle(radians=0))),
        lambda: client.go_to_pose(util.Pose(1, 2, 0, q0=1, q1=math.inf, q2=0, q3=0), True),
    )
    for command in commands:
        with pytest.raises(ValueError):
            command()
    assert sent(client) == []


def test_timed_drive_clamps_speed_and_stops_when_interrupted(client: Client) -> None:
    with patch("cozmonaute.pycozmo_ext.motion.Timer"), patch("cozmonaute.pycozmo_ext.motion.time.sleep", side_effect=KeyboardInterrupt):
        with pytest.raises(KeyboardInterrupt):
            client.drive_wheels(300, -300, lwheel_acc=1e20, duration=1)
    drive, stop = sent(client)
    assert isinstance(drive, pe.DriveWheels)
    assert drive.lwheel_speed_mmps == robot.MAX_WHEEL_SPEED.mmps
    assert drive.rwheel_speed_mmps == -robot.MAX_WHEEL_SPEED.mmps
    assert 0 < drive.lwheel_accel_mmps2 < 1e20
    assert isinstance(stop, pe.StopAllMotors)


def test_timed_drive_reports_duration_cap(client: Client) -> None:
    with patch("cozmonaute.pycozmo_ext.motion.Timer") as timer, patch("cozmonaute.pycozmo_ext.motion.time.sleep") as sleep, \
            patch("cozmonaute.pycozmo_ext.motion.logger.warning") as warning:
        client.drive_wheels(50, 50, duration=15)
    assert timer.call_args.args[0] == 10
    sleep.assert_called_once_with(10)
    warning.assert_called_once()
    assert warning.call_args.args[1:] == (15, 10)
    assert [type(pkt) for pkt in sent(client)] == [pe.DriveWheels, pe.StopAllMotors]


def test_expired_lease_cannot_stop_a_newer_command(client: Client) -> None:
    with patch("cozmonaute.pycozmo_ext.motion.Timer", side_effect=lambda seconds, callback: Mock()) as timers:
        client.drive_wheels(20, 20, lease=6)
        first = timers.mock_calls[0].args[1]
        client.turn_in_place_at_angular_speed(util.Angle(radians=1000), lease=60)
        second = timers.mock_calls[1].args[1]
        assert [call.args[0] for call in timers.call_args_list] == [6, 10]
        first()
        assert [type(pkt) for pkt in sent(client)] == [pe.DriveWheels, pe.TurnInPlaceAtAngularSpeed]
        second()
    assert isinstance(sent(client)[-1], pe.StopAllMotors)


def test_untimed_commands_keep_running_until_stopped_or_disconnected(client: Client) -> None:
    with patch("cozmonaute.pycozmo_ext.motion.Timer") as timers:
        client.drive_wheels(15, 15)
        client.turn_in_place_at_angular_speed(util.Angle(radians=1))
    timers.assert_not_called()
    assert [type(pkt) for pkt in sent(client)] == [pe.DriveWheels, pe.TurnInPlaceAtAngularSpeed]
    client.disconnect()
    assert isinstance(sent(client)[-1], pe.StopAllMotors)


@pytest.mark.parametrize("lease", [-1.0, math.nan, math.inf])
def test_invalid_lease_sends_no_packets(client: Client, lease: float) -> None:
    with pytest.raises(ValueError):
        client.drive_wheels(10, 10, lease=lease)
    with pytest.raises(ValueError):
        client.turn_in_place_at_angular_speed(util.Angle(radians=1), lease=lease)
    with pytest.raises(ValueError):
        client.drive_wheels(10, 10, duration=1, lease=1)
    assert sent(client) == []


def test_failed_wheel_send_requests_a_stop(client: Client) -> None:
    send = client.conn.send
    assert isinstance(send, Mock)
    send.side_effect = [OSError("send failed"), None]
    with pytest.raises(OSError):
        client.drive_wheels(10, 10)
    assert [type(pkt) for pkt in sent(client)] == [pe.DriveWheels, pe.StopAllMotors]


@pytest.mark.parametrize("movement", ["path", "animation"])
def test_movement_waits_for_a_state_that_arrives_just_after_the_call(client: Client, movement: str) -> None:
    send = client.conn.send
    assert isinstance(send, Mock)

    def complete_path(pkt: pe.Packet) -> None:
        if isinstance(pkt, pe.ExecutePath):
            client.dispatch(pe.PathFollowingEvent, client, pe.PathFollowingEvent(
                event_id=pkt.event_id, event_type=pe.PathEventType.PATH_COMPLETED))

    send.side_effect = complete_path
    timer = Timer(0.05, report, (client,))
    with patch("cozmonaute.pycozmo_ext.robot_state._STATE_WAIT_SECONDS", 2.0):
        timer.start()
        try:
            if movement == "path":
                client.go_to_pose(util.Pose(25, 0, 0, angle_z=util.Angle(radians=0)))
                assert any(isinstance(pkt, pe.ExecutePath) for pkt in sent(client))
            else:
                client.play_anim_ppclip(anim.PreprocessedClip({0: [pe.AnimBody(speed=20)]}))
                assert not client.anim_controller.queue.is_empty()
        finally:
            timer.join()


def test_path_handler_catches_immediate_completion_and_ignores_other_paths(client: Client) -> None:
    report(client, pose_x=5.0)
    send = client.conn.send
    assert isinstance(send, Mock)

    def complete_on_send(pkt: pe.Packet) -> None:
        if isinstance(pkt, pe.ExecutePath):
            for path_id, kind in ((pkt.event_id + 1, pe.PathEventType.PATH_COMPLETED),
                                  (pkt.event_id, pe.PathEventType.PATH_STARTED),
                                  (pkt.event_id, pe.PathEventType.PATH_COMPLETED)):
                client.dispatch(pe.PathFollowingEvent, client, pe.PathFollowingEvent(event_id=path_id, event_type=kind))

    send.side_effect = complete_on_send
    client.go_to_pose(util.Pose(25, 0, 0, angle_z=util.Angle(radians=0)), relative_to_robot=True, timeout=0)
    assert [type(pkt) for pkt in sent(client)] == [
        pe.ClearPath, pe.AppendPathSegLine, pe.AppendPathSegPointTurn, pe.ExecutePath,
    ]
    line = sent(client)[1]
    assert isinstance(line, pe.AppendPathSegLine)
    assert line.to_x == 30
    assert not client.dispatch_handlers[pe.PathFollowingEvent]


@pytest.mark.parametrize("timeout", [None, 15.0])
def test_longest_path_has_time_for_line_and_half_turn(client: Client, timeout: float | None) -> None:
    # At 20 mm/s² both segments have triangular speed profiles over these distances.
    turn_arc = math.pi * robot.TRACK_WIDTH.mm / 2
    travel_time = 2 * math.sqrt(300 / 20) + 2 * math.sqrt(turn_arc / 20)
    target = util.Pose(300, 0, 0, angle_z=util.Angle(radians=math.pi))
    done = Event()
    now = 0.0
    path: pe.ExecutePath | None = None

    def remember_path(pkt: pe.Packet) -> None:
        nonlocal path
        if isinstance(pkt, pe.ExecutePath):
            path = pkt

    def advance(seconds: float) -> bool:
        nonlocal now
        now += seconds
        report(client)
        if now >= travel_time:
            assert path is not None
            client.dispatch(pe.PathFollowingEvent, client, pe.PathFollowingEvent(
                event_id=path.event_id, event_type=pe.PathEventType.PATH_COMPLETED))
        return done.is_set()

    send = client.conn.send
    assert isinstance(send, Mock)
    send.side_effect = remember_path
    with patch("cozmonaute.pycozmo_ext.robot_state.time.monotonic", side_effect=lambda: now), \
            patch("cozmonaute.pycozmo_ext.motion.Event", return_value=Mock(wraps=done, wait=advance)):
        report(client)
        if timeout is None:
            client.go_to_pose(target)
        else:
            client.go_to_pose(target, timeout=timeout)
    assert now >= travel_time
    assert isinstance(sent(client)[-1], pe.ExecutePath)


@pytest.mark.parametrize("stopped_by", ["host stop", "PATH_INTERRUPTED"])
def test_path_cancellation_reports_failure_and_cleans_up(client: Client, stopped_by: str) -> None:
    report(client)
    target = util.Pose(25, 0, 0, angle_z=util.Angle(radians=0))
    send = client.conn.send
    assert isinstance(send, Mock)

    def interrupt_path(pkt: pe.Packet) -> None:
        if isinstance(pkt, pe.ExecutePath):
            if stopped_by == "host stop":
                client.stop_all_motors()
            else:
                client.dispatch(pe.PathFollowingEvent, client, pe.PathFollowingEvent(
                    event_id=pkt.event_id, event_type=pe.PathEventType.PATH_INTERRUPTED))

    send.side_effect = interrupt_path
    with pytest.raises(exception.InvalidOperation, match="cancelled|PATH_INTERRUPTED"):
        client.go_to_pose(target)
    assert [type(pkt) for pkt in sent(client)[-2:]] == [pe.StopAllMotors, pe.ClearPath]
    assert not client.dispatch_handlers[pe.PathFollowingEvent]


def test_path_timeout_and_unsafe_state_remove_handler_and_stop(client: Client) -> None:
    report(client)
    target = util.Pose(25, 0, 0, angle_z=util.Angle(radians=0))
    send = client.conn.send
    assert isinstance(send, Mock)

    def unrelated_path(pkt: pe.Packet) -> None:
        if isinstance(pkt, pe.ExecutePath):
            client.dispatch(pe.PathFollowingEvent, client, pe.PathFollowingEvent(
                event_id=pkt.event_id + 1, event_type=pe.PathEventType.PATH_COMPLETED))

    send.side_effect = unrelated_path
    with pytest.raises(exception.Timeout):
        client.go_to_pose(target, timeout=0)
    assert [type(pkt) for pkt in sent(client)[-2:]] == [pe.StopAllMotors, pe.ClearPath]
    assert not client.dispatch_handlers[pe.PathFollowingEvent]

    def cliff_on_send(pkt: pe.Packet) -> None:
        if isinstance(pkt, pe.ExecutePath):
            report(client, status=robot.RobotStatusFlag.CLIFF_DETECTED)

    send.side_effect = cliff_on_send
    with pytest.raises(exception.InvalidOperation, match="cliff"):
        client.go_to_pose(target)
    assert [type(pkt) for pkt in sent(client)[-2:]] == [pe.StopAllMotors, pe.ClearPath]
    assert not client.dispatch_handlers[pe.PathFollowingEvent]


def test_path_refuses_a_known_edge_along_the_route(client: Client) -> None:
    report(client, pose_x=100, status=robot.RobotStatusFlag.CLIFF_DETECTED)
    report(client)
    with pytest.raises(exception.InvalidOperation, match="known edge"):
        client.go_to_pose(util.Pose(200, 0, 0, angle_z=util.Angle(radians=0)))
    assert sent(client) == []


def test_animation_queue_refuses_overflow_without_dropping_frames(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(AnimationQueue, "MAXLEN", 1)
    queue = AnimationQueue()
    start = pe.StartAnimation(anim_id=1)
    queue.put_anim_frame(None, None, (start,))
    with pytest.raises(exception.NoSpace):
        queue.put_anim_frame(None, None, (pe.EndAnimation(),))
    assert queue.get() == (None, None, (start,))


def test_overlong_animation_rejected_before_it_replaces_current_queue(client: Client) -> None:
    client.play_anim_ppclip(anim.PreprocessedClip())
    queued = tuple(client.anim_controller.queue.pkt_queue)
    before = sent(client)
    clip = anim.PreprocessedClip({0: [pe.AnimBody(speed=20)], 100_000: [pe.AnimBody(speed=0)]})
    with pytest.raises(ValueError, match="Animation exceeds"):
        client.play_anim_ppclip(clip)
    assert tuple(client.anim_controller.queue.pkt_queue) == queued
    assert sent(client) == before


@pytest.mark.parametrize("hazard", ["cliff", "picked up", "falling", "stale", "known edge", "explicit cancel"])
def test_wheel_animation_cancels_midstream_and_stops_motors(client: Client, hazard: str) -> None:
    with patch("cozmonaute.pycozmo_ext.robot_state.time.monotonic", return_value=10.0) as clock:
        report(client)
        clip = anim.PreprocessedClip({0: [pe.AnimBody(speed=20)], 100: [pe.AnimBody(speed=0)]})
        client.play_anim_ppclip(clip)
        controller = client.anim_controller
        controller._run_frame()
        controller._run_frame()
        assert any(isinstance(pkt, pe.AnimBody) and pkt.speed == 20 for pkt in sent(client))

        if hazard == "explicit cancel":
            client.cancel_anim()
        else:
            if hazard == "stale":
                clock.return_value = 10.75
            elif hazard == "known edge":
                report(client, pose_x=100, status=robot.RobotStatusFlag.CLIFF_DETECTED)
                report(client, pose_x=110)
            else:
                flags = {"cliff": robot.RobotStatusFlag.CLIFF_DETECTED, "picked up": robot.RobotStatusFlag.IS_PICKED_UP,
                         "falling": robot.RobotStatusFlag.IS_FALLING}
                report(client, status=flags[hazard])
            assert not controller._run_frame()
        assert controller.queue.is_empty()
        assert [type(pkt) for pkt in sent(client)[-2:]] == [pe.EndAnimation, pe.StopAllMotors]


def test_recorded_heading_animation_deadline_stops_wheels_even_with_fresh_state(client: Client) -> None:
    with patch("cozmonaute.pycozmo_ext.robot_state.time.monotonic", return_value=10.0) as clock:
        report(client)
        client.play_anim_ppclip(anim.PreprocessedClip({0: [pe.TurnToRecordedHeading()]}))
        controller = client.anim_controller
        for _ in range(3):
            assert controller._run_frame()
        assert any(isinstance(pkt, pe.AnimBody) and pkt.speed == 0 for pkt in sent(client))

        clock.return_value = 13.0
        report(client)
        assert not controller._run_frame()
        assert [type(pkt) for pkt in sent(client)[-2:]] == [pe.EndAnimation, pe.StopAllMotors]


def test_automatic_cancel_reports_completion_once_and_releases_face(client: Client) -> None:
    controller = client.anim_controller
    report(client)
    client.play_anim_ppclip(anim.PreprocessedClip({0: [pe.AnimBody(speed=20)]}))
    assert controller._run_frame()
    start = sent(client)[-1]
    assert isinstance(start, pe.StartAnimation)
    controller._on_animation_started(client, pe.AnimationStarted(anim_id=start.anim_id))
    assert controller.playing_animation

    report(client, status=robot.RobotStatusFlag.CLIFF_DETECTED)
    assert not controller._run_frame()
    assert not controller.playing_animation
    post = client.conn.post_event  # type: ignore[unreachable]
    assert isinstance(post, Mock)
    post.assert_called_once_with(event.EvtAnimationCompleted, client)
    controller._on_animation_started(client, pe.AnimationStarted(anim_id=start.anim_id))
    assert not controller.playing_animation
    controller._on_animation_ended(client, pe.AnimationEnded(anim_id=start.anim_id))
    post.assert_called_once_with(event.EvtAnimationCompleted, client)

    client.play_anim_ppclip(anim.PreprocessedClip())
    assert controller._run_frame()
    next_start = sent(client)[-1]
    assert isinstance(next_start, pe.StartAnimation)
    assert controller._run_frame()
    controller._on_animation_ended(client, pe.AnimationEnded(anim_id=start.anim_id))
    post.assert_called_once_with(event.EvtAnimationCompleted, client)
    controller._on_animation_ended(client, pe.AnimationEnded(anim_id=next_start.anim_id))
    assert post.call_count == 2


@pytest.mark.parametrize("moves_wheels", [False, True])
def test_maximum_clip_can_finish_after_playback_overhead(client: Client, moves_wheels: bool) -> None:
    controller = client.anim_controller
    num_frames = int(controller.MAX_ANIMATION_SECONDS * robot.FRAME_RATE)
    last_keyframe = round((num_frames - 3) * 1000 / robot.FRAME_RATE)
    first = pe.AnimBody(speed=20) if moves_wheels else pe.AnimHead()
    clip = anim.PreprocessedClip({0: [first], last_keyframe: [pe.AnimHead()]})
    with patch("cozmonaute.pycozmo_ext.robot_state.time.monotonic", return_value=10.0) as clock:
        report(client)
        client.play_anim_ppclip(clip)
        for frame in range(num_frames):
            # Simulate one buffer hold before the final frame can be sent.
            clock.return_value = 10 + frame / robot.FRAME_RATE
            if frame == num_frames - 1:
                clock.return_value += controller.STALL_TIMEOUT
            report(client)
            assert controller._run_frame()
        assert isinstance(sent(client)[-1], pe.EndAnimation)
        clock.return_value += (controller.LEAD_FRAMES + controller.LEAD_SLACK) / robot.FRAME_RATE
        report(client)
        assert controller._run_frame()
        start = next(pkt for pkt in sent(client) if isinstance(pkt, pe.StartAnimation))
        controller._on_animation_ended(client, pe.AnimationEnded(anim_id=start.anim_id))
        post = client.conn.post_event
        assert isinstance(post, Mock)
        post.assert_called_once_with(event.EvtAnimationCompleted, client)


def test_slow_playback_of_a_long_clip_is_not_cut_short(client: Client) -> None:
    controller = client.anim_controller
    with patch("cozmonaute.pycozmo_ext.robot_state.time.monotonic", return_value=10.0) as clock:
        client.play_anim_ppclip(anim.PreprocessedClip({0: [pe.AnimHead()], 20_000: [pe.AnimHead()]}))
        for frame in range(603):
            # 15 % slower than the nominal frame rate.
            clock.return_value = 10 + 1.15 * frame / robot.FRAME_RATE
            assert controller._run_frame()
        assert isinstance(sent(client)[-1], pe.EndAnimation)


def test_completed_wheel_animation_stops_wheels_but_not_head_and_lift(client: Client) -> None:
    report(client)
    client.play_anim_ppclip(anim.PreprocessedClip({0: [pe.AnimBody(speed=20), pe.AnimHead(duration_ms=5000)]}))
    controller = client.anim_controller
    for _ in range(3):
        assert controller._run_frame()
    start = next(pkt for pkt in sent(client) if isinstance(pkt, pe.StartAnimation))
    controller._on_animation_ended(client, pe.AnimationEnded(anim_id=start.anim_id))
    stop = sent(client)[-1]
    assert isinstance(stop, pe.DriveWheels)
    assert stop.lwheel_speed_mmps == stop.rwheel_speed_mmps == 0
    assert not any(isinstance(pkt, pe.StopAllMotors) for pkt in sent(client))


def test_playback_deadline_includes_joint_movement_after_its_frame(client: Client) -> None:
    controller = client.anim_controller
    with patch("cozmonaute.pycozmo_ext.robot_state.time.monotonic", return_value=10.0) as clock:
        client.play_anim_ppclip(anim.PreprocessedClip({0: [pe.AnimHead(duration_ms=5000)]}))
        for _ in range(3):
            assert controller._run_frame()
        start = next(pkt for pkt in sent(client) if isinstance(pkt, pe.StartAnimation))
        clock.return_value = 15.0
        assert controller._run_frame()
        controller._on_animation_ended(client, pe.AnimationEnded(anim_id=start.anim_id))
        post = client.conn.post_event
        assert isinstance(post, Mock)
        post.assert_called_once_with(event.EvtAnimationCompleted, client)


def test_wheel_animation_stops_when_its_caller_exits(client: Client) -> None:
    report(client)
    queued, finish = Event(), Event()

    def play() -> None:
        client.play_anim_ppclip(anim.PreprocessedClip({0: [pe.AnimBody(speed=20)]}))
        queued.set()
        finish.wait(timeout=2)

    owner = Thread(target=play)
    owner.start()
    try:
        assert queued.wait(timeout=1)
        assert client.anim_controller._run_frame()
        assert client.anim_controller._run_frame()
    finally:
        finish.set()
        owner.join(timeout=2)
    assert not owner.is_alive()
    report(client)
    assert not client.anim_controller._run_frame()
    assert [type(pkt) for pkt in sent(client)[-2:]] == [pe.EndAnimation, pe.StopAllMotors]


def test_supervised_wheel_animation_ignores_the_state_and_its_caller(client: Client) -> None:
    report(client, status=robot.RobotStatusFlag.IS_PICKED_UP | robot.RobotStatusFlag.CLIFF_DETECTED)
    clip = anim.PreprocessedClip({0: [pe.AnimBody(speed=20)]})
    with pytest.raises(exception.InvalidOperation):
        client.play_anim_ppclip(clip)
    caller = Thread(target=client.play_anim_ppclip, args=(clip,), kwargs={"supervised": True})
    caller.start()
    caller.join(timeout=2)
    controller = client.anim_controller
    for _ in range(2):
        assert controller._run_frame()
    assert any(isinstance(pkt, pe.AnimBody) and pkt.speed == 20 for pkt in sent(client))
    client.cancel_anim()
    assert [type(pkt) for pkt in sent(client)[-2:]] == [pe.EndAnimation, pe.StopAllMotors]


def test_supervised_wheel_animation_still_times_out(client: Client) -> None:
    with patch("cozmonaute.pycozmo_ext.robot_state.time.monotonic", return_value=10.0) as clock:
        client.play_anim_ppclip(anim.PreprocessedClip({0: [pe.AnimBody(speed=20)]}), supervised=True)
        assert client.anim_controller._run_frame()
        clock.return_value = 100.0
        assert not client.anim_controller._run_frame()
    assert [type(pkt) for pkt in sent(client)[-2:]] == [pe.EndAnimation, pe.StopAllMotors]
