---
title: Phase 2 — Pluggable Real Camera & Video Source
date: 2026-12-07
branch: feat/phase1-dobot-bridge-telemetry
status: Done
---

# Implementation Plan: Phase 2 — Pluggable Real Camera & Video Source

## Goal

Replace the hardcoded `SyntheticConveyorSource` wiring (`B6`) with a pluggable camera factory supporting the synthetic conveyor, USB webcams, local mango video files (looping), and HTTP/RTSP IP streams, with thread-safe runtime switching at `POST /api/camera-source` and camera metadata in `/api/status` and `/api/events`.

## Changes

1. **OpenCV Camera/Video Source & Factory (`backend/vision/`)**
   - Add `CameraSourceError` in `backend/vision/_internal/types.py` and export from `backend/vision/__init__.py`.
   - Implement `OpenCVCameraSource` in `backend/vision/_internal/opencv_source.py`:
     - Supports USB webcam indices (`"0"`, `"1"`, ...), validated local video files (`.mp4`, `.avi`, `.mov`, `.mkv`, `.webm`, `.mjpg`, `.mjpeg`, looping at EOF), and `rtsp://`/`rtsps://`/`http://`/`https://` streams.
     - Validates capture availability by reading an initial frame before returning so invalid/disconnected sources never break the active stream.
     - Resizes frames to configured `frame_width x frame_height`, draws the pickup ROI guide just outside the crop region so HSV detection stays clean, and returns the current live frame for `render_calibration_frame()`.
   - Implement `create_camera_source(spec, config)` in `backend/vision/_internal/factory.py`.
   - Separate `_source_lock` and `_lock` in `VisionPipeline`, add thread-safe `set_source(new_source, source_spec)` and `get_source_info()`.

2. **Controller & FastAPI Endpoints (`backend/sorter/`, `backend/app.py`)**
   - Initialize the vision source from `CAMERA_SOURCE` env var (falling back to `config.vision.camera_source`, and cleanly falling back to `synthetic` with a controller log warning if a configured hardware camera is unavailable at startup).
   - Add `SorterController.set_camera_source(source_spec, persist=False)` and include `"camera"` metadata (`source`, `kind`, `pxPerMm`, `width`, `height`) in `get_status()` and SSE `/api/events`.
   - Add authenticated `POST /api/camera-source` (`400` on invalid spec/extension, `503` on unavailable camera/stream) and optional `knownLengthMm` support on `POST /api/calibrate-cam`.

3. **Verification & Pull Request**
   - Add tests in `tests/test_vision.py` and `tests/test_sorter_and_api.py` generating a real temporary `.avi`/`.mp4` mango video with OpenCV `VideoWriter`, switching runtime camera source from `synthetic` -> video file -> `synthetic`, verifying OpenCV detection and EOF looping on the video, rejecting invalid/non-video paths (`400`) and unavailable cameras (`503`), and verifying `camera` metadata in `/api/status` and `/api/events`.
   - Run full `pytest -v`, restart local FastAPI daemon, verify live endpoints, commit Phase 2, push branch, and open a PR to `main`.

## Verification Log

- `.venv\Scripts\python.exe -m pytest -v`: 23 passed in 5.13s (including `test_opencv_video_source_detects_mango_loops_and_calibrates`, `test_camera_source_validation_rejects_bad_paths_and_extensions`, `test_runtime_camera_source_switch_and_status_metadata`, and `test_startup_camera_fallback_when_unavailable`).
- Live FastAPI server (`http://127.0.0.1:8000`): verified `/api/status` (`camera` metadata), `/api/camera-source` (`400` rejection of `.env`, `200` on `synthetic`), and SSE `/api/events?max_events=1` including live `camera` object.
