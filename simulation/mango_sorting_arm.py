# version: Python3
from DobotEDU import *
import asyncio
import http.client
import json
import threading
import time
import urllib.parse

SERVER_URL = "http://127.0.0.1:8000"
BRIDGE_TOKEN = ""  # Optional: match DOBOT_BRIDGE_TOKEN in .env
COMMAND_POLL_TIMEOUT_S = 5.0
JOG_POLL_TIMEOUT_S = 0.04
HEARTBEAT_WAIT_S = 1.5
JOG_LINK_FAILSAFE_S = 1.5
DEFAULT_SPEED_RATIO = 100

_PARSED = urllib.parse.urlparse(SERVER_URL)
_HOST = _PARSED.hostname or "127.0.0.1"
_PORT = _PARSED.port or (443 if _PARSED.scheme == "https" else 80)

_MAIN_LOOP = asyncio.get_event_loop()
_RPC_CLIENT = getattr(dobot_edu, "_rpc_client", None)
_state_lock = threading.Lock()
_stop_event = threading.Event()

_claw_closed = False
_conveyor_running = False
_last_estop_seq = 0
_last_pose = None
_last_joints = None
_active_jog_code = 0
_active_jog_is_joint = False
_needs_alarm_clear = False
_last_server_ok = time.monotonic()


class _KeepAliveClient(object):
    """Persistent HTTP/1.1 keep-alive client avoiding per-request Windows TCP handshakes."""

    def __init__(self, host, port):
        self._host = host
        self._port = port
        self._conn = None

    def _close(self):
        if self._conn is not None:
            try:
                self._conn.close()
            except Exception:
                pass
            self._conn = None

    def request_json(self, method, path, body=None, timeout=5.0):
        headers = {"Connection": "keep-alive"}
        if BRIDGE_TOKEN:
            headers["X-Bridge-Token"] = BRIDGE_TOKEN
        payload = None
        if body is not None:
            payload = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"

        last_err = None
        for _ in range(2):
            try:
                if self._conn is None:
                    self._conn = http.client.HTTPConnection(
                        self._host, self._port, timeout=timeout
                    )
                else:
                    if self._conn.sock is not None:
                        self._conn.sock.settimeout(timeout)
                    self._conn.timeout = timeout
                self._conn.request(method, path, body=payload, headers=headers)
                resp = self._conn.getresponse()
                raw = resp.read()
                if resp.status >= 400:
                    raise RuntimeError(f"HTTP {resp.status}: {raw.decode('utf-8', 'ignore')}")
                return json.loads(raw.decode("utf-8")) if raw else {}
            except Exception as exc:
                last_err = exc
                self._close()
        raise last_err


_MAIN_HTTP = _KeepAliveClient(_HOST, _PORT)
_HB_HTTP = _KeepAliveClient(_HOST, _PORT)


def _rpc_send_main_thread(method, params=None, timeout_s=3.0):
    """Send a bounded DobotLink JSON-RPC call on the main event loop."""
    if _RPC_CLIENT is None:
        raise RuntimeError("DobotEDU RPC client unavailable.")
    full_params = {}
    port_name = getattr(m_lite, "_port_name", None)
    if port_name:
        full_params["portName"] = port_name
    if params:
        full_params.update(params)
    return _MAIN_LOOP.run_until_complete(
        asyncio.wait_for(_RPC_CLIENT.send(method, full_params), timeout=timeout_s)
    )


def _clear_alarms_main_thread():
    try:
        _rpc_send_main_thread("dobotlink.MagicianLite.ClearAllAlarmsState", timeout_s=1.5)
    except Exception:
        pass


def _apply_speed_ratio_main_thread(ratio):
    r = float(max(10, min(100, int(ratio))))
    calls = (
        ("dobotlink.MagicianLite.SetArmSpeedRatio", {"type": 1, "value": int(r), "isQueued": False}),
        ("dobotlink.MagicianLite.SetJOGCommonParams", {"velocityRatio": r, "accelerationRatio": r, "isQueued": False}),
        ("dobotlink.MagicianLite.SetPTPCommonParams", {"velocityRatio": r, "accelerationRatio": r, "isQueued": False}),
        (
            "dobotlink.MagicianLite.SetJOGCoordinateParams",
            {
                "velocity": [200.0, 200.0, 200.0, 200.0],
                "acceleration": [200.0, 200.0, 200.0, 200.0],
                "isQueued": False,
            },
        ),
        (
            "dobotlink.MagicianLite.SetJOGJointParams",
            {
                "velocity": [200.0, 200.0, 200.0, 200.0],
                "acceleration": [200.0, 200.0, 200.0, 200.0],
                "isQueued": False,
            },
        ),
        (
            "dobotlink.MagicianLite.SetPTPCoordinateParams",
            {
                "xyzVelocity": 200.0,
                "rVelocity": 200.0,
                "xyzAcceleration": 200.0,
                "rAcceleration": 200.0,
                "isQueued": False,
            },
        ),
    )
    for method, params in calls:
        try:
            _rpc_send_main_thread(method, params, timeout_s=1.5)
        except Exception:
            pass


