"""Frontend static asset serving, MIME type, security, and modern markup tests."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from backend.app import create_app
from backend.auth import AuthConfig
from backend.dobot_bridge import ArmPose, MockSimDriver, WorkspaceBounds

_BOUNDS = WorkspaceBounds(100.0, 320.0, -220.0, 220.0, -60.0, 180.0)
_HOME = ArmPose(240.0, 0.0, 145.0, 0.0)


def _make_app(tmp_path: Path):
    auth_cfg = AuthConfig(
        admin_user="operator",
        admin_password="test-password-123",
        secret_key="test-secret-key-for-frontend-tests",
        users_file=str(tmp_path / "users.json"),
    )
    driver = MockSimDriver(home_pose=_HOME, bounds=_BOUNDS, move_duration_s=0.0)
    return create_app(auth_config=auth_cfg, driver=driver, start_vision=False)


def test_static_css_and_es_module_routes_and_traversal_guard(tmp_path: Path) -> None:
    app = _make_app(tmp_path)
    with TestClient(app) as client:
        for css_path in ("/styles/tokens.css", "/styles/app.css"):
            resp = client.get(css_path)
            assert resp.status_code == 200
            assert resp.headers["content-type"].startswith("text/css")

        for js_path in ("/js/api.js", "/js/login.js", "/js/admin.js", "/js/control.js"):
            resp = client.get(js_path)
            assert resp.status_code == 200
            assert resp.headers["content-type"].startswith("text/javascript")

        assert client.get("/styles/missing.css").status_code == 404
        assert client.get("/js/missing.js").status_code == 404
        assert client.get("/styles/..%2F..%2F.env").status_code == 404
        assert client.get("/js/..%2F..%2F.env").status_code == 404


def test_html_pages_follow_modern_structure_and_safety_boundaries() -> None:
    pages = {
        "login": Path("frontend/login.html").read_text(encoding="utf-8"),
        "admin": Path("frontend/admin.html").read_text(encoding="utf-8"),
        "control": Path("frontend/control.html").read_text(encoding="utf-8"),
    }

    for name, html in pages.items():
        assert "onclick=" not in html, f"{name}.html should not use inline onclick handlers"
        assert "style=" not in html, f"{name}.html should not use inline style attributes"
        assert 'href="/styles/tokens.css"' in html
        assert 'href="/styles/app.css"' in html
        assert 'type="module"' in html

    assert 'autocomplete="username"' in pages["login"]
    assert 'closedby="any"' in pages["login"]
    assert "Dumango" not in pages["login"]

    for name in ("admin", "control"):
        assert "Does not replace a physical hardware E-stop." in pages[name]
        assert 'id="bridgePill"' in pages[name]

    assert 'id="cameraSourceForm"' in pages["admin"]
    assert 'id="resetCountsDialog"' in pages["admin"]
    assert 'closedby="any"' in pages["admin"]

    assert 'id="workspaceSvg"' in pages["control"]
    assert 'data-teach-pose="home"' in pages["control"]
    assert 'id="kbdToggleBtn"' in pages["control"]
    assert 'id="cameraDrawer"' in pages["control"]
    assert 'data-step="hold"' in pages["control"]
    assert 'data-axis="x+" ' in pages["control"] or 'data-axis="x+"' in pages["control"]
    assert 'data-axis="j1+"' in pages["control"]
    assert 'data-axis="j1-"' in pages["control"]
    assert 'data-jog-frame="joint" aria-pressed="true"' in pages["control"]
    assert 'id="speedSlider"' in pages["control"]
    assert 'id="mapOuterArc"' in pages["control"]
    assert 'id="mapInnerArc"' in pages["control"]
    start_bat = Path("start.bat").read_text(encoding="utf-8")
    assert start_bat.isascii(), "start.bat must be pure ASCII for Windows cmd.exe compatibility"
    assert ":create_venv" in start_bat
    assert "sys.version_info >= (3, 10)" in start_bat
