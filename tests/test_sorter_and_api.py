"""Sorter controller, manual bounds, E-stop preemption, MJPEG, and VersePy bridge tests."""

from __future__ import annotations

from pathlib import Path
import json
import shutil
import threading
import time

import cv2
from fastapi.testclient import TestClient

from backend.app import create_app
from backend.auth import AuthConfig
from backend.dobot_bridge import ArmPose, MockSimDriver, VersePyBridgeDriver, WorkspaceBounds
from backend.sorter import load_config
from backend.vision import RoiSpec, SyntheticConveyorSource

_BOUNDS = WorkspaceBounds(
    x_min=100.0,
    x_max=320.0,
    y_min=-220.0,
    y_max=220.0,
    z_min=-60.0,
    z_max=180.0,
)
_HOME = ArmPose(240.0, 0.0, 145.0, 0.0)


def _auth_headers_client(app) -> TestClient:
    client = TestClient(app)
    resp = client.post(
        "/api/login",
        json={"username": "operator", "password": "test-password-123"},
    )
    assert resp.status_code == 200
    return client


def _make_app(
    tmp_path: Path,
    driver=None,
    bridge_token: str = "bridge-secret",
    config_path: Path | None = None,
    camera_source: str | None = "synthetic",
):
    auth_cfg = AuthConfig(
        admin_user="operator",
        admin_password="test-password-123",
        secret_key="test-secret-key-for-hmac-signing",
        users_file=str(tmp_path / "users.json"),
    )
    resolved_driver = driver or MockSimDriver(
        home_pose=_HOME, bounds=_BOUNDS, move_duration_s=0.0
    )
    return create_app(
        config_path=config_path,
        auth_config=auth_cfg,
        driver=resolved_driver,
        bridge_token=bridge_token,
        camera_source=camera_source,
        start_vision=True,
    )


def test_manual_controls_and_workspace_bounds(tmp_path: Path) -> None:
    app = _make_app(tmp_path)
    with _auth_headers_client(app) as client:
        oob = client.post("/api/move", json={"x": 999, "y": 0, "z": 50})
        assert oob.status_code == 400
        assert "detail" in oob.json()

        assert client.post("/api/jog", json={"dx": 10, "dy": -10, "dz": -5}).status_code == 200
        status = client.get("/api/status").json()
        assert status["mode"] == "manual"
        assert status["pos"] == {"x": 250.0, "y": -10.0, "z": 140.0, "r": 0.0}

        assert client.post("/api/claw", json={"closed": True}).status_code == 200
        assert client.get("/api/status").json()["clawClosed"] is True

        assert client.post("/api/home").status_code == 200
        assert client.get("/api/status").json()["pos"] == {"x": 240.0, "y": 0.0, "z": 145.0, "r": 0.0}


def test_autonomous_sorting_increments_counts_and_resets(tmp_path: Path) -> None:
    app = _make_app(tmp_path)
    with _auth_headers_client(app) as client:
        assert client.post("/api/auto", json={"on": True}).status_code == 200

        deadline = time.monotonic() + 5.0
        total = 0
        while time.monotonic() < deadline:
            counts = client.get("/api/status").json()["counts"]
            total = sum(counts.values())
            if total >= 1:
                break
            time.sleep(0.05)

        assert total >= 1
        assert client.post("/api/auto", json={"on": False}).status_code == 200
        assert client.post("/api/reset-counts").status_code == 200
        assert client.get("/api/status").json()["counts"] == {
            "small": 0,
            "medium": 0,
            "large": 0,
        }


def test_estop_preempts_active_motion_and_opens_claw(tmp_path: Path) -> None:
    slow_driver = MockSimDriver(home_pose=_HOME, bounds=_BOUNDS, move_duration_s=0.6)
    app = _make_app(tmp_path, driver=slow_driver)
    with _auth_headers_client(app) as client:
        assert client.post("/api/claw", json={"closed": True}).status_code == 200
        assert client.post("/api/auto", json={"on": True}).status_code == 200
        time.sleep(0.15)
        t0 = time.monotonic()
        assert client.post("/api/stop").status_code == 200
        elapsed = time.monotonic() - t0
        assert elapsed < 1.0

        status = client.get("/api/status").json()
        assert status["mode"] == "idle"
        assert status["clawClosed"] is False


