"""HTTP poll/ack bridge driver for DobotLab Virtual Simulation (VersePy)."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
import threading
import time
import uuid

from .types import (
    ArmPose,
    ArmState,
    BridgeDisconnectedError,
    MotionAbortedError,
    WorkspaceBounds,
)


@dataclass
class _PendingCommand:
    cmd_id: str
    payload: dict[str, object]
    done: threading.Event = field(default_factory=threading.Event)
    error: str | None = None


class VersePyBridgeDriver:
    """Queues arm commands for DobotLab's VersePy loop and tracks live telemetry."""

    def __init__(
        self,
        home_pose: ArmPose,
        bounds: WorkspaceBounds,
        heartbeat_timeout_s: float = 5.0,
        command_timeout_s: float = 15.0,
    ) -> None:
        self._home_pose = home_pose
        self._bounds = bounds
        self._bounds.validate(home_pose)
        self._heartbeat_timeout_s = float(heartbeat_timeout_s)
        self._command_timeout_s = float(command_timeout_s)

        self._cond = threading.Condition()
        self._queue: deque[_PendingCommand] = deque()
        self._pending: dict[str, _PendingCommand] = {}
        self._last_heartbeat: float | None = None

        self._pose = home_pose
        self._claw_closed = False
        self._conveyor_running = False

    def _is_connected_locked(self) -> bool:
        if self._last_heartbeat is None:
            return False
        return (time.monotonic() - self._last_heartbeat) <= self._heartbeat_timeout_s

    def _dispatch_command(
        self,
        payload: dict[str, object],
        abort_event: threading.Event | None = None,
        wait_for_ack: bool = True,
    ) -> None:
        cmd_id = uuid.uuid4().hex[:12]
        full_payload = {"id": cmd_id, **payload}
        pending = _PendingCommand(cmd_id=cmd_id, payload=full_payload)

        with self._cond:
            if not self._is_connected_locked():
                raise BridgeDisconnectedError(
                    "DobotLab Virtual Simulation is not connected. Open simulation/Mango sorting arm.versepy in DobotLab and click Run program."
                )
            self._queue.append(pending)
            self._pending[cmd_id] = pending
            self._cond.notify_all()

        if not wait_for_ack:
            return

        deadline = time.monotonic() + self._command_timeout_s
        while not pending.done.is_set():
            if abort_event is not None and abort_event.is_set():
                with self._cond:
                    self._pending.pop(cmd_id, None)
                raise MotionAbortedError("Motion aborted by emergency stop.")
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                with self._cond:
                    self._pending.pop(cmd_id, None)
                raise TimeoutError(
                    f"Timed out waiting for DobotLab to execute command '{payload.get('cmd')}'."
                )
            pending.done.wait(timeout=min(0.05, remaining))

        with self._cond:
            self._pending.pop(cmd_id, None)
        if pending.error:
            raise RuntimeError(f"DobotLab command error: {pending.error}")

    def poll_next_command(self, timeout_s: float = 0.5) -> dict[str, object] | None:
        """Called by DobotLab VersePy script to fetch the next queued command."""
        deadline = time.monotonic() + max(0.0, float(timeout_s))
        with self._cond:
            self._last_heartbeat = time.monotonic()
            while not self._queue:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return None
                self._cond.wait(timeout=remaining)
            item = self._queue.popleft()
            return dict(item.payload)

    def report_state(
        self,
        pose: dict[str, float] | None = None,
        claw_closed: bool | None = None,
        conveyor_running: bool | None = None,
        ack_cmd_id: str | None = None,
        error: str | None = None,
    ) -> ArmState:
        """Called by DobotLab VersePy script to report pose updates and command acks."""
        with self._cond:
            self._last_heartbeat = time.monotonic()
            if pose is not None:
                self._pose = ArmPose(
                    x=float(pose.get("x", self._pose.x)),
                    y=float(pose.get("y", self._pose.y)),
                    z=float(pose.get("z", self._pose.z)),
                    r=float(pose.get("r", self._pose.r)),
                )
            if claw_closed is not None:
                self._claw_closed = bool(claw_closed)
            if conveyor_running is not None:
                self._conveyor_running = bool(conveyor_running)

            if ack_cmd_id and ack_cmd_id in self._pending:
                pending = self._pending[ack_cmd_id]
                pending.error = error
                pending.done.set()

            return ArmState(
                pose=self._pose,
                claw_closed=self._claw_closed,
                conveyor_running=self._conveyor_running,
                sim=True,
                bridge_connected=True,
                driver_name="versepy",
            )

    def home(self, abort_event: threading.Event) -> None:
        self._dispatch_command(
            {
                "cmd": "home",
                "x": self._home_pose.x,
                "y": self._home_pose.y,
                "z": self._home_pose.z,
                "r": self._home_pose.r,
            },
            abort_event=abort_event,
        )
        with self._cond:
            self._pose = self._home_pose

    def move(
        self,
        x: float,
        y: float,
        z: float,
        r: float | None,
        abort_event: threading.Event,
    ) -> None:
        with self._cond:
            current_r = self._pose.r
        target = ArmPose(
            x=float(x),
            y=float(y),
            z=float(z),
            r=current_r if r is None else float(r),
        )
        self._bounds.validate(target)
        self._dispatch_command(
            {
                "cmd": "move",
                "ptp_mode": 0,
                "x": target.x,
                "y": target.y,
                "z": target.z,
                "r": target.r,
            },
            abort_event=abort_event,
        )
        with self._cond:
            self._pose = target

    def jog(
        self,
        dx: float,
        dy: float,
        dz: float,
        abort_event: threading.Event,
    ) -> None:
        with self._cond:
            cur = self._pose
        target = ArmPose(
            x=cur.x + float(dx),
            y=cur.y + float(dy),
            z=cur.z + float(dz),
            r=cur.r,
        )
        self._bounds.validate(target)
        self._dispatch_command(
            {
                "cmd": "move",
                "ptp_mode": 1,
                "x": target.x,
                "y": target.y,
                "z": target.z,
                "r": target.r,
            },
            abort_event=abort_event,
        )
        with self._cond:
            self._pose = target

    def set_claw(self, closed: bool) -> None:
        flag = bool(closed)
        self._dispatch_command({"cmd": "claw", "closed": flag})
        with self._cond:
            self._claw_closed = flag

    def set_conveyor(self, running: bool) -> None:
        flag = bool(running)
        with self._cond:
            if not self._is_connected_locked():
                self._conveyor_running = flag
                return
        self._dispatch_command(
            {"cmd": "conveyor", "running": flag, "speed": 50.0 if flag else 0.0}
        )
        with self._cond:
            self._conveyor_running = flag

    def stop(self) -> None:
        with self._cond:
            self._queue.clear()
            for pending in self._pending.values():
                pending.error = "Emergency stop triggered"
                pending.done.set()
            self._conveyor_running = False
            self._claw_closed = False
            if self._is_connected_locked():
                cmd_id = uuid.uuid4().hex[:12]
                urgent = _PendingCommand(cmd_id=cmd_id, payload={"id": cmd_id, "cmd": "stop"})
                self._queue.appendleft(urgent)
                self._cond.notify_all()

    def get_state(self) -> ArmState:
        with self._cond:
            return ArmState(
                pose=self._pose,
                claw_closed=self._claw_closed,
                conveyor_running=self._conveyor_running,
                sim=True,
                bridge_connected=self._is_connected_locked(),
                driver_name="versepy",
            )

    def close(self) -> None:
        self.stop()
