---
title: Full-Circle Workspace Envelope, Joint J1 Control, and Bridge Reliability
date: 2026-12-07
branch: feat/phase3-modern-frontend
status: Done
---

# Implementation Plan: Full-Circle Workspace Envelope, Joint J1 Control, and Bridge Reliability

## Goal

Fix all remaining Dobot Magician Lite movement and connection bugs identified from codebase inspection and live server logs:
1. Restore full 270°/360° base rotation and side/rear workspace reach (removing the artificial `x_min = 100` front-only box and adding Joint `J1–J4` hold-to-jog controls plus base-centered 2D map).
2. Eliminate the E-stop / `MagicBox` RPC deadlock, heartbeat storm, stale post-coast poses, and silent DobotLab alarm lockouts in `simulation/mango_sorting_arm.py` and `VersePyBridgeDriver`.
3. Eliminate Hold-to-Jog HTTP race conditions and controller/driver desync in `frontend/js/control.js` and `SorterController`.

## Planned Changes

### 1. Workspace Envelope & Joint Controls (`config/`, `backend/dobot_bridge/`, `backend/sorter/`, `backend/app.py`)
- Open `workspace_bounds` to `x: [-310, 320]`, `y: [-310, 310]`, `z: [-60, 150]`, `r: [-135, 135]`, `radius: [145, 310]`.
- Add `j1+/j1-/j2+/j2-/j3+/j3-/j4+/j4-` to `JOG_AXIS_CODES`, `JogHoldRequest`, `VersePyBridgeDriver`, `MockSimDriver`, and `DobotLinkRpcDriver`.
- Use `MOVJ` (`ptp_mode=1`) for cross-workspace `move()` commands so trajectories arc around the base, while keeping `MOVL` (`ptp_mode=2`) for straight single-axis `jog()` steps.
- Propagate live `joints: [j1, j2, j3, j4]` telemetry into `ArmState` and `GET /api/status`.

### 2. DobotLab Bridge Hardening (`simulation/mango_sorting_arm.py`, `backend/dobot_bridge/_internal/versepy_driver.py`)
- Bound all DobotLink RPC calls with `asyncio.wait_for(..., timeout=...)` so missing `MagicBox` replies never deadlock the bridge main thread.
- Skip `MagicBox.SetEMotor` on E-stop unless conveyor is active; call `MagicianLite.SetHOMECmd` directly on Home; auto-clear DobotLab alarms (`ClearAllAlarmsState`) on recovery/stop/home/new motion after error.
- Stop jogs with matching `isJoint` (`J0`/`C0`), wait briefly for deceleration settle, and immediately report settled pose + joints via `_post_state()`, plus include pose + joints on idle `GET /api/bridge/next`.
- Throttle `_heartbeat_loop()` after handled E-stops and track command-loop poll freshness separately from heartbeat liveness.

### 3. Hold-to-Jog Serialization & Base-Centered UI (`frontend/control.html`, `frontend/js/control.js`, `frontend/styles/app.css`)
- Add Base Rotate (`J1+`/`J1-`) and Cartesian/Joint jog mode controls plus live `J1` readout.
- Center `BASE` on the 2D SVG workspace map to render the full circular reach ring (`R 145–310 mm`) without clipping `X < 0`.
- Serialize `start`/`keepalive`/`stop` hold requests with a generation token and sequential promise queue; handle `400` limit errors inside keepalive; coalesce queued `jog_hold` commands in `VersePyBridgeDriver` and sync `SorterController` jog state with the driver.

## Verification
- `node --check frontend/js/control.js`
- `.venv\Scripts\python.exe -m pytest -v` (all existing + new regression tests)
- Live HTTP smoke check against `http://127.0.0.1:8000`