def test_mjpeg_stream_produces_valid_jpeg_frame(tmp_path: Path) -> None:
    app = _make_app(tmp_path)
    with TestClient(app) as client:
        assert client.get("/api/video_feed").status_code == 401
        chunk = next(app.state.vision.mjpeg_frames(max_frames=1))
        assert b"Content-Type: image/jpeg" in chunk
        assert b"\xff\xd8" in chunk


def test_versepy_bridge_token_and_command_roundtrip(tmp_path: Path) -> None:
    driver = VersePyBridgeDriver(home_pose=_HOME, bounds=_BOUNDS, command_timeout_s=3.0)
    app = _make_app(tmp_path, driver=driver, bridge_token="bridge-secret")

    with _auth_headers_client(app) as client:
        assert client.get("/api/bridge/ping").status_code == 401
        assert (
            client.get(
                "/api/bridge/ping", headers={"X-Bridge-Token": "wrong"}
            ).status_code
            == 401
        )
        ping = client.get(
            "/api/bridge/ping", headers={"X-Bridge-Token": "bridge-secret"}
        )
        assert ping.status_code == 200
        assert ping.json()["driver"] == "versepy"

        empty_next = client.get(
            "/api/bridge/next?timeout=0.05",
            headers={"X-Bridge-Token": "bridge-secret"},
        )
        assert empty_next.status_code == 200
        assert empty_next.json() == {"command": None}

        # Register simulated DobotLab heartbeat.
        state_resp = client.post(
            "/api/bridge/state",
            headers={"X-Bridge-Token": "bridge-secret"},
            json={"pose": {"x": 240.0, "y": 0.0, "z": 145.0, "r": 0.0}},
        )
        assert state_resp.status_code == 200
        assert state_resp.json()["bridgeConnected"] is True

        def _simulate_versepy_worker() -> None:
            cmd = driver.poll_next_command(timeout_s=2.0)
            assert cmd is not None
            assert cmd["cmd"] == "move"
            assert cmd["ptp_mode"] == 1
            driver.report_state(
                pose={"x": cmd["x"], "y": cmd["y"], "z": cmd["z"], "r": cmd["r"]},
                ack_cmd_id=cmd["id"],
            )

        worker = threading.Thread(target=_simulate_versepy_worker, daemon=True)
        worker.start()
        move_resp = client.post("/api/move", json={"x": 210, "y": -20, "z": 110})
        worker.join(timeout=2.0)

        assert move_resp.status_code == 200
        assert client.get("/api/status").json()["pos"] == {
            "x": 210.0,
            "y": -20.0,
            "z": 110.0,
            "r": 0.0,
        }


def test_versepy_slow_move_with_heartbeat_avoids_false_disconnect(tmp_path: Path) -> None:
    driver = VersePyBridgeDriver(
        home_pose=_HOME,
        bounds=_BOUNDS,
        heartbeat_timeout_s=0.35,
        command_timeout_s=3.0,
    )
    app = _make_app(tmp_path, driver=driver, bridge_token="bridge-secret")
    headers = {"X-Bridge-Token": "bridge-secret"}

    with _auth_headers_client(app) as client:
        hb_init = client.post(
            "/api/bridge/heartbeat",
            headers=headers,
            json={"pose": {"x": 240.0, "y": 0.0, "z": 145.0, "r": 72.5}},
        )
        assert hb_init.status_code == 200
        assert hb_init.json()["bridgeConnected"] is True

        stop_hb = threading.Event()
        mid_move_state: dict[str, object] = {}

        def _hb_worker() -> None:
            while not stop_hb.is_set():
                driver.record_heartbeat(wait_s=0.0)
                time.sleep(0.12)

        def _motion_worker() -> None:
            cmd = driver.poll_next_command(timeout_s=2.0)
            assert cmd is not None
            assert cmd["cmd"] == "move"
            assert cmd["r"] == 72.5
            # Simulate a slow DobotLab move exceeding heartbeat_timeout_s (0.35s).
            time.sleep(0.55)
            mid_move_state.update(app.state.controller.get_status())
            driver.report_state(
                pose={"x": cmd["x"], "y": cmd["y"], "z": cmd["z"], "r": 72.5},
                ack_cmd_id=cmd["id"],
            )

        hb_thread = threading.Thread(target=_hb_worker, daemon=True)
        motion_thread = threading.Thread(target=_motion_worker, daemon=True)
        hb_thread.start()
        motion_thread.start()

        move_resp = client.post("/api/move", json={"x": 215, "y": -10, "z": 120})
        motion_thread.join(timeout=3.0)
        stop_hb.set()
        hb_thread.join(timeout=1.0)

        assert move_resp.status_code == 200
        assert mid_move_state.get("bridgeConnected") is True
        assert mid_move_state.get("busy") is True
        status = client.get("/api/status").json()
        assert status["bridgeConnected"] is True
        assert status["busy"] is False
        assert status["pos"] == {"x": 215.0, "y": -10.0, "z": 120.0, "r": 72.5}


