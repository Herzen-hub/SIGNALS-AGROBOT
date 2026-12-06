"""Authentication, session cookie, registration, and login.html hygiene tests."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from backend.app import create_app
from backend.auth import AuthConfig
from backend.dobot_bridge import ArmPose, MockSimDriver, WorkspaceBounds

_BOUNDS = WorkspaceBounds(
    x_min=100.0,
    x_max=320.0,
    y_min=-220.0,
    y_max=220.0,
    z_min=-60.0,
    z_max=180.0,
)
_HOME = ArmPose(240.0, 0.0, 145.0, 0.0)


def _make_auth_app(tmp_path: Path, allow_registration: bool = False):
    auth_cfg = AuthConfig(
        admin_user="operator",
        admin_password="test-password-123",
        secret_key="test-secret-key-for-hmac-signing",
        allow_registration=allow_registration,
        users_file=str(tmp_path / "users.json"),
    )
    driver = MockSimDriver(home_pose=_HOME, bounds=_BOUNDS, move_duration_s=0.0)
    return create_app(
        auth_config=auth_cfg,
        driver=driver,
        bridge_token="bridge-secret",
        start_vision=False,
    )


def test_login_cookie_protected_routes_and_logout(tmp_path: Path) -> None:
    app = _make_auth_app(tmp_path)
    with TestClient(app) as client:
        assert client.get("/api/status").status_code == 401
        page_resp = client.get("/admin.html", follow_redirects=False)
        assert page_resp.status_code == 302
        assert page_resp.headers["location"] == "/login.html"

        bad = client.post(
            "/api/login",
            json={"username": "operator", "password": "wrong-password"},
        )
        assert bad.status_code == 401

        ok = client.post(
            "/api/login",
            json={"username": "operator", "password": "test-password-123"},
        )
        assert ok.status_code == 200
        set_cookie = ok.headers.get("set-cookie", "").lower()
        assert "agrobotics_session=" in set_cookie
        assert "httponly" in set_cookie
        assert "samesite=lax" in set_cookie

        assert client.get("/api/status").status_code == 200
        assert client.get("/admin.html").status_code == 200
        assert client.get("/control.html").status_code == 200

        logout = client.post("/api/logout")
        assert logout.status_code == 200
        assert client.get("/api/status").status_code == 401


def test_registration_gated_and_hashes_with_scrypt(tmp_path: Path) -> None:
    blocked_app = _make_auth_app(tmp_path, allow_registration=False)
    with TestClient(blocked_app) as client:
        resp = client.post(
            "/api/register",
            json={"username": "newop", "password": "strong-password"},
        )
        assert resp.status_code == 403

    open_app = _make_auth_app(tmp_path, allow_registration=True)
    with TestClient(open_app) as client:
        resp = client.post(
            "/api/register",
            json={"username": "newop", "password": "strong-password"},
        )
        assert resp.status_code == 200

        users_raw = (tmp_path / "users.json").read_text(encoding="utf-8")
        assert "strong-password" not in users_raw
        assert "scrypt$" in users_raw

        login = client.post(
            "/api/login",
            json={"username": "newop", "password": "strong-password"},
        )
        assert login.status_code == 200
        assert client.get("/api/status").status_code == 200


def test_login_html_has_no_hardcoded_credentials() -> None:
    html = Path("frontend/login.html").read_text(encoding="utf-8")
    assert "Dumango" not in html
    assert "STORAGE_KEY" not in html
    assert 'id="setupBanner"' in html


def test_health_reports_auth_configured_state(tmp_path: Path) -> None:
    for raw_pw, expected in (
        ("", False),
        ("replace-with-strong-password", False),
        ("real-operator-pass-99", True),
    ):
        cfg = AuthConfig(
            admin_user="operator",
            admin_password=raw_pw,
            secret_key="test-secret-key-for-health-check",
            users_file=str(tmp_path / f"users_{expected}_{len(raw_pw)}.json"),
        )
        driver = MockSimDriver(home_pose=_HOME, bounds=_BOUNDS, move_duration_s=0.0)
        app = create_app(auth_config=cfg, driver=driver, start_vision=False)
        with TestClient(app) as client:
            resp = client.get("/api/health")
            assert resp.status_code == 200
            data = resp.json()
            assert data["ok"] is True
            assert data["authConfigured"] is expected