def _read_pose_main_thread():
    """Read live pose + joint angles on the main thread with a bounded RPC timeout."""
    global _last_pose, _last_joints
    if _RPC_CLIENT is not None:
        raw = _rpc_send_main_thread("dobotlink.MagicianLite.GetPose", timeout_s=2.0)
    else:
        raw = m_lite.get_pose()
    if not isinstance(raw, dict):
        raise RuntimeError(f"Unexpected GetPose response: {raw!r}")
    pose = {
        "x": float(raw.get("x", 240.0)),
        "y": float(raw.get("y", 0.0)),
        "z": float(raw.get("z", 145.0)),
        "r": float(raw.get("r", 0.0)),
    }
    ja = raw.get("jointAngle")
    joints = None
    if isinstance(ja, (list, tuple)) and len(ja) >= 4:
        joints = [float(ja[0]), float(ja[1]), float(ja[2]), float(ja[3])]
    with _state_lock:
        _last_pose = pose
        if joints is not None:
            _last_joints = joints
    return pose


def _get_cached_state():
    with _state_lock:
        return (
            dict(_last_pose) if _last_pose is not None else None,
            list(_last_joints) if _last_joints is not None else None,
            _claw_closed,
            _conveyor_running,
            _last_estop_seq,
        )


def _get_next(timeout_s=COMMAND_POLL_TIMEOUT_S, pose=None, joints=None):
    qs = f"timeout={timeout_s}"
    if pose is not None:
        qs += (
            f"&x={pose['x']:.2f}&y={pose['y']:.2f}"
            f"&z={pose['z']:.2f}&r={pose['r']:.2f}"
        )
    if joints is not None and len(joints) >= 4:
        qs += (
            f"&j1={joints[0]:.2f}&j2={joints[1]:.2f}"
            f"&j3={joints[2]:.2f}&j4={joints[3]:.2f}"
        )
    data = _MAIN_HTTP.request_json(
        "GET", f"/api/bridge/next?{qs}", timeout=timeout_s + 3.0
    )
    return data.get("command")


def _post_state(ack_cmd_id=None, ack_estop_seq=None, error=None):
    pose = None
    try:
        pose = _read_pose_main_thread()
    except Exception as exc:
        if error is None:
            error = f"get_pose failed: {exc}"
    _, joints, claw_closed, conveyor_running, _ = _get_cached_state()
    payload = {
        "pose": pose,
        "joints": joints,
        "clawClosed": claw_closed,
        "conveyorRunning": conveyor_running,
        "ackCmdId": ack_cmd_id,
        "ackEstopSeq": ack_estop_seq,
        "error": error,
    }
    _MAIN_HTTP.request_json("POST", "/api/bridge/state", body=payload, timeout=3.0)


def _post_heartbeat(wait_s=HEARTBEAT_WAIT_S, ack_estop_seq=None):
    pose, joints, claw_closed, conveyor_running, _ = _get_cached_state()
    payload = {
        "pose": pose,
        "joints": joints,
        "clawClosed": claw_closed,
        "conveyorRunning": conveyor_running,
        "ackEstopSeq": ack_estop_seq,
    }
    return _HB_HTTP.request_json(
        "POST",
        f"/api/bridge/heartbeat?wait={wait_s}",
        body=payload,
        timeout=wait_s + 3.0,
    )


async def _async_estop(port_name):
    """Run urgent E-stop RPCs on the main thread's active asyncio loop during an in-flight move."""
    params_base = {"portName": port_name} if port_name else {}
    for method, extra in (
        ("dobotlink.MagicianLite.SetJOGCmd", {"isJoint": False, "cmd": 0, "isQueued": False}),
        ("dobotlink.MagicianLite.SetJOGCmd", {"isJoint": True, "cmd": 0, "isQueued": False}),
        ("dobotlink.MagicianLite.QueuedCmdStop", {"forceStop": True, "isQueued": False}),
        ("dobotlink.MagicianLite.QueuedCmdClear", {"isQueued": False}),
        ("dobotlink.MagicianLite.ClearAllAlarmsState", {}),
        ("dobotlink.MagicianLite.SetEndEffectorGripper", {"enable": True, "on": False, "isQueued": False}),
    ):
        try:
            params = dict(params_base)
            params.update(extra)
            await asyncio.wait_for(_RPC_CLIENT.send(method, params), timeout=1.5)
        except Exception:
            pass