def test_versepy_out_of_band_estop_preempts_mid_move(tmp_path: Path) -> None:
    driver = VersePyBridgeDriver(
        home_pose=_HOME,
        bounds=_BOUNDS,
        heartbeat_timeout_s=2.0,
        command_timeout_s=5.0,
    )
    app = _make_app(tmp_path, driver=driver, bridge_token="bridge-secret")
    headers = {"X-Bridge-Token": "bridge-secret"}

    with _auth_headers_client(app) as client:
        assert (
            client.post("/api/bridge/heartbeat", headers=headers, json={}).status_code
            == 200
        )

        cmd_fetched = threading.Event()
        hb_result: dict[str, object] = {}
        move_status_code: list[int] = []

        def _blocked_motion_worker() -> None:
            cmd = driver.poll_next_command(timeout_s=2.0)
            assert cmd is not None
            cmd_fetched.set()
            # Remain blocked without acking until E-stop preempts.
            time.sleep(0.4)

        def _long_poll_heartbeat() -> None:
            cmd_fetched.wait(timeout=2.0)
            t0 = time.monotonic()
            data = driver.record_heartbeat(wait_s=2.5)
            hb_result["elapsed"] = time.monotonic() - t0
            hb_result["data"] = data

        def _issue_move() -> None:
            c2 = TestClient(app)
            c2.post(
                "/api/login",
                json={"username": "operator", "password": "test-password-123"},
            )
            r = c2.post("/api/move", json={"x": 200, "y": 15, "z": 100})
            move_status_code.append(r.status_code)

        t_motion = threading.Thread(target=_blocked_motion_worker, daemon=True)
        t_hb = threading.Thread(target=_long_poll_heartbeat, daemon=True)
        t_move = threading.Thread(target=_issue_move, daemon=True)
        t_motion.start()
        t_hb.start()
        t_move.start()

        assert cmd_fetched.wait(timeout=2.0)
        time.sleep(0.08)
        stop_resp = client.post("/api/stop")
        assert stop_resp.status_code == 200

        t_hb.join(timeout=2.0)
        t_move.join(timeout=2.0)
        t_motion.join(timeout=2.0)

        assert hb_result["elapsed"] < 1.0
        assert hb_result["data"]["estopPending"] is True
        assert hb_result["data"]["estopSeq"] == 1
        assert move_status_code == [409]

        ack_resp = client.post(
            "/api/bridge/heartbeat",
            headers=headers,
            json={"ackEstopSeq": 1},
        )
        assert ack_resp.status_code == 200
        assert ack_resp.json()["estopPending"] is False


def test_manual_single_flight_rejects_overlapping_commands(tmp_path: Path) -> None:
    slow_driver = MockSimDriver(home_pose=_HOME, bounds=_BOUNDS, move_duration_s=0.35)
    app = _make_app(tmp_path, driver=slow_driver)

    first_codes: list[int] = []
    started = threading.Event()

    def _first_jog() -> None:
        c1 = TestClient(app)
        assert (
            c1.post(
                "/api/login",
                json={"username": "operator", "password": "test-password-123"},
            ).status_code
            == 200
        )
        started.set()
        r = c1.post("/api/jog", json={"dx": 10, "dy": 0, "dz": 0})
        first_codes.append(r.status_code)

    with _auth_headers_client(app) as client:
        t = threading.Thread(target=_first_jog, daemon=True)
        t.start()
        started.wait(timeout=1.0)
        time.sleep(0.08)

        second = client.post("/api/jog", json={"dx": 10, "dy": 0, "dz": 0})
        t.join(timeout=2.0)

        assert first_codes == [200]
        assert second.status_code == 409
        assert "busy" in second.json()["detail"].lower()
        assert client.get("/api/status").json()["pos"]["x"] == 250.0


