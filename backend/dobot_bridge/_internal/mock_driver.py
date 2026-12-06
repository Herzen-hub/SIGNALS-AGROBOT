"""In-process simulated Dobot Magician Lite driver for local testing and CI."""

from __future__ import annotations

import math
import threading
import time

from .types import ArmPose, ArmState, MotionAbortedError, WorkspaceBounds, WorkspaceError
from .versepy_driver import JOG_AXIS_CODES


class MockSimDriver:
    """Workspace-bounded software arm simulator with E-stop preemption and hold-to-jog."""

    def __init__(
        self,
        home_pose: ArmPose,
        bounds: WorkspaceBounds,
        move_duration_s: float = 0.18,
    ) -> None:
        self._home_pose = home_pose
        self._bounds = bounds
        self._bounds.validate(home_pose)
        self._move_duration_s = max(0.0, float(move_duration_s))

        self._lock = threading.Lock()
        self._pose = home_pose
        self._claw_closed = False
        self._conveyor_running = False
        self._speed_ratio = 100
        self._active_command: str | None = None
        self._jog_axis: str = "idle"
        self._jog_stop_event = threading.Event()
        self._jog_thread: threading.Thread | None = None

    @property
    def active_jog_axis(self) -> str:
        """Current active jog axis ('idle' when stopped)."""
        with self._lock:
            return self._jog_axis

    def set_home_pose(self, pose: ArmPose) -> None:
        self._bounds.validate(pose)
        with self._lock:
            self._home_pose = pose

    def set_speed(self, speed_ratio: int) -> None:
        ratio = int(speed_ratio)
        if not (10 <= ratio <= 100):
            raise ValueError("Speed ratio must be an integer between 10 and 100.")
        with self._lock:
            self._speed_ratio = ratio

    def _interpolate_to(
        self, target: ArmPose, abort_event: threading.Event, command_name: str
    ) -> None:
        self._bounds.validate(target)
        if abort_event.is_set():
            raise MotionAbortedError("Motion aborted by emergency stop.")

        with self._lock:
            start = self._pose
            self._active_command = command_name

        try:
            if self._move_duration_s <= 0.0:
                with self._lock:
                    if abort_event.is_set():
                        raise MotionAbortedError("Motion aborted by emergency stop.")
                    self._pose = target
                return

            steps = max(2, int(self._move_duration_s / 0.015))
            step_sleep = self._move_duration_s / steps
            for idx in range(1, steps + 1):
                if abort_event.is_set():
                    raise MotionAbortedError("Motion aborted by emergency stop.")
                frac = idx / steps
                interp = ArmPose(
                    x=start.x + (target.x - start.x) * frac,
                    y=start.y + (target.y - start.y) * frac,
                    z=start.z + (target.z - start.z) * frac,
                    r=start.r + (target.r - start.r) * frac,
                )
                with self._lock:
                    self._pose = interp
                time.sleep(step_sleep)
        finally:
            with self._lock:
                self._active_command = None

    def home(self, abort_event: threading.Event) -> None:
        with self._lock:
            target = self._home_pose
        self._interpolate_to(target, abort_event, "home")

    def move(
        self,
        x: float,
        y: float,
        z: float,
        r: float | None,
        abort_event: threading.Event,
    ) -> None:
        with self._lock:
            current_r = self._pose.r
        target = ArmPose(
            x=float(x),
            y=float(y),
            z=float(z),
            r=current_r if r is None else float(r),
        )
        self._interpolate_to(target, abort_event, "move")

    def jog(
        self,
        dx: float,
        dy: float,
        dz: float,
        abort_event: threading.Event,
    ) -> None:
        with self._lock:
            cur = self._pose
        target = ArmPose(
            x=cur.x + float(dx),
            y=cur.y + float(dy),
            z=cur.z + float(dz),
            r=cur.r,
        )
        self._interpolate_to(target, abort_event, "jog")

    def _stop_jog_hold_thread(self) -> None:
        self._jog_stop_event.set()
        thread = self._jog_thread
        if thread is not None and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=1.0)
        self._jog_thread = None
        with self._lock:
            self._jog_axis = "idle"
            if self._active_command and self._active_command.startswith("jog:"):
                self._active_command = None

    def _jog_hold_loop(self, axis: str) -> None:
        dt = 0.025
        while not self._jog_stop_event.is_set():
            with self._lock:
                scale = self._speed_ratio / 100.0
                linear_step = 120.0 * scale * dt
                rot_step = 90.0 * scale * dt
                cur = self._pose
                b = self._bounds
                if b.axis_block_reason(cur, axis) is not None:
                    self._jog_axis = "idle"
                    self._active_command = None
                    break
                nx, ny, nz, nr = cur.x, cur.y, cur.z, cur.r
                if axis == "x+":
                    nx = min(b.x_max, cur.x + linear_step)
                elif axis == "x-":
                    nx = max(b.x_min, cur.x - linear_step)
                elif axis == "y+":
                    ny = min(b.y_max, cur.y + linear_step)
                elif axis == "y-":
                    ny = max(b.y_min, cur.y - linear_step)
                elif axis == "z+" or axis == "j3+":
                    nz = min(b.z_max, cur.z + linear_step)
                elif axis == "z-" or axis == "j3-":
                    nz = max(b.z_min, cur.z - linear_step)
                elif axis == "r+" or axis == "j4+":
                    nr = min(b.r_max, cur.r + rot_step)
                elif axis == "r-" or axis == "j4-":
                    nr = max(b.r_min, cur.r - rot_step)
                elif axis in ("j1+", "j1-"):
                    radius = math.hypot(cur.x, cur.y)
                    cur_deg = math.degrees(math.atan2(cur.y, cur.x))
                    delta = rot_step if axis == "j1+" else -rot_step
                    next_deg = max(-135.0, min(135.0, cur_deg + delta))
                    rad = math.radians(next_deg)
                    nx = radius * math.cos(rad)
                    ny = radius * math.sin(rad)
                elif axis in ("j2+", "j2-"):
                    radius = math.hypot(cur.x, cur.y)
                    angle = math.atan2(cur.y, cur.x)
                    next_reach = (
                        min(b.radius_max, radius + linear_step)
                        if axis == "j2+"
                        else max(b.radius_min, radius - linear_step)
                    )
                    nx = next_reach * math.cos(angle)
                    ny = next_reach * math.sin(angle)
                # Guard against IEEE-754 float overshoot on exact radial boundaries.
                new_r = math.hypot(nx, ny)
                if new_r > b.radius_max and math.hypot(cur.x, cur.y) <= b.radius_max:
                    shrink = (b.radius_max - 1e-6) / new_r
                    nx *= shrink
                    ny *= shrink
                elif 0 < new_r < b.radius_min and math.hypot(cur.x, cur.y) >= b.radius_min:
                    grow = (b.radius_min + 1e-6) / new_r
                    nx *= grow
                    ny *= grow
                nxt = ArmPose(nx, ny, nz, nr)
                try:
                    b.validate(nxt)
                except WorkspaceError:
                    self._jog_axis = "idle"
                    self._active_command = None
                    break
                self._pose = nxt
                if nxt == cur:
                    self._jog_axis = "idle"
                    self._active_command = None
                    break
            self._jog_stop_event.wait(timeout=dt)

    def jog_hold(self, axis: str, is_joint: bool = False) -> None:
        del is_joint
        normalized = axis.strip().lower()
        if normalized not in JOG_AXIS_CODES:
            raise ValueError(f"Unsupported jog axis '{axis}'.")
        if normalized == "idle":
            self._stop_jog_hold_thread()
            return
        with self._lock:
            if self._jog_axis == normalized and self._jog_thread and self._jog_thread.is_alive():
                return
            reason = self._bounds.axis_block_reason(self._pose, normalized)
            if reason is not None:
                raise WorkspaceError(reason)
        self._stop_jog_hold_thread()
        self._jog_stop_event.clear()
        with self._lock:
            self._jog_axis = normalized
            self._active_command = f"jog:{normalized}"
        self._jog_thread = threading.Thread(
            target=self._jog_hold_loop,
            args=(normalized,),
            name="mock-jog-hold",
            daemon=True,
        )
        self._jog_thread.start()

    def set_claw(self, closed: bool) -> None:
        with self._lock:
            self._claw_closed = bool(closed)

    def set_conveyor(self, running: bool) -> None:
        with self._lock:
            self._conveyor_running = bool(running)

    def stop(self) -> None:
        self._stop_jog_hold_thread()
        with self._lock:
            self._conveyor_running = False
            self._claw_closed = False

    def get_state(self) -> ArmState:
        with self._lock:
            j1 = (
                math.degrees(math.atan2(self._pose.y, self._pose.x))
                if (self._pose.x != 0.0 or self._pose.y != 0.0)
                else 0.0
            )
            return ArmState(
                pose=self._pose,
                claw_closed=self._claw_closed,
                conveyor_running=self._conveyor_running,
                sim=True,
                bridge_connected=False,
                driver_name="mock",
                busy=self._active_command is not None,
                active_command=self._active_command,
                speed_ratio=self._speed_ratio,
                joints=(round(j1, 2), 0.0, 0.0, round(self._pose.r, 2)),
            )

    def close(self) -> None:
        self.stop()
