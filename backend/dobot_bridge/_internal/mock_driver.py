"""In-process simulated Dobot Magician Lite driver for local testing and CI."""

from __future__ import annotations

import threading
import time

from .types import ArmPose, ArmState, MotionAbortedError, WorkspaceBounds


class MockSimDriver:
    """Workspace-bounded software arm simulator with E-stop preemption."""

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
        self._active_command: str | None = None

    def set_home_pose(self, pose: ArmPose) -> None:
        self._bounds.validate(pose)
        with self._lock:
            self._home_pose = pose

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

    def set_claw(self, closed: bool) -> None:
        with self._lock:
            self._claw_closed = bool(closed)

    def set_conveyor(self, running: bool) -> None:
        with self._lock:
            self._conveyor_running = bool(running)

    def stop(self) -> None:
        with self._lock:
            self._conveyor_running = False
            self._claw_closed = False

    def get_state(self) -> ArmState:
        with self._lock:
            return ArmState(
                pose=self._pose,
                claw_closed=self._claw_closed,
                conveyor_running=self._conveyor_running,
                sim=True,
                bridge_connected=False,
                driver_name="mock",
                busy=self._active_command is not None,
                active_command=self._active_command,
            )

    def close(self) -> None:
        self.stop()