def test_wrist_angle_preserved_and_teach_pose_persists(tmp_path: Path) -> None:
    cfg_copy = tmp_path / "sorter_config.json"
    shutil.copyfile(Path("config/sorter_config.json"), cfg_copy)
    app = _make_app(tmp_path, config_path=cfg_copy)

    with _auth_headers_client(app) as client:
        assert (
            client.post("/api/move", json={"x": 220, "y": -15, "z": 115, "r": 42.5}).status_code
            == 200
        )
        assert client.post("/api/move", json={"x": 215, "y": -20, "z": 110}).status_code == 200
        assert client.post("/api/jog", json={"dx": 5, "dy": 0, "dz": 0}).status_code == 200
        assert client.get("/api/status").json()["pos"] == {
            "x": 220.0,
            "y": -20.0,
            "z": 110.0,
            "r": 42.5,
        }

        teach_small = client.post("/api/config/teach", json={"target": "small"})
        assert teach_small.status_code == 200
        assert teach_small.json()["pose"] == {
            "x": 220.0,
            "y": -20.0,
            "z": 110.0,
            "r": 42.5,
        }

        teach_home = client.post(
            "/api/config/teach",
            json={"target": "home", "pose": {"x": 230.0, "y": 10.0, "z": 140.0, "r": 15.0}},
        )
        assert teach_home.status_code == 200

        bad_teach = client.post(
            "/api/config/teach",
            json={"target": "large", "pose": {"x": 999.0, "y": 0.0, "z": 50.0, "r": 0.0}},
        )
        assert bad_teach.status_code == 400

        reloaded = load_config(cfg_copy)
        assert reloaded.bins["small"] == ArmPose(220.0, -20.0, 110.0, 42.5)
        assert reloaded.home_pose == ArmPose(230.0, 10.0, 140.0, 15.0)

        assert client.post("/api/home").status_code == 200
        assert client.get("/api/status").json()["pos"] == {
            "x": 230.0,
            "y": 10.0,
            "z": 140.0,
            "r": 15.0,
        }


def test_sse_events_streams_status_and_requires_auth(tmp_path: Path) -> None:
    app = _make_app(tmp_path)
    with TestClient(app) as client:
        assert client.get("/api/events?max_events=1").status_code == 401
        assert (
            client.post(
                "/api/login",
                json={"username": "operator", "password": "test-password-123"},
            ).status_code
            == 200
        )
        with client.stream("GET", "/api/events?max_events=1") as resp:
            assert resp.status_code == 200
            assert resp.headers["content-type"].startswith("text/event-stream")
            lines = [line for line in resp.iter_lines() if line]

        assert any(line == "event: status" for line in lines)
        data_line = next(line for line in lines if line.startswith("data: "))
        payload = json.loads(data_line[len("data: ") :])
        assert payload["mode"] == "idle"
        assert "busy" in payload
        assert "poses" in payload
        assert "home" in payload["poses"]
        assert payload["camera"]["kind"] == "synthetic"


def _make_mango_avi(path: Path, length_mm: float = 124.0) -> Path:
    roi = RoiSpec(x=0.30, y=0.24, w=0.40, h=0.52)
    synth = SyntheticConveyorSource(width=800, height=450, roi=roi, px_per_mm=1.35)
    frame = synth.render_single_mango_frame(length_mm=length_mm)
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"MJPG"), 10.0, (800, 450))
    assert writer.isOpened()
    for _ in range(3):
        writer.write(frame)
    writer.release()
    return path


def test_runtime_camera_source_switch_and_status_metadata(tmp_path: Path) -> None:
    cfg_copy = tmp_path / "sorter_config.json"
    shutil.copyfile(Path("config/sorter_config.json"), cfg_copy)
    video_path = _make_mango_avi(tmp_path / "demo_mangoes.avi", length_mm=124.0)
    app = _make_app(tmp_path, config_path=cfg_copy)

    with TestClient(app) as client:
        assert client.post("/api/camera-source", json={"source": "synthetic"}).status_code == 401
        assert (
            client.post(
                "/api/login",
                json={"username": "operator", "password": "test-password-123"},
            ).status_code
            == 200
        )

        initial = client.get("/api/status").json()
        assert initial["camera"]["source"] == "synthetic"
        assert initial["camera"]["kind"] == "synthetic"

        switch = client.post(
            "/api/camera-source",
            json={"source": str(video_path), "persist": True},
        )
        assert switch.status_code == 200
        assert switch.json()["camera"]["kind"] == "video"

        status = client.get("/api/status").json()
        assert status["camera"]["kind"] == "video"
        assert status["detection"] is not None
        assert status["detection"]["label"] == "LARGE"
        assert load_config(cfg_copy).vision.camera_source == str(video_path)

        # Reject invalid non-video paths without breaking the active source.
        bad = client.post("/api/camera-source", json={"source": ".env"})
        assert bad.status_code == 400
        assert client.get("/api/status").json()["camera"]["kind"] == "video"

        back = client.post("/api/camera-source", json={"source": "synthetic", "persist": True})
        assert back.status_code == 200
        assert back.json()["camera"]["kind"] == "synthetic"
        assert load_config(cfg_copy).vision.camera_source == "synthetic"


