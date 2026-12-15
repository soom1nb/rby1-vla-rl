"""UPC device I/O. Attach to prepared hardware without powering, homing or moving it."""

import json
import time
from contextlib import ExitStack, contextmanager

import numpy as np

from ..data.record_with_stages import cameras_arg
from ..executor.episode_runner import EndAttempt, Invalidated, Observation
from ..executor.kinematics import finite
from ..safety.checks import Rejected, SystemFault
from ..tools.record_pairs import connect_reader

PERIOD = 1 / 30


def build_command(sdk, model, target):
    from lerobot_robot_rby1.command_builders import build_limb_command
    from lerobot_robot_rby1.constants import (
        LEFT_ARM_Q_MAX,
        LEFT_ARM_Q_MIN,
        RIGHT_ARM_Q_MAX,
        RIGHT_ARM_Q_MIN,
    )

    target = finite(target, (16,))
    lo, hi = (
        np.r_[RIGHT_ARM_Q_MIN, LEFT_ARM_Q_MIN, 0, 0],
        np.r_[RIGHT_ARM_Q_MAX, LEFT_ARM_Q_MAX, 1, 1],
    )
    if np.any((target < lo) | (target > hi)):
        raise Rejected("Target outside RB-Y1 plugin bounds")
    body = sdk.BodyComponentBasedCommandBuilder()
    for setter, indices, q in (
        (body.set_right_arm_command, model.right, target[:7]),
        (body.set_left_arm_command, model.left, target[7:14]),
    ):
        setter(
            build_limb_command(
                sdk,
                position=q,
                minimum_time=PERIOD,
                use_impedance=False,
                hold_time=1.0,
                velocity_limit=model.dyn.get_limit_qdot_upper(model.state)[indices],
                acceleration_limit=model.dyn.get_limit_qddot_upper(model.state)[
                    indices
                ],
            )
        )
    return sdk.RobotCommandBuilder().set_command(
        sdk.ComponentBasedCommandBuilder().set_body_command(body)
    )


def read_motors(values):
    if values is None or len(values) != 2 or set(dict(values)) != {0, 1}:
        raise SystemFault("Missing gripper feedback")
    return finite([dict(values)[i] for i in (0, 1)], (2,))


def attach_bus(sdk):
    from lerobot_robot_rby1.constants import GRIPPER_BAUD_RATE
    from rby1_sdk import upc

    bus = sdk.DynamixelBus(upc.GripperDeviceName)
    if not bus.open_port() or not bus.set_baud_rate(GRIPPER_BAUD_RATE):
        raise ConnectionError("Gripper bus unavailable")
    if not all(bus.ping(i) for i in (0, 1)):
        raise ConnectionError("Missing gripper motor")
    if np.any(
        read_motors(bus.group_fast_sync_read_torque_enable([0, 1])) != 1
    ) or np.any(
        read_motors(bus.group_fast_sync_read_operating_mode([0, 1], False))
        != sdk.DynamixelBus.CurrentBasedPositionControlMode
    ):
        raise Rejected(
            "Grippers must already be prepared in current-based position mode"
        )
    return bus


def capture_rgb(cameras, last, timeout):
    images, times = {}, {}
    deadline = time.monotonic() + timeout
    for name, camera in cameras.items():
        while True:
            with camera.frame_lock:
                ts = camera.latest_timestamp
                if ts is not None and ts > last.get(name, -np.inf):
                    now = time.monotonic()
                    age = time.perf_counter() - ts
                    frame = camera.latest_color_frame.copy()
                    break
            if time.monotonic() >= deadline:
                raise SystemFault("No fresh camera frame: " + name)
            time.sleep(0.001)
        shape = (480, 640, 3) if name == "front" else (640, 480, 3)
        if not 0 <= age < timeout or frame.shape != shape or frame.dtype != np.uint8:
            raise SystemFault("Stale or invalid camera frame: " + name)
        last[name], images[name], times[name] = ts, frame, now - age
    return images, min(times.values())


@contextmanager
def devices(cfg, model, site):
    import rby1_sdk as sdk
    from lerobot.cameras.configs import Cv2Rotation
    from lerobot.cameras.realsense.camera_realsense import RealSenseCamera
    from lerobot.cameras.realsense.configuration_realsense import RealSenseCameraConfig

    layout = json.loads(cameras_arg(cfg, False).split("=", 1)[1])
    with ExitStack() as stack:
        robot = stack.enter_context(connect_reader(cfg["robot"]["address"]))
        cameras = {}
        for name, spec in layout.items():
            spec.pop("type")
            spec["rotation"] = Cv2Rotation(spec["rotation"])
            cam = RealSenseCamera(RealSenseCameraConfig(**spec))
            cam.connect()
            stack.callback(cam.disconnect)
            cameras[name] = cam
        bus = attach_bus(sdk)
        hardware = Hardware(sdk, robot, cameras, bus, model, site)
        try:
            yield hardware
        finally:
            hardware.bus = None


