---
title: AgroBotics Dobot Magician Lite Mango Sorter Web App
date: 2026-12-06
branch: feat/dobot-mango-sorter
status: Draft
---

# Implementation Plan: AgroBotics Dobot Mango Sorter

## Goal

Build the FastAPI web application backend, OpenCV synthetic conveyor vision pipeline, Dobot Magician Lite simulation/DobotLab bridge drivers, and minimal frontend wiring for `Herzen-hub/SIGNALS-AGROBOT`.

## Architecture

- **Web App Only:** FastAPI (`backend/app.py`, default `0.0.0.0:8000`) serves `frontend/login.html`, `frontend/admin.html`, `frontend/control.html`, `frontend/assets/`, and `/api/*` endpoints.
- **`backend/auth/`:** `scrypt` password hashing, HMAC-SHA256 signed `HttpOnly` `SameSite=Lax` session cookies, env-configured admin credentials, optional gated registration.
- **`backend/dobot_bridge/`:** `ArmDriver` protocol with Magician Lite workspace bounds validation, `MockSimDriver`, `VersePyBridgeDriver` (HTTP poll/report queue for DobotLab `simulation/Mango sorting arm.versepy`), and `DobotLinkRpcDriver` (JSON-RPC 2.0 over `ws://127.0.0.1:9091`). All simulated drivers keep `sim: true` and report `bridgeConnected` accurately.
- **`backend/vision/`:** `SyntheticConveyorSource` (`800x450` BGR belt + moving mangoes + pickup ROI) + OpenCV `MangoDetector` (HSV mask, contour filtering, `minAreaRect` sizing, pixel-to-Dobot mapping) + MJPEG `/api/video_feed` and calibration.
- **`backend/sorter/`:** Thread-safe `SorterController` managing autonomous pick-and-place loop, manual jogging/move/home/claw commands, immediate E-stop preemption, size counters, thresholds, and bounded activity log.
- **`config/sorter_config.json`:** Configurable poses, workspace limits, bins, thresholds, and vision calibration defaults.

## Phased Delivery & Verification

1. **Phase 0:** Create branch `feat/dobot-mango-sorter`, track `AGENTS.md`, add `.gitignore`, `.env.example`, and this plan.
2. **Phase 1:** Provision Python `.venv` and run `scripts/probe_dobot_bridge.py` to check local DobotLink connectivity.
3. **Phase 2:** Implement `config/sorter_config.json`, `backend/auth/`, and `backend/dobot_bridge/`.
4. **Phase 3:** Implement `backend/vision/` (synthetic conveyor stream + OpenCV detector).
5. **Phase 4:** Implement `backend/sorter/`, `backend/app.py`, and `simulation/Mango sorting arm.versepy`.
6. **Phase 5:** Wire `frontend/login.html`, `frontend/admin.html`, and `frontend/control.html` to backend APIs and remove hardcoded credentials.
7. **Phase 6:** Add `tests/` (`pytest`), verify live FastAPI endpoints + MJPEG stream, update plan status and session summary.

## Git Policy

- All commits occur on `feat/dobot-mango-sorter` using Conventional Commits (no AI co-author lines) and are pushed to `origin`.
- Secrets and `.env` are never committed.

## Verification Log

- Pending Phase 1 bridge probe and Phase 6 `pytest` + live smoke check.