def test_startup_camera_fallback_when_unavailable(tmp_path: Path) -> None:
    app = _make_app(tmp_path, camera_source=str(tmp_path / "does_not_exist.mp4"))
    with _auth_headers_client(app) as client:
        status = client.get("/api/status").json()
        assert status["camera"]["kind"] == "synthetic"
        assert any("fell back to synthetic" in entry for entry in status["log"])


def test_versepy_jog_uses_movl_and_hold_to_jog_roundtrip(tmp_path: Path) -> None:
    driver = VersePyBridgeDriver(home_pose=_HOME, bounds=_BOUNDS, command_timeout_s=3.0)
    app = _make_app(tmp_path, driver=driver, bridge_token="bridge-secret")
    headers = {"X-Bridge-Token": "bridge-secret"}

    with _auth_headers_client(app) as client:
        assert client.post("/api/bridge/heartbeat", headers=headers, json={}).status_code == 200

        # 1. Step jog must dispatch MOVL (ptp_mode=2), never MOVJ (1).
        dispatched: dict[str, object] = {}

        def _worker() -> None:
            cmd = driver.poll_next_command(timeout_s=2.0)
            assert cmd is not None
            dispatched.update(cmd)
            driver.report_state(
                pose={"x": cmd["x"], "y": cmd["y"], "z": cmd["z"], "r": cmd["r"]},
                ack_cmd_id=cmd["id"],
            )

        t = threading.Thread(target=_worker, daemon=True)
        t.start()
        assert client.post("/api/jog", json={"dx": 10, "dy": 0, "dz": 0}).status_code == 200
        t.join(timeout=2.0)
        assert dispatched["cmd"] == "move"
        assert dispatched["ptp_mode"] == 2

        # 2. Continuous Hold-to-Jog dispatches SetJOGCmd code=1 and auto-stops at bound.
        start = client.post("/api/jog-hold", json={"axis": "x+"})
        assert start.status_code == 200
        cmd1 = driver.poll_next_command(timeout_s=1.0)
        assert cmd1 is not None
        assert cmd1["cmd"] == "jog_hold"
        assert cmd1["code"] == 1
        assert cmd1["is_joint"] is False

        # Keepalive on same axis should not enqueue a duplicate command.
        assert client.post("/api/jog-hold", json={"axis": "x+"}).status_code == 200
        assert driver.poll_next_command(timeout_s=0.05) is None

        # Reaching upper X bound auto-enqueues idle (code=0).
        driver.report_state(pose={"x": 320.0, "y": 0.0, "z": 145.0, "r": 0.0})
        auto_stop = driver.poll_next_command(timeout_s=1.0)
        assert auto_stop is not None
        assert auto_stop["cmd"] == "jog_hold"
        assert auto_stop["code"] == 0

        # Explicit idle release always succeeds cleanly.
        assert client.post("/api/jog-hold", json={"axis": "idle"}).status_code == 200


def test_mock_hold_to_jog_moves_linearly_and_watchdog_stops(tmp_path: Path) -> None:
    app = _make_app(tmp_path)
    app.state.controller._jog_watchdog_timeout_s = 0.25

    with _auth_headers_client(app) as client:
        assert client.post("/api/jog-hold", json={"axis": "x+"}).status_code == 200
        time.sleep(0.16)
        mid = client.get("/api/status").json()
        assert mid["pos"]["x"] > 240.0
        assert mid["pos"]["y"] == 0.0
        assert mid["pos"]["z"] == 145.0
        assert mid["jogAxis"] == "x+"

        # Let dead-man watchdog expire without keepalive.
        time.sleep(0.30)
        after = client.get("/api/status").json()
        assert after["jogAxis"] == "idle"
        assert any("auto-stopped" in line for line in after["log"])