def _stop_jog_main_thread():
    global _active_jog_code, _active_jog_is_joint
    was_joint = _active_jog_is_joint
    _active_jog_code = 0
    _active_jog_is_joint = False
    try:
        _rpc_send_main_thread(
            "dobotlink.MagicianLite.SetJOGCmd",
            {"isJoint": was_joint, "cmd": 0, "isQueued": False},
            timeout_s=1.5,
        )
    except Exception:
        pass
    if was_joint:
        try:
            _rpc_send_main_thread(
                "dobotlink.MagicianLite.SetJOGCmd",
                {"isJoint": False, "cmd": 0, "isQueued": False},
                timeout_s=1.5,
            )
        except Exception:
            pass


def _trigger_estop_main_thread(estop_seq):
    global _claw_closed, _conveyor_running, _last_estop_seq, _needs_alarm_clear
    with _state_lock:
        was_conveyor = _conveyor_running
        _last_estop_seq = max(_last_estop_seq, int(estop_seq))
        _conveyor_running = False
        _claw_closed = False
        _needs_alarm_clear = True
    _stop_jog_main_thread()
    for method, params in (
        ("dobotlink.MagicianLite.QueuedCmdStop", {"forceStop": True, "isQueued": False}),
        ("dobotlink.MagicianLite.QueuedCmdClear", {"isQueued": False}),
        ("dobotlink.MagicianLite.ClearAllAlarmsState", {}),
        ("dobotlink.MagicianLite.SetEndEffectorGripper", {"enable": True, "on": False, "isQueued": False}),
    ):
        try:
            _rpc_send_main_thread(method, params, timeout_s=1.5)
        except Exception:
            pass
    if was_conveyor:
        try:
            _rpc_send_main_thread(
                "dobotlink.MagicBox.SetEMotor",
                {"index": 0, "isEnabled": False, "speed": 0.0, "isQueued": False},
                timeout_s=1.0,
            )
        except Exception:
            pass


def _heartbeat_loop():
    """Pure-HTTP heartbeat and mid-move E-stop watcher (never calls sync DobotEDU APIs off main thread)."""
    global _claw_closed, _conveyor_running, _last_estop_seq, _needs_alarm_clear
    while not _stop_event.is_set():
        try:
            data = _post_heartbeat(wait_s=HEARTBEAT_WAIT_S)
            if data.get("estopPending"):
                seq = int(data.get("estopSeq", 0))
                _, _, _, _, handled_seq = _get_cached_state()
                if seq > handled_seq and _RPC_CLIENT is not None and _MAIN_LOOP.is_running():
                    print("[AgroBotics] Out-of-band E-STOP received mid-move -> halting arm.")
                    with _state_lock:
                        _last_estop_seq = max(_last_estop_seq, seq)
                        _conveyor_running = False
                        _claw_closed = False
                        _needs_alarm_clear = True
                    port_name = getattr(m_lite, "_port_name", None)
                    fut = asyncio.run_coroutine_threadsafe(_async_estop(port_name), _MAIN_LOOP)
                    try:
                        fut.result(timeout=2.5)
                    except Exception:
                        pass
                    _post_heartbeat(wait_s=0.0, ack_estop_seq=seq)
                elif seq <= handled_seq:
                    _post_heartbeat(wait_s=0.0, ack_estop_seq=handled_seq)
                    time.sleep(0.35)
        except Exception:
            time.sleep(1.0)


