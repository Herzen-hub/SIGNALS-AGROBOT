# version: Python3
from DobotEDU import *
import asyncio
import json
import threading
import time
import urllib.request

SERVER_URL = "http://127.0.0.1:8000"
BRIDGE_TOKEN = ""  # Optional: match DOBOT_BRIDGE_TOKEN in .env
COMMAND_POLL_TIMEOUT_S = 5.0
JOG_POLL_TIMEOUT_S = 0.12
HEARTBEAT_WAIT_S = 1.5
JOG_LINK_FAILSAFE_S = 1.5

_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))
_MAIN_LOOP = asyncio.get_event_loop()
_RPC_CLIENT = getattr(dobot_edu, "_rpc_client", None)
_state_lock = threading.Lock()
_stop_event = threading.Event()

_claw_closed = False
_conveyor_running = False
_last_estop_seq = 0
_last_pose = None
_active_jog_code = 0
_last_server_ok = time.monotonic()


def _headers():
    hdrs = {"Content-Type": "application/json"}
    if BRIDGE_TOKEN:
        hdrs["X-Bridge-Token"] = BRIDGE_TOKEN
    return hdrs


def _read_pose_main_thread():
    """Read live pose on the main thread (DobotEDU RPCClient binds to the main event loop)."""
    global _last_pose
    raw = m_lite.get_pose()
    pose = {
        "x": float(raw.get("x", 240.0)),
        "y": float(raw.get("y", 0.0)),
        "z": float(raw.get("z", 145.0)),
        "r": float(raw.get("r", 0.0)),
    }
    with _state_lock:
        _last_pose = pose
    return pose


def _get_cached_state():
    with _state_lock:
        return (
            dict(_last_pose) if _last_pose is not None else None,
            _claw_closed,
            _conveyor_running,
            _last_estop_seq,
        )


def _get_next(timeout_s=COMMAND_POLL_TIMEOUT_S):
    req = urllib.request.Request(
        f"{SERVER_URL}/api/bridge/next?timeout={timeout_s}",
        headers=_headers(),
        method="GET",
    )
    with _OPENER.open(req, timeout=timeout_s + 3.0) as resp:
        return json.loads(resp.read().decode("utf-8")).get("command")


def _post_state(ack_cmd_id=None, ack_estop_seq=None, error=None):
    pose = None
    try:
        pose = _read_pose_main_thread()
    except Exception as exc:
        if error is None:
            error = f"get_pose failed: {exc}"
    _, claw_closed, conveyor_running, _ = _get_cached_state()
    payload = {
        "pose": pose,
        "clawClosed": claw_closed,
        "conveyorRunning": conveyor_running,
        "ackCmdId": ack_cmd_id,
        "ackEstopSeq": ack_estop_seq,
        "error": error,
    }
    req = urllib.request.Request(
        f"{SERVER_URL}/api/bridge/state",
        data=json.dumps(payload).encode("utf-8"),
        headers=_headers(),
        method="POST",
    )
    with _OPENER.open(req, timeout=3.0) as resp:
        resp.read()


def _post_heartbeat(wait_s=HEARTBEAT_WAIT_S, ack_estop_seq=None):
    pose, claw_closed, conveyor_running, _ = _get_cached_state()
    payload = {
        "pose": pose,
        "clawClosed": claw_closed,
        "conveyorRunning": conveyor_running,
        "ackEstopSeq": ack_estop_seq,
    }
    req = urllib.request.Request(
        f"{SERVER_URL}/api/bridge/heartbeat?wait={wait_s}",
        data=json.dumps(payload).encode("utf-8"),
        headers=_headers(),
        method="POST",
    )
    with _OPENER.open(req, timeout=wait_s + 3.0) as resp:
        return json.loads(resp.read().decode("utf-8"))


async def _async_estop(port_name):
    """Run urgent E-stop RPCs on the main thread's active asyncio loop during an in-flight move."""
    params_base = {"portName": port_name} if port_name else {}
    for method, extra in (
        ("dobotlink.MagicianLite.SetJOGCmd", {"isJoint": False, "cmd": 0, "isQueued": False}),
        ("dobotlink.MagicianLite.QueuedCmdStop", {"forceStop": True, "isQueued": False}),
        ("dobotlink.MagicianLite.QueuedCmdClear", {"isQueued": False}),
        ("dobotlink.MagicianLite.SetEndEffectorGripper", {"enable": True, "on": False, "isQueued": False}),
    ):
        try:
            params = dict(params_base)
            params.update(extra)
            await _RPC_CLIENT.send(method, params)
        except Exception:
            pass


def _stop_jog_main_thread():
    global _active_jog_code
    _active_jog_code = 0
    try:
        m_lite.set_jogcmd(is_joint=False, cmd=0, is_queued=False)
    except Exception:
        pass


