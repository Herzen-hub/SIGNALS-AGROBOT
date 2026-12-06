---
title: AgroBotics Dobot Magician Lite Mango Sorter (Two-Stage Plan)
date: 2026-12-06
branch: feat/dobot-mango-sorter
status: In Progress
---

# Implementation Plan: AgroBotics Dobot Mango Sorter

## Timeline & Delivery Split

- **Stage 1 (Simulation Deliverable — Functional Web App + Simulated Robot Arm):** Deliver the full working web application (`frontend/login.html`, `frontend/admin.html`, `frontend/control.html` + FastAPI backend on `0.0.0.0:8000`) controlling the simulated Dobot Magician Lite arm (DobotLab Desktop bridge verified first, plus `MockSimDriver`) with live OpenCV mango sizing over the synthetic conveyor feed.
- **Stage 2 (Final Practical Demonstration — Real Camera + Physical Arm Swap):** Reuse the Stage 1 web application and swap `CameraSource` to a real USB/IP camera (with real reference-object or ArUco calibration) and `ArmDriver` to the physical arm (`dobot_hw` or `serial_arm`).

---

## Stage 1 — Functional Web App + Simulated Robot Arm

1. **DobotLab Desktop Bridge Verification Spike:**
   - Install DobotLab Desktop + DobotLink locally and confirm `sceneType: 5` `DobotEDU` objects (`m_lite`, `magicbox`, gripper, conveyor) and initial workspace coordinates.
   - Test whether `simulation/Mango sorting arm.versepy` allows outbound localhost HTTP (`urllib.request`) or whether DobotLink (`ws://127.0.0.1:9090`) controls the simulated arm directly.
2. **FastAPI Core, Config, & Session Auth (`backend/app.py`, `backend/auth/`, `config/sorter_config.json`):**
   - Serve `frontend/login.html`, `frontend/admin.html`, `frontend/control.html`, `frontend/assets/`, and `/api/*` on `0.0.0.0:8000` for wireless LAN access.
   - Remove the hardcoded `{ Mango: 'Dumango' }` credential from `frontend/login.html` and replace client-side auth with `HttpOnly`, `SameSite=Lax` signed session cookies, `scrypt`-hashed users, and `.env`-configured operator credentials.
   - Store poses, Magician Lite workspace bounds, pickup/bin coordinates, ROI, `px_per_mm`, and size thresholds (`95 mm` / `115 mm`) in `config/sorter_config.json`.
3. **Pluggable Arm Driver & DobotLab Simulation Bridge (`backend/dobot_bridge/`, `simulation/Mango sorting arm.versepy`):**
   - Single `ArmDriver` protocol (`home`, `move`, `jog`, `set_claw`, `set_conveyor`, `stop`, `get_state`) enforcing workspace bounds before every command.
   - Ship `MockSimDriver` (`sim: true`) plus the Phase 1-verified DobotLab Desktop bridge (`VersePyBridgeDriver` or `DobotLinkRpcDriver`, `sim: true`) with accurate `bridgeConnected` reporting.
4. **Synthetic Conveyor & Real OpenCV Vision Pipeline (`backend/vision/`):**
   - Pluggable `CameraSource` starting with `SyntheticConveyorSource` (`800x450` MJPEG stream at `/api/video_feed`).
   - Real OpenCV `MangoDetector` (ROI crop, HSV mask, edge-clip guard, `minAreaRect` sizing, pixel-to-Dobot mapping), `POST /api/calibrate-cam`, and live `POST /api/thresholds`.
5. **Autonomous Sorting Loop & Minimal Frontend Wiring (`backend/sorter/`, `frontend/*.html`):**
   - Thread-safe autonomous sorting loop with multi-frame stability debounce, pick-and-place execution, immediate E-stop preemption (`/api/stop`), manual controls (`frontend/control.html` jog/move/home/claw), live S/M/L counters, and bounded activity log.
   - Minimal UI edits: wire `frontend/login.html` to `/api/login` & `/api/register`, fix stale bounding-box clearing in `frontend/admin.html` when `s.detection` is `null`, sync thresholds on load, and pass `credentials: 'same-origin'`.
6. **Stage 1 Verification:**
   - Automated `pytest` suite (auth, OpenCV measurement, workspace bounds, E-stop preemption, sorting loop, `/api/*` contracts).
   - Live browser smoke test verifying `login.html` → `admin.html` / `control.html` driving the simulated arm end-to-end (including E-stop and DobotLab Desktop bridge check).

---

## Stage 2 — Final Practical Demonstration (Real Camera + Physical Arm)

1. **Real Camera Integration (`OpenCVCameraSource`):**
   - Enable `CAMERA_SOURCE=0` (USB webcam) or `rtsp://` / `http://` IP camera stream through the existing OpenCV `MangoDetector` pipeline, with lighting-tunable HSV bounds in `config/sorter_config.json`.
   - Implement real `POST /api/calibrate-cam` using a known-size reference object or ArUco marker placed in the pickup zone to compute and persist true `px_per_mm` and `(pickX, pickY)` mapping.
2. **Physical Arm Driver (`dobot_hw` / `serial_arm`):**
   - Plug in real Dobot Magician / Magician Lite over USB/DobotLink (`dobot_hw`) or custom Arduino / ESP32 / Raspberry Pi arm over Serial or Wi-Fi JSON (`serial_arm`), setting `sim: false` behind the existing `ArmDriver` interface.
   - Preserve hardware safety boundaries and physical E-stop disclaimers.
3. **Physical Rig Calibration & Bench Verification:**
   - Use `frontend/control.html` (1/10/25 mm jog, XYZ move, Home, claw) as the coordinate-teaching tool to populate real pickup and bin poses in `config/sorter_config.json`.
   - Bench checklist: ruler mm accuracy check, dry-run moves at safe Z before lowering `pick_z`, physical E-stop verification, and wireless LAN control test.

---

## Git Policy

- All commits occur on `feat/dobot-mango-sorter` using Conventional Commits (no AI co-author lines) and are pushed to `origin` only when confirmed.
- Secrets and `.env` are never committed.

## Verification Log

- **Phase 1 DobotLab Bridge Spike:** Verified DobotLink `ws://127.0.0.1:9090` JSON-RPC (`SearchDobot` returned only serial ports `COM3`, `COM6` unconnected) and verified DobotLab Desktop `sceneType: 5` Python execution (`m_lite.get_pose()` returned `{'jointAngle': [0.0, 0.0, 0.0, 0.0], 'r': 0.0, 'x': 240.0, 'y': 0.0, 'z': 145.0}`, and outbound localhost HTTP with `ProxyHandler({})` reached `/api/bridge/ping` returning `{"ok": true, "bridge": "agrobotics"}`).
- **Stage 1 Automated Tests (`.venv\Scripts\python.exe -m pytest -v`):** 14 passed in 2.08s covering session auth + `scrypt` hashing + cookie flags, OpenCV `MangoDetector` size classification + edge-clip filtering + calibration, workspace bounds enforcement, autonomous sorting, E-stop preemption, MJPEG `/api/video_feed`, and `VersePyBridgeDriver` `/api/bridge/*` token/command roundtrip.
- **Stage 1 Live HTTP Smoke Check:** Verified `uvicorn backend.app:app` (`DOBOT_DRIVER=mock`) serving `/login.html`, `/api/login`, `/api/status`, `/api/video_feed` (26,445-byte JPEG frame), `/api/auto`, and `/api/stop`. Pending end-to-end live run with `simulation/Mango sorting arm.versepy` in DobotLab Desktop and Stage 2 physical camera/arm integration.
