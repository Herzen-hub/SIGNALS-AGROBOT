"""Sorter controller, manual bounds, E-stop preemption, MJPEG, and VersePy bridge tests."""

from __future__ import annotations

from pathlib import Path
import threading
import time

from fastapi.testclient import TestClient

from backend.app import create_app
from backend.auth import AuthConfig
from backend.dobot_bridge import ArmPose, MockSimDriver, VersePyBridgeDriver, WorkspaceBounds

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


def _make_app(tmp_path: Path, driver=None, bridge_token: str = "bridge-secret"):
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
        auth_config=auth_cfg,
        driver=resolved_driver,
        bridge_token=bridge_token,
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