def _trigger_estop_main_thread(estop_seq):
    global _claw_closed, _conveyor_running, _last_estop_seq, _active_jog_code
    with _state_lock:
        _last_estop_seq = max(_last_estop_seq, int(estop_seq))
        _conveyor_running = False
        _claw_closed = False
    _stop_jog_main_thread()
    try:
        m_lite.queuedcmd_stop(force_stop=True)
        m_lite.queuedcmd_clear()
    except Exception:
        pass
    try:
        magicbox.set_converyor(index=magicbox.STP1, enable=False, speed=0.0)
    except Exception:
        pass
    try:
        m_lite.set_endeffector_gripper(enable=True, on=False)
    except Exception:
        pass


def _heartbeat_loop():
    """Pure-HTTP heartbeat and mid-move E-stop watcher (never calls sync DobotEDU APIs off main thread)."""
    global _claw_closed, _conveyor_running, _last_estop_seq
    while not _stop_event.is_set():
        try:
            data = _post_heartbeat(wait_s=HEARTBEAT_WAIT_S)
            if data.get("estopPending"):
                seq = int(data.get("estopSeq", 0))
                _, _, _, handled_seq = _get_cached_state()
                if seq > handled_seq and _RPC_CLIENT is not None and _MAIN_LOOP.is_running():
                    print("[AgroBotics] Out-of-band E-STOP received mid-move -> halting arm.")
                    with _state_lock:
                        _last_estop_seq = max(_last_estop_seq, seq)
                        _conveyor_running = False
                        _claw_closed = False
                    port_name = getattr(m_lite, "_port_name", None)
                    fut = asyncio.run_coroutine_threadsafe(_async_estop(port_name), _MAIN_LOOP)
                    try:
                        fut.result(timeout=2.0)
                    except Exception:
                        pass
                    _post_heartbeat(wait_s=0.0, ack_estop_seq=seq)
        except Exception:
            time.sleep(1.0)


def _execute_command(cmd):
    global _claw_closed, _conveyor_running, _active_jog_code
    kind = cmd.get("cmd")
    if kind == "stop":
        _, _, _, handled_seq = _get_cached_state()
        seq = int(cmd.get("estopSeq", handled_seq + 1))
        if seq > handled_seq:
            _trigger_estop_main_thread(seq)
        return

    if kind == "jog_hold":
        code = int(cmd.get("code", 0))
        is_joint = bool(cmd.get("is_joint", False))
        _active_jog_code = code
        m_lite.set_jogcmd(is_joint=is_joint, cmd=code, is_queued=False)
        return

    if _active_jog_code != 0:
        _stop_jog_main_thread()

    if kind == "home":
        m_lite.set_homecmd()
    elif kind == "move":
        m_lite.set_ptpcmd(
            ptp_mode=int(cmd.get("ptp_mode", 2)),
            x=float(cmd["x"]),
            y=float(cmd["y"]),
            z=float(cmd["z"]),
            r=float(cmd.get("r", 0.0)),
        )
    elif kind == "claw":
        closed = bool(cmd.get("closed", False))
        with _state_lock:
            _claw_closed = closed
        m_lite.set_endeffector_gripper(enable=True, on=closed)
    elif kind == "conveyor":
        running = bool(cmd.get("running", False))
        with _state_lock:
            _conveyor_running = running
        try:
            magicbox.set_converyor(
                index=magicbox.STP1,
                enable=running,
                speed=float(cmd.get("speed", 50.0)),
            )
        except Exception as exc:
            print("[Bridge] Conveyor call skipped:", exc)


print("[AgroBotics] DobotLab bridge starting ->", SERVER_URL)
while True:
    try:
        _post_state()
        break
    except Exception as exc:
        print("[AgroBotics] Waiting for FastAPI server:", exc)
        time.sleep(1.5)

_hb_thread = threading.Thread(target=_heartbeat_loop, daemon=True)
_hb_thread.start()

print("[AgroBotics] Bridge connected (concurrent heartbeat + Hold-to-Jog + E-stop active).")
while True:
    try:
        poll_t = JOG_POLL_TIMEOUT_S if _active_jog_code != 0 else COMMAND_POLL_TIMEOUT_S
        cmd = _get_next(timeout_s=poll_t)
        _last_server_ok = time.monotonic()
        if cmd is not None:
            cmd_id = cmd.get("id")
            err = None
            ack_estop = None
            try:
                if cmd.get("cmd") == "stop":
                    _, _, _, handled_seq = _get_cached_state()
                    ack_estop = int(cmd.get("estopSeq", handled_seq))
                _execute_command(cmd)
            except Exception as exc:
                err = str(exc)
                print("[AgroBotics] Command error:", err)
            _post_state(ack_cmd_id=cmd_id, ack_estop_seq=ack_estop, error=err)
        else:
            if _active_jog_code != 0:
                # Stream live pose back to the UI (~8 Hz) while continuous jog is held.
                _post_state()
            else:
                try:
                    _read_pose_main_thread()
                except Exception:
                    pass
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