class Hardware:
    def __init__(self, sdk, robot, cameras, bus, model, site):
        self.sdk, self.robot, self.cameras, self.bus = sdk, robot, cameras, bus
        self.site, self.model = site, model
        self.frames, self.last_state = {}, -np.inf

    def check_controller(self, *, idle=False):
        cm = self.robot.get_control_manager_state()
        status = self.sdk.ControlManagerState
        if cm.state != status.State.Enabled or (
            idle and cm.control_state != status.ControlState.Idle
        ):
            raise SystemFault("Controller unavailable or another controller is active")

    def read(self):
        images, oldest = capture_rgb(
            self.cameras, self.frames, self.site.limits.max_age
        )
        start = time.monotonic()
        state = self.robot.get_state()
        stamp = state.timestamp
        stamp = float(stamp.timestamp() if hasattr(stamp, "timestamp") else stamp)
        if not np.isfinite(stamp) or stamp <= self.last_state:
            raise SystemFault("SDK state not advancing")
        self.last_state = stamp
        arms = self.model.arms
        if not np.all(np.asarray(state.is_ready, dtype=bool)[arms]):
            raise SystemFault("Arm not ready")
        q, torque, gravity, current = (
            finite(getattr(state, k), (26,)).copy()
            for k in ("position", "torque", "gravity", "current")
        )
        enc = read_motors(self.bus.group_fast_sync_read_encoder([0, 1]))
        span = self.site.closed_rad - self.site.open_rad
        grip = (self.site.closed_rad - enc) / span
        if np.any((grip < 0) | (grip > 1)):
            raise SystemFault("Gripper outside calibrated range")
        return Observation(
            np.r_[q[arms], grip].astype(np.float32),
            images,
            q,
            torque,
            gravity,
            current,
            min(start, oldest),
        )


class Live:
    """One attempt. The only motion writes are in step(), after both checks."""

    is_mock = False

    def __init__(self, hw, watchdog, keys):
        self.hw, self.watchdog, self.keys = hw, watchdog, keys
        self.allow_real = hw.site.allow_real
        self.stream = self.previous = self.obs = None
        self.last_send = -np.inf
        self.stopped = False
        self.safety_stop = False
        self.trace = []

    def arm(self, cfg):
        self.hw.site.check_actor(cfg)
        if not self.allow_real or self.stopped or self.keys.decision:
            raise Rejected("Session unavailable")
        self.hw.check_controller(idle=True)
        self.watchdog.arm()
        self.watchdog.require()

    def watchdog_active(self):
        if self.keys.decision == "x" and self.watchdog.status.value != -1:
            raise Invalidated()
        self.watchdog.require()
        return not self.stopped

    def observe(self):
        self.watchdog.require()
        self.hw.check_controller()
        self.obs = self.hw.read()
        self.watchdog.beat()
        return self.obs

    def guard(self):
        if self.keys.decision:
            raise EndAttempt(self.keys.decision)
        if self.stopped or not self.allow_real or self.obs is None:
            raise Rejected("Inactive attempt")
        self.watchdog.require()
        if not 0 <= time.monotonic() - self.obs.timestamp < self.hw.site.limits.max_age:
            raise SystemFault("Expired before transmission")

    def step(self, command):
        # Never issue a burst to catch up after blocking inference.
        time.sleep(max(0, self.last_send + PERIOD - time.monotonic()))
        self.guard()
        h, s = self.hw, self.hw.site
        cmd = build_command(h.sdk, h.model, command)
        previous = self.previous if self.previous is not None else self.obs.state
        if np.any(np.abs(command[14:] - previous[14:]) > s.max_step):
            raise Rejected("Gripper target jump")
        enc = s.closed_rad - command[14:] * (s.closed_rad - s.open_rad)
        if self.stream is None:
            h.check_controller(idle=True)
            self.stream = h.robot.create_command_stream(priority=1)
        self.guard()
        self.last_send = time.monotonic()
        feedback = self.stream.send_command(cmd, timeout_ms=s.timeout_ms)
        if not feedback.valid or feedback.status not in (
            h.sdk.RobotCommandFeedback.Status.Initializing,
            h.sdk.RobotCommandFeedback.Status.Running,
        ):
            raise SystemFault("Arm command not acknowledged")
        # If interrupted between writes, the partially applied target is invalid.
        if self.keys.decision in ("x", "F8") or self.stopped:
            raise SystemFault("Interrupted arm/gripper write")
        try:
            self.watchdog.require()
        except Rejected as exc:
            raise SystemFault("Partial arm/gripper write") from exc
        if self.keys.decision in ("x", "F8") or self.stopped:
            raise SystemFault("Interrupted before gripper write")
        h.bus.group_sync_write_send_position(list(enumerate(enc.tolist())))
        self.previous = command.copy()
        before = self.obs
        try:
            obs = self.observe()
        except Rejected as exc:
            raise SystemFault("No valid post-command observation") from exc
        self.trace.append(
            [
                before.timestamp,
                self.last_send,
                obs.timestamp,
                *obs.q,
                *obs.torque,
                *obs.current,
                *obs.gravity,
            ]
        )
        return self.previous.copy(), obs, self.keys.decision

    def stop(self):
        if self.stopped:
            return
        self.stopped = True
        try:
            if self.stream is not None:
                try:
                    self.stream.cancel()
                finally:
                    if not self.hw.robot.cancel_control():
                        raise SystemFault("SDK did not confirm control cancellation")
        finally:
            try:
                self.watchdog.close()
            finally:
                self.safety_stop |= (
                    self.watchdog.status.value == -1 or self.keys.decision == "F8"
                )