def _execute_command(cmd):
    global _claw_closed, _conveyor_running, _active_jog_code, _active_jog_is_joint, _needs_alarm_clear
    kind = cmd.get("cmd")
    if kind == "stop":
        _, _, _, _, handled_seq = _get_cached_state()
        seq = int(cmd.get("estopSeq", handled_seq + 1))
        if seq > handled_seq:
            _trigger_estop_main_thread(seq)
        return

    if kind == "jog_hold":
        code = int(cmd.get("code", 0))
        is_joint = bool(cmd.get("is_joint", False))
        if code == 0:
            _stop_jog_main_thread()
            time.sleep(0.10)
            _post_state()
            return
        if _needs_alarm_clear:
            _clear_alarms_main_thread()
            _needs_alarm_clear = False
        _active_jog_code = code
        _active_jog_is_joint = is_joint
        _rpc_send_main_thread(
            "dobotlink.MagicianLite.SetJOGCmd",
            {"isJoint": is_joint, "cmd": code, "isQueued": False},
            timeout_s=2.0,
        )
        return

    if kind == "speed":
        _apply_speed_ratio_main_thread(int(cmd.get("ratio", DEFAULT_SPEED_RATIO)))
        return

    if _active_jog_code != 0:
        _stop_jog_main_thread()

    if _needs_alarm_clear:
        _clear_alarms_main_thread()
        _needs_alarm_clear = False

    if kind == "home":
        _clear_alarms_main_thread()
        try:
            _rpc_send_main_thread(
                "dobotlink.MagicianLite.SetHOMECmd",
                {"isQueued": True, "isWaitForFinish": True, "timeout": 20000},
                timeout_s=20.0,
            )
        except Exception:
            _rpc_send_main_thread(
                "dobotlink.MagicianLite.SetPTPCmd",
                {
                    "ptpMode": 1,
                    "x": float(cmd.get("x", 240.0)),
                    "y": float(cmd.get("y", 0.0)),
                    "z": float(cmd.get("z", 145.0)),
                    "r": float(cmd.get("r", 0.0)),
                    "isQueued": True,
                    "isWaitForFinish": True,
                    "timeout": 15000,
                },
                timeout_s=15.0,
            )
    elif kind == "move":
        _rpc_send_main_thread(
            "dobotlink.MagicianLite.SetPTPCmd",
            {
                "ptpMode": int(cmd.get("ptp_mode", 1)),
                "x": float(cmd["x"]),
                "y": float(cmd["y"]),
                "z": float(cmd["z"]),
                "r": float(cmd.get("r", 0.0)),
                "isQueued": True,
                "isWaitForFinish": True,
                "timeout": 15000,
            },
            timeout_s=15.0,
        )
    elif kind == "claw":
        closed = bool(cmd.get("closed", False))
        with _state_lock:
            _claw_closed = closed
        _rpc_send_main_thread(
            "dobotlink.MagicianLite.SetEndEffectorGripper",
            {"enable": True, "on": closed, "isQueued": False},
            timeout_s=2.0,
        )
    elif kind == "conveyor":
        running = bool(cmd.get("running", False))
        with _state_lock:
            _conveyor_running = running
        try:
            _rpc_send_main_thread(
                "dobotlink.MagicBox.SetEMotor",
                {
                    "index": 0,
                    "isEnabled": running,
                    "speed": float(cmd.get("speed", 50.0)),
                    "isQueued": False,
                },
                timeout_s=1.5,
            )
        except Exception as exc:
            print("[Bridge] Conveyor call skipped:", exc)


print("[AgroBotics] DobotLab bridge starting ->", SERVER_URL)
_apply_speed_ratio_main_thread(DEFAULT_SPEED_RATIO)
while True:
    try:
        _post_state()
        break
    except Exception as exc:
        print("[AgroBotics] Waiting for FastAPI server:", exc)
        time.sleep(1.5)

_hb_thread = threading.Thread(target=_heartbeat_loop, daemon=True)
_hb_thread.start()

print("[AgroBotics] Bridge connected (keep-alive + 100% sim speed + 25Hz Hold-to-Jog active).")
while True:
    try:
        live_pose = None
        live_joints = None
        try:
            live_pose = _read_pose_main_thread()
            with _state_lock:
                live_joints = list(_last_joints) if _last_joints is not None else None
        except Exception:
            live_pose = None
            live_joints = None

        if _active_jog_code != 0:
            cmd = _get_next(timeout_s=JOG_POLL_TIMEOUT_S, pose=live_pose, joints=live_joints)
        else:
            cmd = _get_next(timeout_s=COMMAND_POLL_TIMEOUT_S, pose=live_pose, joints=live_joints)

        _last_server_ok = time.monotonic()
        if cmd is not None:
            cmd_id = cmd.get("id")
            err = None
            ack_estop = None
            try:
                if cmd.get("cmd") == "stop":
                    _, _, _, _, handled_seq = _get_cached_state()
                    ack_estop = int(cmd.get("estopSeq", handled_seq))
                _execute_command(cmd)
            except Exception as exc:
                err = str(exc)
                _needs_alarm_clear = True
                print("[AgroBotics] Command error:", err)
            # jog_hold(0) posts settled pose synchronously; keep rapid starts/speed fire-and-forget.
            if cmd.get("cmd") not in ("jog_hold", "speed") or err is not None:
                _post_state(ack_cmd_id=cmd_id, ack_estop_seq=ack_estop, error=err)
    except KeyboardInterrupt:
        _stop_event.set()
        _stop_jog_main_thread()
        print("[AgroBotics] Bridge stopped.")
        break
    except Exception as exc:
        if _active_jog_code != 0 and (time.monotonic() - _last_server_ok) >= JOG_LINK_FAILSAFE_S:
            print("[AgroBotics] Link interrupted during jog -> halting arm.")
            _stop_jog_main_thread()
        print("[AgroBotics] Link retry:", exc)
        time.sleep(0.5 if _active_jog_code != 0 else 1.0)
