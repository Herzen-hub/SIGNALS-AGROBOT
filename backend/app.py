"""FastAPI web application serving AgroBotics UI, vision feed, and Dobot control API."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
import hmac
import json
import os
from pathlib import Path
import socket
import time
from typing import Literal

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, StreamingResponse
from pydantic import BaseModel

from backend.auth import AuthConfig, AuthService, SESSION_COOKIE_NAME
from backend.dobot_bridge import (
    ArmBusyError,
    ArmDriver,
    ArmPose,
    BridgeDisconnectedError,
    MotionAbortedError,
    VersePyBridgeDriver,
    WorkspaceError,
    create_driver,
)
from backend.sorter import SorterConfig, SorterController, load_config
from backend.vision import (
    CameraSourceError,
    SyntheticConveyorSource,
    VisionPipeline,
    create_camera_source,
)

REPO_ROOT = Path(__file__).resolve().parents[1]
FRONTEND_DIR = REPO_ROOT / "frontend"
ASSETS_DIR = FRONTEND_DIR / "assets"
STYLES_DIR = FRONTEND_DIR / "styles"
JS_DIR = FRONTEND_DIR / "js"


class LoginRequest(BaseModel):
    username: str
    password: str


class AutoRequest(BaseModel):
    on: bool


class ThresholdsRequest(BaseModel):
    smallMax: float
    medMax: float


class JogRequest(BaseModel):
    dx: float = 0.0
    dy: float = 0.0
    dz: float = 0.0


class JogHoldRequest(BaseModel):
    axis: Literal[
        "idle",
        "x+",
        "x-",
        "y+",
        "y-",
        "z+",
        "z-",
        "r+",
        "r-",
        "j1+",
        "j1-",
        "j2+",
        "j2-",
        "j3+",
        "j3-",
        "j4+",
        "j4-",
    ]
    isJoint: bool = False


class SpeedRequest(BaseModel):
    ratio: int


class MoveRequest(BaseModel):
    x: float
    y: float
    z: float
    r: float | None = None


class ClawRequest(BaseModel):
    closed: bool


class BridgeStateRequest(BaseModel):
    pose: dict[str, float] | None = None
    joints: list[float] | None = None
    clawClosed: bool | None = None
    conveyorRunning: bool | None = None
    ackCmdId: str | None = None
    ackEstopSeq: int | None = None
    error: str | None = None


class BridgeHeartbeatRequest(BaseModel):
    pose: dict[str, float] | None = None
    joints: list[float] | None = None
    clawClosed: bool | None = None
    conveyorRunning: bool | None = None
    ackEstopSeq: int | None = None


class TeachPoseRequest(BaseModel):
    target: Literal["home", "small", "medium", "large"]
    pose: dict[str, float] | None = None


class CameraSourceRequest(BaseModel):
    source: str
    persist: bool = False


class CalibrateCamRequest(BaseModel):
    knownLengthMm: float = 100.0


def create_app(
    config_path: str | Path | None = None,
    auth_config: AuthConfig | None = None,
    driver: ArmDriver | None = None,
    bridge_token: str | None = None,
    camera_source: str | None = None,
    start_vision: bool = True,
) -> FastAPI:
    """Construct an isolated FastAPI application instance."""
    load_dotenv(REPO_ROOT / ".env", override=False)

    sorter_cfg: SorterConfig = load_config(config_path)
    resolved_auth_cfg = auth_config or AuthConfig.from_env()
    auth_service = AuthService(resolved_auth_cfg)

    if driver is None:
        driver_name = os.getenv("DOBOT_DRIVER", "versepy")
        ws_url = os.getenv("DOBOTLINK_WS_URL", "ws://127.0.0.1:9090")
        resolved_driver = create_driver(
            driver_name=driver_name,
            home_pose=sorter_cfg.home_pose,
            bounds=sorter_cfg.workspace_bounds,
            ws_url=ws_url,
        )
    else:
        resolved_driver = driver

    expected_bridge_token = (
        os.getenv("DOBOT_BRIDGE_TOKEN", "").strip()
        if bridge_token is None
        else bridge_token.strip()
    )

    desired_camera = (
        camera_source
        if camera_source is not None
        else os.getenv("CAMERA_SOURCE", sorter_cfg.vision.camera_source)
    )
    camera_fallback_note: str | None = None
    try:
        source, normalized_camera = create_camera_source(desired_camera, sorter_cfg.vision)
        sorter_cfg.vision.camera_source = normalized_camera
    except (CameraSourceError, ValueError) as exc:
        camera_fallback_note = (
            f"Camera source '{desired_camera}' unavailable ({exc}); fell back to synthetic."
        )
        source = SyntheticConveyorSource(
            width=sorter_cfg.vision.frame_width,
            height=sorter_cfg.vision.frame_height,
            roi=sorter_cfg.vision.roi,
            px_per_mm=sorter_cfg.vision.px_per_mm,
        )
        sorter_cfg.vision.camera_source = "synthetic"

    vision = VisionPipeline(
        source=source,
        config=sorter_cfg.vision,
        small_max_mm=sorter_cfg.small_max_mm,
        med_max_mm=sorter_cfg.med_max_mm,
    )
    controller = SorterController(
        config=sorter_cfg,
        driver=resolved_driver,
        vision=vision,
    )
    if camera_fallback_note is not None:
        controller._add_log(camera_fallback_note)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        if start_vision:
            vision.start()
        try:
            yield
        finally:
            controller.close()

    app = FastAPI(title="AgroBotics Mango Sorter", lifespan=lifespan)
    app.state.controller = controller
    app.state.vision = vision
    app.state.driver = resolved_driver
    app.state.auth = auth_service

    def _current_user(request: Request) -> str | None:
        token = request.cookies.get(SESSION_COOKIE_NAME)
        return auth_service.verify_session_token(token)

    def require_user(request: Request) -> str:
        user = _current_user(request)
        if not user:
            raise HTTPException(status_code=401, detail="Authentication required.")
        return user

    def require_bridge_access(
        request: Request,
        x_bridge_token: str | None = Header(default=None, alias="X-Bridge-Token"),
    ) -> None:
        if expected_bridge_token:
            if not x_bridge_token or not hmac.compare_digest(
                x_bridge_token, expected_bridge_token
            ):
                raise HTTPException(status_code=401, detail="Invalid bridge token.")
            return
        client_host = request.client.host if request.client else ""
        if client_host not in {"127.0.0.1", "::1", "localhost", "testclient"}:
            raise HTTPException(
                status_code=403,
                detail="Bridge access requires DOBOT_BRIDGE_TOKEN for non-loopback hosts.",
            )

    def _handle_control_error(exc: Exception) -> JSONResponse:
        if isinstance(exc, (WorkspaceError, ValueError)):
            return JSONResponse(status_code=400, content={"detail": str(exc)})
        if isinstance(exc, (BridgeDisconnectedError, CameraSourceError)):
            return JSONResponse(status_code=503, content={"detail": str(exc)})
        if isinstance(exc, (MotionAbortedError, ArmBusyError)):
            return JSONResponse(status_code=409, content={"detail": str(exc)})
        return JSONResponse(status_code=500, content={"detail": str(exc)})

    @app.get("/")
    def root(request: Request) -> RedirectResponse:
        target = "/admin.html" if _current_user(request) else "/login.html"
        return RedirectResponse(url=target, status_code=302)

    _NO_CACHE_HEADERS = {"Cache-Control": "no-cache"}

    @app.get("/login.html")
    def login_page() -> FileResponse:
        return FileResponse(FRONTEND_DIR / "login.html", headers=_NO_CACHE_HEADERS)

    @app.get("/admin.html")
    def admin_page(request: Request) -> Response:
        if not _current_user(request):
            return RedirectResponse(url="/login.html", status_code=302)
        return FileResponse(FRONTEND_DIR / "admin.html", headers=_NO_CACHE_HEADERS)

    @app.get("/control.html")
    def control_page(request: Request) -> Response:
        if not _current_user(request):
            return RedirectResponse(url="/login.html", status_code=302)
        return FileResponse(FRONTEND_DIR / "control.html", headers=_NO_CACHE_HEADERS)

    def _serve_static_file(
        base_dir: Path,
        filename: str,
        media_type: str | None = None,
        no_cache: bool = False,
    ) -> FileResponse:
        resolved = (base_dir / filename).resolve()
        root = base_dir.resolve()
        if root not in resolved.parents or not resolved.is_file():
            raise HTTPException(status_code=404, detail="Asset not found.")
        headers = _NO_CACHE_HEADERS if no_cache else None
        return FileResponse(resolved, media_type=media_type, headers=headers)

    @app.get("/assets/{filename:path}")
    def asset_file(filename: str) -> FileResponse:
        return _serve_static_file(ASSETS_DIR, filename)

    @app.get("/styles/{filename:path}")
    def style_file(filename: str) -> FileResponse:
        mt = "text/css; charset=utf-8" if filename.endswith(".css") else None
        return _serve_static_file(STYLES_DIR, filename, media_type=mt, no_cache=True)

    @app.get("/js/{filename:path}")
    def js_file(filename: str) -> FileResponse:
        mt = "text/javascript; charset=utf-8" if filename.endswith(".js") else None
        return _serve_static_file(JS_DIR, filename, media_type=mt, no_cache=True)

    @app.get("/api/health")
    def health() -> dict[str, bool]:
        return {
            "ok": True,
            "authConfigured": auth_service.has_configured_login(),
            "registrationEnabled": resolved_auth_cfg.allow_registration,
        }

    @app.post("/api/login")
    def api_login(body: LoginRequest, response: Response) -> dict[str, object]:
        if not auth_service.authenticate(body.username, body.password):
            raise HTTPException(status_code=401, detail="Invalid user or password.")
        token = auth_service.create_session_token(body.username.strip())
        response.set_cookie(
            key=SESSION_COOKIE_NAME,
            value=token,
            httponly=True,
            samesite="lax",
            secure=resolved_auth_cfg.cookie_secure,
            max_age=resolved_auth_cfg.session_ttl_s,
            path="/",
        )
        return {"ok": True, "user": body.username.strip()}

    @app.post("/api/register")
    def api_register(body: LoginRequest) -> dict[str, bool]:
        try:
            auth_service.register(body.username, body.password)
            return {"ok": True}
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except FileExistsError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/logout")
    def api_logout(response: Response) -> dict[str, bool]:
        response.delete_cookie(key=SESSION_COOKIE_NAME, path="/")
        return {"ok": True}

    @app.get("/api/status")
    def api_status(_user: str = Depends(require_user)) -> dict[str, object]:
        return controller.get_status()

    @app.get("/api/events")
    async def api_events(
        request: Request,
        max_events: int | None = Query(default=None, ge=1, le=100),
        _user: str = Depends(require_user),
    ) -> StreamingResponse:
        async def event_stream():
            loop = asyncio.get_running_loop()
            wake = asyncio.Event()
            controller.subscribe(loop, wake)
            sent = 0
            last_payload: str | None = None
            last_emit = time.monotonic()
            try:
                while not controller.is_closed:
                    if await request.is_disconnected():
                        break
                    payload = json.dumps(controller.get_status(), separators=(",", ":"))
                    now = time.monotonic()
                    if payload != last_payload:
                        last_payload = payload
                        last_emit = now
                        yield f"event: status\ndata: {payload}\n\n"
                        sent += 1
                        if max_events is not None and sent >= max_events:
                            break
                    elif (now - last_emit) >= 15.0:
                        last_emit = now
                        yield ": keepalive\n\n"

                    wake.clear()
                    try:
                        await asyncio.wait_for(wake.wait(), timeout=0.5)
                    except asyncio.TimeoutError:
                        pass
            finally:
                controller.unsubscribe(loop, wake)

        return StreamingResponse(
            event_stream(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )

    @app.get("/api/video_feed")
    def api_video_feed(_user: str = Depends(require_user)) -> StreamingResponse:
        return StreamingResponse(
            vision.mjpeg_frames(),
            media_type="multipart/x-mixed-replace; boundary=frame",
        )

    @app.post("/api/auto")
    def api_auto(body: AutoRequest, _user: str = Depends(require_user)) -> Response:
        try:
            controller.set_auto(body.on)
            return JSONResponse(status_code=200, content={"ok": True})
        except Exception as exc:
            return _handle_control_error(exc)

    @app.post("/api/stop")
    def api_stop(_user: str = Depends(require_user)) -> dict[str, bool]:
        controller.emergency_stop()
        return {"ok": True}

    @app.post("/api/reset-counts")
    def api_reset_counts(_user: str = Depends(require_user)) -> dict[str, bool]:
        controller.reset_counts()
        return {"ok": True}

    @app.post("/api/calibrate-cam")
    def api_calibrate_cam(
        body: CalibrateCamRequest | None = None,
        _user: str = Depends(require_user),
    ) -> Response:
        try:
            known_mm = body.knownLengthMm if body is not None else 100.0
            px_per_mm = controller.calibrate_camera(known_length_mm=known_mm)
            return JSONResponse(status_code=200, content={"ok": True, "pxPerMm": px_per_mm})
        except Exception as exc:
            return _handle_control_error(exc)

    @app.post("/api/camera-source")
    def api_camera_source(
        body: CameraSourceRequest,
        _user: str = Depends(require_user),
    ) -> Response:
        try:
            camera = controller.set_camera_source(body.source, persist=body.persist)
            return JSONResponse(status_code=200, content={"ok": True, "camera": camera})
        except Exception as exc:
            return _handle_control_error(exc)

    @app.post("/api/thresholds")
    def api_thresholds(body: ThresholdsRequest, _user: str = Depends(require_user)) -> Response:
        try:
            controller.set_thresholds(body.smallMax, body.medMax)
            return JSONResponse(status_code=200, content={"ok": True})
        except Exception as exc:
            return _handle_control_error(exc)

    @app.post("/api/home")
    def api_home(_user: str = Depends(require_user)) -> Response:
        try:
            controller.home()
            return JSONResponse(status_code=200, content={"ok": True})
        except Exception as exc:
            return _handle_control_error(exc)

    @app.post("/api/jog")
    def api_jog(body: JogRequest, _user: str = Depends(require_user)) -> Response:
        try:
            controller.jog(body.dx, body.dy, body.dz)
            return JSONResponse(status_code=200, content={"ok": True})
        except Exception as exc:
            return _handle_control_error(exc)

    @app.post("/api/jog-hold")
    def api_jog_hold(body: JogHoldRequest, _user: str = Depends(require_user)) -> Response:
        try:
            controller.jog_hold(body.axis, is_joint=body.isJoint)
            return JSONResponse(status_code=200, content={"ok": True, "axis": body.axis})
        except Exception as exc:
            return _handle_control_error(exc)

    @app.post("/api/speed")
    def api_speed(body: SpeedRequest, _user: str = Depends(require_user)) -> Response:
        try:
            ratio = controller.set_speed(body.ratio)
            return JSONResponse(status_code=200, content={"ok": True, "ratio": ratio})
        except Exception as exc:
            return _handle_control_error(exc)

    @app.post("/api/move")
    def api_move(body: MoveRequest, _user: str = Depends(require_user)) -> Response:
        try:
            controller.move(body.x, body.y, body.z, body.r)
            return JSONResponse(status_code=200, content={"ok": True})
        except Exception as exc:
            return _handle_control_error(exc)

    @app.post("/api/claw")
    def api_claw(body: ClawRequest, _user: str = Depends(require_user)) -> Response:
        try:
            controller.set_claw(body.closed)
            return JSONResponse(status_code=200, content={"ok": True})
        except Exception as exc:
            return _handle_control_error(exc)

    @app.post("/api/config/teach")
    def api_teach_pose(body: TeachPoseRequest, _user: str = Depends(require_user)) -> Response:
        try:
            explicit_pose: ArmPose | None = None
            if body.pose is not None:
                current_r = float(controller.get_status()["pos"]["r"])
                explicit_pose = ArmPose(
                    x=float(body.pose["x"]),
                    y=float(body.pose["y"]),
                    z=float(body.pose["z"]),
                    r=float(body.pose.get("r", current_r)),
                )
            taught = controller.teach_pose(body.target, pose=explicit_pose)
            return JSONResponse(
                status_code=200,
                content={"ok": True, "target": body.target, "pose": taught.to_dict()},
            )
        except KeyError as exc:
            return JSONResponse(
                status_code=400, content={"detail": f"Missing pose coordinate: {exc}"}
            )
        except Exception as exc:
            return _handle_control_error(exc)

    @app.get("/api/bridge/ping")
    def api_bridge_ping(_auth: None = Depends(require_bridge_access)) -> dict[str, object]:
        state = resolved_driver.get_state()
        return {"ok": True, "bridge": "agrobotics", "driver": state.driver_name}

    @app.get("/api/bridge/next")
    async def api_bridge_next(
        timeout: float = Query(default=0.5, ge=0.0, le=15.0),
        x: float | None = Query(default=None),
        y: float | None = Query(default=None),
        z: float | None = Query(default=None),
        r: float | None = Query(default=None),
        j1: float | None = Query(default=None),
        j2: float | None = Query(default=None),
        j3: float | None = Query(default=None),
        j4: float | None = Query(default=None),
        _auth: None = Depends(require_bridge_access),
    ) -> dict[str, object]:
        if isinstance(resolved_driver, VersePyBridgeDriver):
            pose = None
            if x is not None and y is not None and z is not None:
                pose = {"x": x, "y": y, "z": z}
                if r is not None:
                    pose["r"] = r
            joints = (
                [j1, j2, j3, j4]
                if (j1 is not None and j2 is not None and j3 is not None and j4 is not None)
                else None
            )
            cmd = await asyncio.to_thread(
                resolved_driver.poll_next_command, timeout, pose, joints=joints
            )
            return {"command": cmd}
        return {"command": None}

    @app.post("/api/bridge/heartbeat")
    async def api_bridge_heartbeat(
        body: BridgeHeartbeatRequest,
        wait: float = Query(default=0.0, ge=0.0, le=5.0),
        _auth: None = Depends(require_bridge_access),
    ) -> dict[str, object]:
        if isinstance(resolved_driver, VersePyBridgeDriver):
            return await asyncio.to_thread(
                resolved_driver.record_heartbeat,
                pose=body.pose,
                claw_closed=body.clawClosed,
                conveyor_running=body.conveyorRunning,
                ack_estop_seq=body.ackEstopSeq,
                wait_s=wait,
                joints=body.joints,
            )
        return {
            "ok": True,
            "bridgeConnected": False,
            "estopPending": False,
            "estopSeq": 0,
            "busy": False,
            "activeCommand": None,
        }

    @app.post("/api/bridge/state")
    def api_bridge_state(
        body: BridgeStateRequest,
        _auth: None = Depends(require_bridge_access),
    ) -> dict[str, object]:
        if isinstance(resolved_driver, VersePyBridgeDriver):
            state = resolved_driver.report_state(
                pose=body.pose,
                claw_closed=body.clawClosed,
                conveyor_running=body.conveyorRunning,
                ack_cmd_id=body.ackCmdId,
                ack_estop_seq=body.ackEstopSeq,
                error=body.error,
                joints=body.joints,
            )
            return {"ok": True, "bridgeConnected": state.bridge_connected}
        return {"ok": True, "bridgeConnected": False}

    return app


app = create_app()


def _detect_lan_ip() -> str | None:
    """Best-effort detection of this PC's local Wi-Fi/Ethernet IPv4 address."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect(("192.0.2.1", 80))
            ip = sock.getsockname()[0]
            if ip and not ip.startswith("127."):
                return ip
    except OSError:
        return None
    return None


if __name__ == "__main__":
    import uvicorn

    load_dotenv(REPO_ROOT / ".env", override=False)
    host = os.getenv("AGROBOT_HOST", "0.0.0.0")
    port = int(os.getenv("AGROBOT_PORT", "8000"))
    lan_ip = _detect_lan_ip() if host in {"0.0.0.0", "::"} else None

    print("=" * 60)
    print("  AgroBotics Mango Sorter Web App")
    print(f"  Open on this PC:   http://127.0.0.1:{port}")
    if lan_ip:
        print(f"  Open on Wi-Fi:     http://{lan_ip}:{port}")
    print("  Stop server:       Press Ctrl+C (or close this window)")
    print("=" * 60)

    uvicorn.run("backend.app:app", host=host, port=port, reload=False)
