# version: Python3
from DobotEDU import *
import json
import threading
import time
import urllib.request

SERVER_URL = "http://127.0.0.1:8000"
BRIDGE_TOKEN = ""  # Optional: match DOBOT_BRIDGE_TOKEN in .env
COMMAND_POLL_TIMEOUT_S = 5.0
HEARTBEAT_WAIT_S = 1.5

_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))
_api_lock = threading.Lock()
_stop_event = threading.Event()

_claw_closed = False
_conveyor_running = False
_last_estop_seq = 0


def _headers():
    hdrs = {"Content-Type": "application/json"}
    if BRIDGE_TOKEN:
        hdrs["X-Bridge-Token"] = BRIDGE_TOKEN
    return hdrs


def _read_pose_nonblocking():
    if not _api_lock.acquire(blocking=False):
        return None
    try:
        raw = m_lite.get_pose()
        return {
            "x": float(raw.get("x", 240.0)),
            "y": float(raw.get("y", 0.0)),
            "z": float(raw.get("z", 145.0)),
            "r": float(raw.get("r", 0.0)),
        }
    except Exception:
        return None
    finally:
        _api_lock.release()


def _read_pose_blocking():
    raw = m_lite.get_pose()
    return {
        "x": float(raw.get("x", 240.0)),
        "y": float(raw.get("y", 0.0)),
        "z": float(raw.get("z", 145.0)),
        "r": float(raw.get("r", 0.0)),
    }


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
        with _api_lock:
            pose = _read_pose_blocking()
    except Exception as exc:
        if error is None:
            error = f"get_pose failed: {exc}"
    payload = {
        "pose": pose,
        "clawClosed": _claw_closed,
        "conveyorRunning": _conveyor_running,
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
    pose = _read_pose_nonblocking()
    payload = {
        "pose": pose,
        "clawClosed": _claw_closed,
        "conveyorRunning": _conveyor_running,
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


def _trigger_estop(estop_seq):
    global _claw_closed, _conveyor_running, _last_estop_seq
    _last_estop_seq = max(_last_estop_seq, int(estop_seq))
    _conveyor_running = False
    _claw_closed = False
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
    while not _stop_event.is_set():
        try:
            data = _post_heartbeat(wait_s=HEARTBEAT_WAIT_S)
            if data.get("estopPending"):
                seq = int(data.get("estopSeq", 0))
                if seq > _last_estop_seq:
                    print("[AgroBotics] Out-of-band E-STOP received -> halting arm.")
                    _trigger_estop(seq)
                _post_heartbeat(wait_s=0.0, ack_estop_seq=seq)
        except Exception:
            time.sleep(1.0)


def _execute_command(cmd):
    global _claw_closed, _conveyor_running
    kind = cmd.get("cmd")
    if kind == "stop":
        seq = int(cmd.get("estopSeq", _last_estop_seq + 1))
        if seq > _last_estop_seq:
            _trigger_estop(seq)
        return

    with _api_lock:
        if kind == "home":
            m_lite.set_homecmd()
        elif kind == "move":
            m_lite.set_ptpcmd(
                ptp_mode=int(cmd.get("ptp_mode", 0)),
                x=float(cmd["x"]),
                y=float(cmd["y"]),
                z=float(cmd["z"]),
                r=float(cmd.get("r", 0.0)),
            )
        elif kind == "claw":
            _claw_closed = bool(cmd.get("closed", False))
            m_lite.set_endeffector_gripper(enable=True, on=_claw_closed)
        elif kind == "conveyor":
            _conveyor_running = bool(cmd.get("running", False))
            try:
                magicbox.set_converyor(
                    index=magicbox.STP1,
                    enable=_conveyor_running,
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

print("[AgroBotics] Bridge connected (concurrent heartbeat + E-stop watcher active).")
while True:
    try:
        cmd = _get_next(timeout_s=COMMAND_POLL_TIMEOUT_S)
        if cmd is not None:
            cmd_id = cmd.get("id")
            err = None
            ack_estop = None
            try:
                if cmd.get("cmd") == "stop":
                    ack_estop = int(cmd.get("estopSeq", _last_estop_seq))
                _execute_command(cmd)
            except Exception as exc:
                err = str(exc)
                print("[AgroBotics] Command error:", err)
            _post_state(ack_cmd_id=cmd_id, ack_estop_seq=ack_estop, error=err)
    except KeyboardInterrupt:
        _stop_event.set()
        print("[AgroBotics] Bridge stopped.")
        break
    except Exception as exc:
        print("[AgroBotics] Link retry:", exc)
        time.sleep(1.0)
