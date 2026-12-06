---
title: Phase 1 — Harden DobotLab Connectivity & Real-Time Telemetry
date: 2026-12-07
branch: feat/phase1-dobot-bridge-telemetry
status: Done
---

# Implementation Plan: Phase 1 — DobotLab Connectivity & Real-Time Telemetry

## Goal

Eliminate false `503` bridge disconnects during long DobotLab moves (`B1`), allow immediate out-of-band E-stop preemption mid-move (`B2`), prevent queued manual-command pileups (`B3`), replace noisy polling with long-poll bridge + SSE telemetry (`B4`), and preserve wrist angle `r` with persisted pose teaching (`B5`).

## Changes

1. **DobotLab Bridge Script (`simulation/mango_sorting_arm.py`, `simulation/Mango sorting arm.versepy`)**
   - Split into a motion worker loop (`GET /api/bridge/next?timeout=5.0`) and a concurrent daemon heartbeat/E-stop watcher thread (`POST /api/bridge/heartbeat?wait=1.5`).
   - Guard `m_lite.get_pose()` with a non-blocking lock so heartbeat requests never stall behind blocking `set_ptpcmd`/`set_homecmd` calls.
   - When `estopPending` is signaled by the server, immediately execute `queuedcmd_stop(force_stop=True)`, `queuedcmd_clear()`, stop conveyor, open gripper, and acknowledge `estopSeq`.
   - Keep `simulation/Mango sorting arm.versepy` synchronized with `simulation/mango_sorting_arm.py`.

2. **VersePy Driver & Arm Types (`backend/dobot_bridge/`)**
   - Add `busy` and `active_command` to `ArmState`, and add `ArmBusyError`.
   - Track in-flight command state, monotonic `estop_seq` / `estop_pending`, and optional state-change callback in `VersePyBridgeDriver`.
   - Add `record_heartbeat(..., wait_s=0.0, ack_estop_seq=None)` supporting immediate wakeup on E-stop.
   - Preserve actual DobotLab pose reported in command acks rather than overwriting with target/home pose.
   - Add `set_home_pose(pose)` across drivers so taught home poses take effect immediately.

3. **Sorter Controller, Config Persistence, & FastAPI Endpoints (`backend/sorter/`, `backend/app.py`)**
   - Add atomic `save_config()` in `backend/sorter/_internal/config.py` and store `source_path` on `SorterConfig`.
   - Enforce single-flight manual commands (`ArmBusyError` -> `409 Conflict`) while keeping `emergency_stop()` non-blocking.
   - Preserve current wrist angle `r` on auto-pick approach/retract (`r=None`) instead of forcing `r=0.0`.
   - Add `teach_pose(target, pose=None)` (`home`, `small`, `medium`, `large`) persisting to `config/sorter_config.json` and exposed at `POST /api/config/teach`.
   - Add `POST /api/bridge/heartbeat` and `GET /api/events` (SSE stream pushing live status snapshots, keeping `GET /api/status` fallback).
   - Expose `busy`, `activeCommand`, and `poses` in status responses.

4. **Verification**
   - Add unit and API tests covering slow-move heartbeat (no false `503`), mid-move E-stop preemption via heartbeat, single-flight manual `409` guard, wrist angle preservation, `POST /api/config/teach` persistence, and SSE `GET /api/events`.
   - Run `.venv\Scripts\python.exe -m pytest -v`, restart the local FastAPI daemon, and verify live HTTP/SSE/bridge endpoints.

## Verification Log

- `.venv\Scripts\python.exe -m pytest -v`: 19 passed in 3.52s (covering slow-move heartbeat without false `503`, out-of-band E-stop preemption returning `409`, single-flight manual `409` rejection, wrist-angle `r` preservation, `POST /api/config/teach` atomic persistence + Home reload, and authenticated SSE `/api/events`).
- Live FastAPI daemon (`http://127.0.0.1:8000`, `DOBOT_DRIVER=versepy`): verified `/api/health`, `/api/bridge/ping`, `/api/bridge/heartbeat`, `/api/login`, `/api/status` (`bridgeConnected: True`, `busy: False`, `poses`), and `/api/events?max_events=1` (`text/event-stream`, `event: status`).
- `simulation/mango_sorting_arm.py` compiled cleanly (`py_compile`) and synced into `simulation/Mango sorting arm.versepy`.