def test_speed_control_and_single_roundtrip_bridge_pose(tmp_path: Path) -> None:
    driver = VersePyBridgeDriver(home_pose=_HOME, bounds=_BOUNDS, command_timeout_s=3.0)
    app = _make_app(tmp_path, driver=driver, bridge_token="bridge-secret")
    headers = {"X-Bridge-Token": "bridge-secret"}

    with _auth_headers_client(app) as client:
        assert client.post("/api/bridge/heartbeat", headers=headers, json={}).status_code == 200

        # Invalid speed values rejected with 400.
        assert client.post("/api/speed", json={"ratio": 5}).status_code == 400
        assert client.post("/api/speed", json={"ratio": 150}).status_code == 400

        # Valid speed update dispatches command to DobotLab and updates status.
        ok = client.post("/api/speed", json={"ratio": 80})
        assert ok.status_code == 200
        assert ok.json() == {"ok": True, "ratio": 80}
        assert client.get("/api/status").json()["speedRatio"] == 80

        # Single-roundtrip GET /api/bridge/next updates live pose AND fetches the speed command.
        nxt = client.get(
            "/api/bridge/next?timeout=0.1&x=255.0&y=-15.0&z=130.0&r=12.5",
            headers=headers,
        )
        assert nxt.status_code == 200
        cmd = nxt.json()["command"]
        assert cmd is not None
        assert cmd["cmd"] == "speed"
        assert cmd["ratio"] == 80
        assert client.get("/api/status").json()["pos"] == {
            "x": 255.0,
            "y": -15.0,
            "z": 130.0,
            "r": 12.5,
        }


def test_radial_reach_bounds_block_outer_corners_and_allow_inward_recovery(tmp_path: Path) -> None:
    driver = VersePyBridgeDriver(home_pose=_HOME, bounds=_BOUNDS, command_timeout_s=3.0)
    app = _make_app(tmp_path, driver=driver, bridge_token="bridge-secret")
    headers = {"X-Bridge-Token": "bridge-secret"}

    with _auth_headers_client(app) as client:
        assert client.post("/api/bridge/heartbeat", headers=headers, json={}).status_code == 200

        # Outer corner (260, 200) is inside the box [100..320, -220..220] but radial reach = 328mm > 310mm.
        outer = client.post("/api/move", json={"x": 260, "y": 200, "z": 100})
        assert outer.status_code == 400
        assert "outer arm reach" in outer.json()["detail"].lower()

        # Inner dead-zone (110, 0) is inside box X>=100 but radial reach = 110mm < 145mm.
        inner = client.post("/api/move", json={"x": 110, "y": 0, "z": 100})
        assert inner.status_code == 400
        assert "inner joint limit" in inner.json()["detail"].lower()

        # At outer radial arc (220, 220 -> R=311.1mm), outward x+ and y+ are blocked,
        # while inward x- recovery is allowed!
        driver.report_state(pose={"x": 220.0, "y": 220.0, "z": 100.0, "r": 0.0})
        assert client.post("/api/jog-hold", json={"axis": "x+"}).status_code == 400
        assert client.post("/api/jog-hold", json={"axis": "y+"}).status_code == 400
        assert client.post("/api/jog-hold", json={"axis": "x-"}).status_code == 200
        cmd = driver.poll_next_command(timeout_s=1.0)
        assert cmd is not None and cmd["cmd"] == "jog_hold" and cmd["axis"] == "x-"
        assert client.post("/api/jog-hold", json={"axis": "idle"}).status_code == 200

        # Status includes bounds for UI sync.
        bounds = client.get("/api/status").json()["bounds"]
        assert bounds["radiusMin"] == 145.0
        assert bounds["radiusMax"] == 310.0


