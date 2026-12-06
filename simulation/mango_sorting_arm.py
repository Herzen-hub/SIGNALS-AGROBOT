# version: Python3
from DobotEDU import *
import json
import time
import urllib.request

SERVER_URL = "http://127.0.0.1:8000"
BRIDGE_TOKEN = ""  # Optional: match DOBOT_BRIDGE_TOKEN in .env

_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))
_claw_closed = False
_conveyor_running = False


def _headers():
    hdrs = {"Content-Type": "application/json"}
    if BRIDGE_TOKEN:
        hdrs["X-Bridge-Token"] = BRIDGE_TOKEN
    return hdrs


def _get_next(timeout_s=0.5):
    req = urllib.request.Request(
        f"{SERVER_URL}/api/bridge/next?timeout={timeout_s}",
        headers=_headers(),
        method="GET",
    )
    with _OPENER.open(req, timeout=timeout_s + 2.0) as resp:
        return json.loads(resp.read().decode("utf-8")).get("command")


def _post_state(ack_cmd_id=None, error=None):
    pose = None
    try:
        raw = m_lite.get_pose()
        pose = {
            "x": float(raw.get("x", 240.0)),
            "y": float(raw.get("y", 0.0)),
            "z": float(raw.get("z", 145.0)),
            "r": float(raw.get("r", 0.0)),
        }
    except Exception as exc:
        if error is None:
            error = f"get_pose failed: {exc}"
    payload = {
        "pose": pose,
        "clawClosed": _claw_closed,
        "conveyorRunning": _conveyor_running,
        "ackCmdId": ack_cmd_id,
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


def _execute_command(cmd):
    global _claw_closed, _conveyor_running
    kind = cmd.get("cmd")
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
    elif kind == "stop":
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
        m_lite.set_endeffector_gripper(enable=True, on=False)


print("[AgroBotics] DobotLab bridge starting ->", SERVER_URL)
while True:
    try:
        _post_state()
        break
    except Exception as exc:
        print("[AgroBotics] Waiting for FastAPI server:", exc)
        time.sleep(1.5)

print("[AgroBotics] Bridge connected. Listening for commands...")
while True:
    try:
        cmd = _get_next(timeout_s=0.5)
        if cmd is not None:
            cmd_id = cmd.get("id")
            err = None
            try:
                _execute_command(cmd)
            except Exception as exc:
                err = str(exc)
                print("[AgroBotics] Command error:", err)
            _post_state(ack_cmd_id=cmd_id, error=err)
        else:
            _post_state()
    except KeyboardInterrupt:
        print("[AgroBotics] Bridge stopped.")
        break
    except Exception as exc:
        print("[AgroBotics] Link retry:", exc)
        time.sleep(1.0)
