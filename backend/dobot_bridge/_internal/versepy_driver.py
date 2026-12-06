"""HTTP poll/ack bridge driver for DobotLab Virtual Simulation (VersePy)."""

from __future__ import annotations

from collections import deque
from collections.abc import Callable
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
    WorkspaceError,
)

# Official Dobot Magician Lite SetJOGCmd command codes (verified in DobotLab JS).
JOG_AXIS_CODES: dict[str, int] = {
    "idle": 0,
    "x+": 1,
    "x-": 2,
    "y+": 3,
    "y-": 4,
    "z+": 5,
    "z-": 6,
    "r+": 7,
    "r-": 8,
}

# Dobot Magician Lite PTP mode 2 = MOVL (straight-line Cartesian interpolation).
_PTP_MODE_MOVL = 2


@dataclass
class _PendingCommand:
    cmd_id: str
    payload: dict[str, object]
    done: threading.Event = field(default_factory=threading.Event)
    error: str | None = None
    aborted: bool = False
    ack_pose: ArmPose | None = None


class VersePyBridgeDriver:
    """Queues arm commands for DobotLab's bridge loop with out-of-band heartbeat/E-stop."""

    def __init__(
        self,
        home_pose: ArmPose,
        bounds: WorkspaceBounds,
        heartbeat_timeout_s: float = 6.0,
        command_timeout_s: float = 20.0,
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

        self._active_cmd_id: str | None = None
        self._active_cmd_name: str | None = None
        self._active_cmd_started: float | None = None
        self._active_jog_axis: str = "idle"
        self._active_jog_is_joint: bool = False

        self._estop_seq = 0
        self._estop_acked_seq = 0
        self._estop_pending = False
        self._closed = False

        self._pose = home_pose
        self._claw_closed = False
        self._conveyor_running = False
        self._speed_ratio = 100
        self._state_callbacks: list[Callable[[], None]] = []

    def add_state_callback(self, callback: Callable[[], None]) -> None:
        """Register a listener invoked whenever bridge telemetry or liveness changes."""
        with self._cond:
            self._state_callbacks.append(callback)

    def _notify_callbacks(self) -> None:
        with self._cond:
            callbacks = list(self._state_callbacks)
        for cb in callbacks:
            try:
                cb()
            except Exception:
                pass

    def set_home_pose(self, pose: ArmPose) -> None:
        """Update the configured Home pose after validating workspace bounds."""
        self._bounds.validate(pose)
        with self._cond:
            self._home_pose = pose
        self._notify_callbacks()

    def set_speed(self, speed_ratio: int) -> None:
        """Configure Dobot JOG/PTP velocity and acceleration ratio (10..100%)."""
        ratio = int(speed_ratio)
        if not (10 <= ratio <= 100):
            raise ValueError("Speed ratio must be an integer between 10 and 100.")
        with self._cond:
            self._speed_ratio = ratio
            if self._is_connected_locked():
                cmd_id = uuid.uuid4().hex[:12]
                item = _PendingCommand(
                    cmd_id=cmd_id,
                    payload={"id": cmd_id, "cmd": "speed", "ratio": ratio},
                )
                self._queue.append(item)
                self._cond.notify_all()
        self._notify_callbacks()

    def _is_connected_locked(self) -> bool:
        if self._last_heartbeat is None:
            return False
        now = time.monotonic()
        if (now - self._last_heartbeat) <= self._heartbeat_timeout_s:
            return True
        if (
            self._active_cmd_id is not None
            and self._active_cmd_started is not None
            and (now - self._active_cmd_started) <= self._command_timeout_s
        ):
            return True
        return False

    def _at_bound_for_axis_locked(self, axis: str) -> str | None:
        p = self._pose
        b = self._bounds
        if axis == "x+" and p.x >= b.x_max:
            return f"X is already at upper workspace bound ({b.x_max}mm)."
        if axis == "x-" and p.x <= b.x_min:
            return f"X is already at lower workspace bound ({b.x_min}mm)."
        if axis == "y+" and p.y >= b.y_max:
            return f"Y is already at upper workspace bound ({b.y_max}mm)."
        if axis == "y-" and p.y <= b.y_min:
            return f"Y is already at lower workspace bound ({b.y_min}mm)."
        if axis == "z+" and p.z >= b.z_max:
            return f"Z is already at upper workspace bound ({b.z_max}mm)."
        if axis == "z-" and p.z <= b.z_min:
            return f"Z is already at lower workspace bound ({b.z_min}mm)."
        if axis == "r+" and p.r >= b.r_max:
            return f"R is already at upper rotation bound ({b.r_max}deg)."
        if axis == "r-" and p.r <= b.r_min:
            return f"R is already at lower rotation bound ({b.r_min}deg)."
        return None

    def _apply_telemetry_locked(
        self,
        pose: dict[str, float] | None,
        claw_closed: bool | None,
        conveyor_running: bool | None,
    ) -> bool:
        changed = False
        if pose is not None:
            new_pose = ArmPose(
                x=float(pose.get("x", self._pose.x)),
                y=float(pose.get("y", self._pose.y)),
                z=float(pose.get("z", self._pose.z)),
                r=float(pose.get("r", self._pose.r)),
            )
            if new_pose != self._pose:
                self._pose = new_pose
                changed = True
        if claw_closed is not None:
            flag = bool(claw_closed)
            if flag != self._claw_closed:
                self._claw_closed = flag
                changed = True
        if conveyor_running is not None:
            flag = bool(conveyor_running)
            if flag != self._conveyor_running:
                self._conveyor_running = flag
                changed = True
        return changed

    def _enqueue_jog_idle_locked(self) -> None:
        self._active_jog_axis = "idle"
        self._active_jog_is_joint = False
        if self._is_connected_locked():
            cmd_id = uuid.uuid4().hex[:12]
            item = _PendingCommand(
                cmd_id=cmd_id,
                payload={
                    "id": cmd_id,
                    "cmd": "jog_hold",
                    "axis": "idle",
                    "code": 0,
                    "is_joint": False,
                },
            )
            self._queue.appendleft(item)
            self._cond.notify_all()

    def _dispatch_command(
        self,
        payload: dict[str, object],
        abort_event: threading.Event | None = None,
        wait_for_ack: bool = True,
        urgent: bool = False,
    ) -> ArmPose | None:
        cmd_id = uuid.uuid4().hex[:12]
        full_payload = {"id": cmd_id, **payload}
        pending = _PendingCommand(cmd_id=cmd_id, payload=full_payload)

        with self._cond:
            if not self._is_connected_locked():
                raise BridgeDisconnectedError(
                    "DobotLab Virtual Simulation is not connected. Import simulation/mango_sorting_arm.py in DobotLab and click Run program."
                )
            if urgent:
                self._queue.appendleft(pending)
            else:
                self._queue.append(pending)
            if wait_for_ack:
                self._pending[cmd_id] = pending
            self._cond.notify_all()

        if not wait_for_ack:
            return None

        deadline = time.monotonic() + self._command_timeout_s
        while not pending.done.is_set():
            if abort_event is not None and abort_event.is_set():
                with self._cond:
                    self._pending.pop(cmd_id, None)
                    if self._active_cmd_id == cmd_id:
                        self._active_cmd_id = None
                        self._active_cmd_name = None
                        self._active_cmd_started = None
                self._notify_callbacks()
                raise MotionAbortedError("Motion aborted by emergency stop.")
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                with self._cond:
                    self._pending.pop(cmd_id, None)
                    if self._active_cmd_id == cmd_id:
                        self._active_cmd_id = None
                        self._active_cmd_name = None
                        self._active_cmd_started = None
                self._notify_callbacks()
                raise TimeoutError(
                    f"Timed out waiting for DobotLab to execute command '{payload.get('cmd')}'."
                )
            pending.done.wait(timeout=min(0.05, remaining))

        with self._cond:
            self._pending.pop(cmd_id, None)
        if pending.aborted or (abort_event is not None and abort_event.is_set()):
            raise MotionAbortedError("Motion aborted by emergency stop.")
        if pending.error:
            raise RuntimeError(f"DobotLab command error: {pending.error}")
        return pending.ack_pose

    def record_heartbeat(
        self,
        pose: dict[str, float] | None = None,
        claw_closed: bool | None = None,
        conveyor_running: bool | None = None,
        ack_estop_seq: int | None = None,
        wait_s: float = 0.0,
    ) -> dict[str, object]:
        """Keep the bridge alive during long moves and deliver out-of-band E-stop flags."""
        changed = False
        with self._cond:
            was_connected = self._is_connected_locked()
            self._last_heartbeat = time.monotonic()
            if not was_connected:
                changed = True
            if self._apply_telemetry_locked(pose, claw_closed, conveyor_running):
                changed = True
                if (
                    self._active_jog_axis != "idle"
                    and not self._active_jog_is_joint
                    and self._at_bound_for_axis_locked(self._active_jog_axis) is not None
                ):
                    self._enqueue_jog_idle_locked()
            if ack_estop_seq is not None:
                seq_val = int(ack_estop_seq)
                if seq_val >= self._estop_seq:
                    self._estop_acked_seq = max(self._estop_acked_seq, seq_val)
                    if self._estop_pending:
                        self._estop_pending = False
                        changed = True
            should_wait = wait_s > 0.0 and not self._estop_pending and not self._closed

        if changed:
            self._notify_callbacks()

        if should_wait:
            deadline = time.monotonic() + float(wait_s)
            with self._cond:
                while not self._estop_pending and not self._closed:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        break
                    self._cond.wait(timeout=remaining)
                self._last_heartbeat = time.monotonic()

        with self._cond:
            return {
                "ok": True,
                "bridgeConnected": True,
                "estopPending": self._estop_pending,
                "estopSeq": self._estop_seq,
                "busy": self._active_cmd_id is not None or self._active_jog_axis != "idle",
                "activeCommand": self._active_cmd_name
                or (f"jog:{self._active_jog_axis}" if self._active_jog_axis != "idle" else None),
            }

    def poll_next_command(
        self,
        timeout_s: float = 0.5,
        pose: dict[str, float] | None = None,
    ) -> dict[str, object] | None:
        """Called by DobotLab bridge script to long-poll the next queued command."""
        deadline = time.monotonic() + max(0.0, float(timeout_s))
        notify = False
        result: dict[str, object] | None = None

        with self._cond:
            was_connected = self._is_connected_locked()
            self._last_heartbeat = time.monotonic()
            if not was_connected:
                notify = True

            if pose is not None and self._apply_telemetry_locked(pose, None, None):
                notify = True
                if (
                    self._active_jog_axis != "idle"
                    and not self._active_jog_is_joint
                    and self._at_bound_for_axis_locked(self._active_jog_axis) is not None
                ):
                    self._enqueue_jog_idle_locked()

        if notify:
            self._notify_callbacks()
            notify = False

        with self._cond:
            while not self._queue and not self._closed:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    self._last_heartbeat = time.monotonic()
                    break
                self._cond.wait(timeout=remaining)

            if self._queue:
                item = self._queue.popleft()
                self._last_heartbeat = time.monotonic()
                cmd_name = str(item.payload.get("cmd", ""))
                if cmd_name not in {"stop", "jog_hold", "speed"}:
                    self._active_cmd_id = item.cmd_id
                    self._active_cmd_name = cmd_name
                    self._active_cmd_started = self._last_heartbeat
                    notify = True
                result = dict(item.payload)

        if notify:
            self._notify_callbacks()
        return result

    def report_state(
        self,
        pose: dict[str, float] | None = None,
        claw_closed: bool | None = None,
        conveyor_running: bool | None = None,
        ack_cmd_id: str | None = None,
        ack_estop_seq: int | None = None,
        error: str | None = None,
    ) -> ArmState:
        """Called by DobotLab bridge script to report pose updates and command acks."""
        notify = False
        with self._cond:
            was_connected = self._is_connected_locked()
            self._last_heartbeat = time.monotonic()
            if not was_connected:
                notify = True

            if self._apply_telemetry_locked(pose, claw_closed, conveyor_running):
                notify = True
                if (
                    self._active_jog_axis != "idle"
                    and not self._active_jog_is_joint
                    and self._at_bound_for_axis_locked(self._active_jog_axis) is not None
                ):
                    self._enqueue_jog_idle_locked()

            if ack_estop_seq is not None:
                seq_val = int(ack_estop_seq)
                if seq_val >= self._estop_seq:
                    self._estop_acked_seq = max(self._estop_acked_seq, seq_val)
                    self._estop_pending = False
                    notify = True

            if ack_cmd_id:
                if ack_cmd_id == self._active_cmd_id:
                    self._active_cmd_id = None
                    self._active_cmd_name = None
                    self._active_cmd_started = None
                    notify = True
                if ack_cmd_id in self._pending:
                    pending = self._pending[ack_cmd_id]
                    if pose is not None:
                        pending.ack_pose = self._pose
                    pending.error = error
                    pending.done.set()

            state = ArmState(
                pose=self._pose,
                claw_closed=self._claw_closed,
                conveyor_running=self._conveyor_running,
                sim=True,
                bridge_connected=True,
                driver_name="versepy",
                busy=self._active_cmd_id is not None or self._active_jog_axis != "idle",
                active_command=self._active_cmd_name
                or (f"jog:{self._active_jog_axis}" if self._active_jog_axis != "idle" else None),
                speed_ratio=self._speed_ratio,
            )

        if notify:
            self._notify_callbacks()
        return state

    def home(self, abort_event: threading.Event) -> None:
        with self._cond:
            hp = self._home_pose
        ack_pose = self._dispatch_command(
            {
                "cmd": "home",
                "x": hp.x,
                "y": hp.y,
                "z": hp.z,
                "r": hp.r,
            },
            abort_event=abort_event,
        )
        if ack_pose is None:
            with self._cond:
                self._pose = hp
        self._notify_callbacks()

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
        ack_pose = self._dispatch_command(
            {
                "cmd": "move",
                "ptp_mode": _PTP_MODE_MOVL,
                "x": target.x,
                "y": target.y,
                "z": target.z,
                "r": target.r,
            },
            abort_event=abort_event,
        )
        if ack_pose is None:
            with self._cond:
                self._pose = target
        self._notify_callbacks()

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
        # Use MOVL (ptp_mode=2) so single-axis jogs travel in a straight Cartesian line without joint-space arc drift.
        ack_pose = self._dispatch_command(
            {
                "cmd": "move",
                "ptp_mode": _PTP_MODE_MOVL,
                "x": target.x,
                "y": target.y,
                "z": target.z,
                "r": target.r,
            },
            abort_event=abort_event,
        )
        if ack_pose is None:
            with self._cond:
                self._pose = target
        self._notify_callbacks()

    def jog_hold(self, axis: str, is_joint: bool = False) -> None:
        """Start or stop continuous Cartesian/Joint hold-to-jog via SetJOGCmd."""
        normalized = axis.strip().lower()
        if normalized not in JOG_AXIS_CODES:
            allowed = ", ".join(sorted(JOG_AXIS_CODES))
            raise ValueError(f"Unsupported jog axis '{axis}'. Expected one of: {allowed}.")
        code = JOG_AXIS_CODES[normalized]
        joint_flag = bool(is_joint)

        with self._cond:
            if normalized == "idle":
                if self._active_jog_axis == "idle" and not self._is_connected_locked():
                    return
                self._enqueue_jog_idle_locked()
            else:
                if not self._is_connected_locked():
                    raise BridgeDisconnectedError(
                        "DobotLab Virtual Simulation is not connected. Import simulation/mango_sorting_arm.py in DobotLab and click Run program."
                    )
                if not joint_flag:
                    bound_err = self._at_bound_for_axis_locked(normalized)
                    if bound_err is not None:
                        raise WorkspaceError(bound_err)
                # Keepalive on the same active axis needs no duplicate command spam.
                if (
                    self._active_jog_axis == normalized
                    and self._active_jog_is_joint == joint_flag
                ):
                    return
                self._active_jog_axis = normalized
                self._active_jog_is_joint = joint_flag
                cmd_id = uuid.uuid4().hex[:12]
                item = _PendingCommand(
                    cmd_id=cmd_id,
                    payload={
                        "id": cmd_id,
                        "cmd": "jog_hold",
                        "axis": normalized,
                        "code": code,
                        "is_joint": joint_flag,
                    },
                )
                self._queue.append(item)
                self._cond.notify_all()
        self._notify_callbacks()

    def set_claw(self, closed: bool) -> None:
        flag = bool(closed)
        self._dispatch_command({"cmd": "claw", "closed": flag})
        with self._cond:
            self._claw_closed = flag
        self._notify_callbacks()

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
        self._notify_callbacks()

    def stop(self) -> None:
        with self._cond:
            was_connected = self._is_connected_locked()
            self._queue.clear()
            for pending in self._pending.values():
                pending.aborted = True
                pending.error = "Emergency stop triggered"
                pending.done.set()
            self._active_cmd_id = None
            self._active_cmd_name = None
            self._active_cmd_started = None
            self._active_jog_axis = "idle"
            self._active_jog_is_joint = False
            self._conveyor_running = False
            self._claw_closed = False
            if was_connected:
                self._estop_seq += 1
                self._estop_pending = True
                cmd_id = uuid.uuid4().hex[:12]
                urgent = _PendingCommand(
                    cmd_id=cmd_id,
                    payload={
                        "id": cmd_id,
                        "cmd": "stop",
                        "estopSeq": self._estop_seq,
                    },
                )
                self._queue.appendleft(urgent)
                self._cond.notify_all()
        self._notify_callbacks()

    def get_state(self) -> ArmState:
        with self._cond:
            return ArmState(
                pose=self._pose,
                claw_closed=self._claw_closed,
                conveyor_running=self._conveyor_running,
                sim=True,
                bridge_connected=self._is_connected_locked(),
                driver_name="versepy",
                busy=self._active_cmd_id is not None or self._active_jog_axis != "idle",
                active_command=self._active_cmd_name
                or (f"jog:{self._active_jog_axis}" if self._active_jog_axis != "idle" else None),
                speed_ratio=self._speed_ratio,
            )

    def close(self) -> None:
        with self._cond:
            self._closed = True
            self._cond.notify_all()
        self.stop()