def test_full_circle_annular_bounds_accept_side_and_rear_poses(tmp_path: Path) -> None:
    cfg = load_config(Path("config/sorter_config.json"))
    assert cfg.workspace_bounds.x_min == -310.0
    assert cfg.workspace_bounds.r_min == -135.0
    assert cfg.workspace_bounds.r_max == 135.0

    driver = MockSimDriver(
        home_pose=cfg.home_pose, bounds=cfg.workspace_bounds, move_duration_s=0.0
    )
    app = _make_app(tmp_path, driver=driver, config_path=Path("config/sorter_config.json"))
    with _auth_headers_client(app) as client:
        # Side (+Y) and rear (-X, -Y) poses inside R 145..310 mm succeed.
        assert client.post("/api/move", json={"x": 0, "y": 240, "z": 100}).status_code == 200
        assert client.post("/api/move", json={"x": -180, "y": -160, "z": 100}).status_code == 200

        # Inner dead-zone (R=100 < 145) and outer corner (R=339 > 310) rejected.
        assert client.post("/api/move", json={"x": 0, "y": 100, "z": 100}).status_code == 400
        assert client.post("/api/move", json={"x": -240, "y": -240, "z": 100}).status_code == 400


def test_versepy_joint_j1_coalescing_stop_and_joints_telemetry(tmp_path: Path) -> None:
    driver = VersePyBridgeDriver(home_pose=_HOME, bounds=_BOUNDS, command_timeout_s=3.0)
    app = _make_app(tmp_path, driver=driver, bridge_token="bridge-secret")
    headers = {"X-Bridge-Token": "bridge-secret"}

    with _auth_headers_client(app) as client:
        assert client.post("/api/bridge/heartbeat", headers=headers, json={}).status_code == 200

        # Rapid j1+ followed by j1- before polling coalesces to only j1- (code=2, is_joint=True).
        assert client.post("/api/jog-hold", json={"axis": "j1+"}).status_code == 200
        assert client.post("/api/jog-hold", json={"axis": "j1-"}).status_code == 200
        cmd = driver.poll_next_command(timeout_s=1.0)
        assert cmd is not None
        assert cmd["cmd"] == "jog_hold"
        assert cmd["axis"] == "j1-"
        assert cmd["code"] == 2
        assert cmd["is_joint"] is True
        assert driver.poll_next_command(timeout_s=0.05) is None

        # Stopping joint jog enqueues idle (code=0) with matching is_joint=True (J0).
        assert client.post("/api/jog-hold", json={"axis": "idle"}).status_code == 200
        stop_cmd = driver.poll_next_command(timeout_s=1.0)
        assert stop_cmd is not None
        assert stop_cmd["cmd"] == "jog_hold"
        assert stop_cmd["code"] == 0
        assert stop_cmd["is_joint"] is True

        # Joints telemetry propagates via /api/bridge/next, /heartbeat, and /state -> /api/status.
        nxt = client.get(
            "/api/bridge/next?timeout=0.05&x=240&y=0&z=145&r=0&j1=45.5&j2=10.0&j3=20.0&j4=-5.0",
            headers=headers,
        )
        assert nxt.status_code == 200
        assert client.get("/api/status").json()["joints"] == [45.5, 10.0, 20.0, -5.0]

        hb = client.post(
            "/api/bridge/heartbeat",
            headers=headers,
            json={"joints": [-30.0, 12.5, 18.0, 15.0]},
        )
        assert hb.status_code == 200
        assert client.get("/api/status").json()["joints"] == [-30.0, 12.5, 18.0, 15.0]

        st = client.post(
            "/api/bridge/state",
            headers=headers,
            json={"joints": [60.0, 15.0, 25.0, 0.0]},
        )
        assert st.status_code == 200
        assert client.get("/api/status").json()["joints"] == [60.0, 15.0, 25.0, 0.0]


def test_mock_joint_j1_rotates_around_base_preserving_radius(tmp_path: Path) -> None:
    full_bounds = WorkspaceBounds(
        x_min=-310.0,
        x_max=320.0,
        y_min=-310.0,
        y_max=310.0,
        z_min=-60.0,
        z_max=150.0,
        r_min=-135.0,
        r_max=135.0,
        radius_min=145.0,
        radius_max=310.0,
    )
    driver = MockSimDriver(home_pose=_HOME, bounds=full_bounds, move_duration_s=0.0)
    app = _make_app(tmp_path, driver=driver)

    with _auth_headers_client(app) as client:
        assert client.post("/api/jog-hold", json={"axis": "j1+"}).status_code == 200
        time.sleep(0.18)
        assert client.post("/api/jog-hold", json={"axis": "idle"}).status_code == 200

        status = client.get("/api/status").json()
        pos = status["pos"]
        radius = (pos["x"] ** 2 + pos["y"] ** 2) ** 0.5
        assert abs(radius - 240.0) < 0.2
        assert pos["y"] > 0.0
        assert status["joints"][0] > 0.0
