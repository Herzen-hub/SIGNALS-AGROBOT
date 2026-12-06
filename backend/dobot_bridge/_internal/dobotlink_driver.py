"""JSON-RPC 2.0 WebSocket driver for DobotLink (used for physical or port-attached arms)."""

from __future__ import annotations

import itertools
import json
import threading

from websockets.sync.client import connect

from .types import (
    ArmPose,
    ArmState,
    BridgeDisconnectedError,
    MotionAbortedError,
    WorkspaceBounds,
)
from .versepy_driver import JOG_AXIS_CODES


class DobotLinkRpcDriver:
    """Controls a Dobot Magician Lite connected to local DobotLink over ws://127.0.0.1:9090."""

    def __init__(
        self,
        home_pose: ArmPose,
        bounds: WorkspaceBounds,
        ws_url: str = "ws://127.0.0.1:9090",
        port_name: str = "",
        sim: bool = False,
    ) -> None:
        self._home_pose = home_pose
        self._bounds = bounds
        self._bounds.validate(home_pose)
        self._ws_url = ws_url
        self._port_name = port_name
        self._sim = sim

        self._lock = threading.Lock()
        self._rpc_id = itertools.count(1)
        self._pose = home_pose
        self._claw_closed = False
        self._conveyor_running = False
        self._speed_ratio = 100
        self._connected = False

    def _call_rpc(self, method: str, params: dict[str, object]) -> object:
        payload = {
            "jsonrpc": "2.0",
            "id": next(self._rpc_id),
            "method": method,
            "params": params,
        }
        try:
            with connect(
                self._ws_url,
                proxy=None,
                open_timeout=2.5,
                close_timeout=2.5,
            ) as ws:
                ws.socket.settimeout(10.0)
                ws.send(json.dumps(payload))
                raw = ws.recv()
        except Exception as exc:
            self._connected = False
            raise BridgeDisconnectedError(
                f"Cannot reach DobotLink at {self._ws_url}: {exc}"
            ) from exc

        data = json.loads(raw) if isinstance(raw, str) else {}
        if "error" in data and data["error"] is not None:
            raise RuntimeError(f"DobotLink RPC error: {data['error']}")
        self._connected = True
        return data.get("result")

    def _resolve_port(self) -> str:
        if self._port_name:
            return self._port_name
        ports = self._call_rpc("dobotlink.MagicianLite.SearchDobot", {})
        if isinstance(ports, list):
            for entry in ports:
                if isinstance(entry, dict) and entry.get("status") == "connected":
                    return str(entry["portName"])
        raise BridgeDisconnectedError(
            "No connected Dobot Magician Lite found in DobotLink SearchDobot."
        )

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
        try:
            port = self._resolve_port()
            self._call_rpc(
                "dobotlink.MagicianLite.SetJOGCommonParams",
                {"portName": port, "velocityRatio": float(ratio), "accelerationRatio": float(ratio), "isQueued": False},
            )
            self._call_rpc(
                "dobotlink.MagicianLite.SetPTPCommonParams",
                {"portName": port, "velocityRatio": float(ratio), "accelerationRatio": float(ratio), "isQueued": False},
            )
        except Exception:
            pass

    def home(self, abort_event: threading.Event) -> None:
        if abort_event.is_set():
            raise MotionAbortedError("Motion aborted by emergency stop.")
        port = self._resolve_port()
        self._call_rpc(
            "dobotlink.MagicianLite.SetHOMECmd",
            {"portName": port, "isQueued": True, "isWaitForFinish": True},
        )
        with self._lock:
            self._pose = self._home_pose

    def move(
        self,
        x: float,
        y: float,
        z: float,
        r: float | None,
        abort_event: threading.Event,
    ) -> None:
        if abort_event.is_set():
            raise MotionAbortedError("Motion aborted by emergency stop.")
        with self._lock:
            current_r = self._pose.r
        target = ArmPose(
            x=float(x),
            y=float(y),
            z=float(z),
            r=current_r if r is None else float(r),
        )
        self._bounds.validate(target)
        port = self._resolve_port()
        self._call_rpc(
            "dobotlink.MagicianLite.SetPTPCmd",
            {
                "portName": port,
                "ptpMode": 1,
                "x": target.x,
                "y": target.y,
                "z": target.z,
                "r": target.r,
                "isQueued": True,
                "isWaitForFinish": True,
            },
        )
        with self._lock:
            self._pose = target

    def jog(
        self,
        dx: float,
        dy: float,
        dz: float,
        abort_event: threading.Event,
    ) -> None:
        if abort_event.is_set():
            raise MotionAbortedError("Motion aborted by emergency stop.")
        with self._lock:
            cur = self._pose
        target = ArmPose(
            x=cur.x + float(dx),
            y=cur.y + float(dy),
            z=cur.z + float(dz),
            r=cur.r,
        )
        self._bounds.validate(target)
        port = self._resolve_port()
        self._call_rpc(
            "dobotlink.MagicianLite.SetPTPCmd",
            {
                "portName": port,
                "ptpMode": 2,
                "x": target.x,
                "y": target.y,
                "z": target.z,
                "r": target.r,
                "isQueued": True,
                "isWaitForFinish": True,
            },
        )
        with self._lock:
            self._pose = target

    def jog_hold(self, axis: str, is_joint: bool = False) -> None:
        normalized = axis.strip().lower()
        if normalized not in JOG_AXIS_CODES:
            raise ValueError(f"Unsupported jog axis '{axis}'.")
        joint_flag = bool(is_joint) or normalized.startswith("j")
        port = self._resolve_port()
        self._call_rpc(
            "dobotlink.MagicianLite.SetJOGCmd",
            {
                "portName": port,
                "isJoint": joint_flag,
                "cmd": JOG_AXIS_CODES[normalized],
                "isQueued": False,
            },
        )

    def set_claw(self, closed: bool) -> None:
        port = self._resolve_port()
        flag = bool(closed)
        self._call_rpc(
            "dobotlink.MagicianLite.SetEndEffectorGripper",
            {"portName": port, "enable": True, "on": flag, "isQueued": False},
        )
        with self._lock:
            self._claw_closed = flag

    def set_conveyor(self, running: bool) -> None:
        port = self._resolve_port()
        flag = bool(running)
        self._call_rpc(
            "dobotlink.MagicBox.SetEMotor",
            {
                "portName": port,
                "index": 0,
                "isEnabled": flag,
                "speed": 50.0 if flag else 0.0,
                "isQueued": False,
            },
        )
        with self._lock:
            self._conveyor_running = flag

    def stop(self) -> None:
        with self._lock:
            self._conveyor_running = False
            self._claw_closed = False
        try:
            port = self._resolve_port()
            self._call_rpc(
                "dobotlink.MagicianLite.QueuedCmdStop",
                {"portName": port, "forceStop": True, "isQueued": False},
            )
            self._call_rpc(
                "dobotlink.MagicianLite.SetEndEffectorGripper",
                {"portName": port, "enable": True, "on": False, "isQueued": False},
            )
        except Exception:
            pass

    def get_state(self) -> ArmState:
        with self._lock:
            return ArmState(
                pose=self._pose,
                claw_closed=self._claw_closed,
                conveyor_running=self._conveyor_running,
                sim=self._sim,
                bridge_connected=self._connected,
                driver_name="dobotlink",
                speed_ratio=self._speed_ratio,
            )

    def close(self) -> None:
        self.stop()
