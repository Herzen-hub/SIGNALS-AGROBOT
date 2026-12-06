---
title: Phase 3 — Shared Design System & Modern Frontend Refactor
date: 2026-12-07
branch: feat/phase3-modern-frontend
status: Done
---

# Implementation Plan: Phase 3 — Shared Design System & Modern Frontend Refactor

## Goal

Modernize [login.html](file:///c:/Users/ajcbu/.gemini/antigravity/scratch/SIGNALS-AGROBOT/frontend/login.html), [admin.html](file:///c:/Users/ajcbu/.gemini/antigravity/scratch/SIGNALS-AGROBOT/frontend/admin.html), and [control.html](file:///c:/Users/ajcbu/.gemini/antigravity/scratch/SIGNALS-AGROBOT/frontend/control.html) onto a shared CSS token layer and ES module client while exposing all Phase 1 & Phase 2 backend features (SSE telemetry, Bridge/Busy status, pose teaching, camera source switching) and upgrading manual arm controls with patterns from Mainsail/Fluidd, CNCjs, OpenPnP, and PyRI.

Visual brand identity stays intact (dark charcoal surfaces, AgroBotics orange accent, green/blue size indicators — Lane B refinement).

## Architecture & File Changes

### 1. Static Asset Serving (`backend/app.py`)
- Add safe static routes serving `frontend/styles/{filename:path}` (`/styles/...`) and `frontend/js/{filename:path}` (`/js/...`) with path-traversal guards matching `/assets/{filename:path}`.

### 2. Shared Design System (`frontend/styles/`)
- `frontend/styles/tokens.css`: `:root` design tokens (surfaces, borders, text, accent, semantic status colors, spacing, radii, typography, motion durations) and `color-scheme: dark`.
- `frontend/styles/app.css`:
  - Explicit cascade layers: `@layer reset, tokens, base, components, utilities;`.
  - Use `100dvh` instead of `100vh` for full-height layouts, `@container` for responsive dashboard cards, `prefers-reduced-motion` guards, and `content-visibility: auto` (with `contain-intrinsic-size`) on off-screen log/pose sections.
  - Consistent `:focus-visible` outlines, `:user-invalid` field styling, touch-safe `48px` targets, and native `<dialog>` backdrop/panel styling.

### 3. Shared ES Module Client (`frontend/js/`)
- `frontend/js/api.js`:
  - Unified `apiPost()`, `apiGet()`, `logout()` with `credentials: 'same-origin'`, `401` redirect to `/login.html`, and structured error surfacing.
  - `connectTelemetry(onStatus, onDisconnect)`: primary `EventSource('/api/events')` subscription with automatic reconnect and `/api/status` polling fallback when SSE drops or Demo Mode is enabled.
  - Single-flight command lock helper (`setMotionLocked(busy)`) that disables motion buttons while `busy` or a request is in flight, while keeping `EMERGENCY STOP` enabled at all times.
- `frontend/js/login.js`, `frontend/js/admin.js`, `frontend/js/control.js`: page-specific controllers with zero inline `onclick` or `style` handlers.

### 4. Page Upgrades

#### `frontend/login.html`
- Semantic `<main>` + `<form>` with proper `autocomplete="username"` / `autocomplete="current-password"` (switching to `new-password` in Register mode), `spellcheck="false"`, `autocapitalize="none"`.
- `:user-invalid` paired with JS-synced `aria-invalid` and inline field error messages.
- Password visibility button with `aria-pressed` and accessible label (no emoji toggle glyph).
- Replace dead `Forgot password?` link with a native `<dialog closedby="any">` explaining how to update `AGROBOT_ADMIN_USER` / `AGROBOT_ADMIN_PASSWORD` in `.env`.
- Explicit `width` and `height` on logo image.

#### `frontend/admin.html`
- Semantic `<nav>` with `<a>` navigation to `control.html` (pausing auto mode cleanly via `navigator.sendBeacon` / fetch before navigation).
- Header status pills: `Simulation` (when `sim: true`), **DobotLab Bridge** (`Bridge: Live` / `Bridge: Disconnected`), **Mode / Busy** (`Auto` / `Manual` / `Idle` + `Moving…`).
- **Camera Vision panel:**
  - Compact `<form>` camera source switcher (`Synthetic`, USB webcam index, video path, or RTSP/HTTP URL) calling `POST /api/camera-source` with optional persist checkbox.
  - Live HUD displaying actual camera kind, resolution (`800×450`), and calibrated `px/mm` instead of hardcoded `30 FPS • 1280×720`.
  - `Boxes: On/Off` toggle with `aria-pressed`, `Calibrate ROI` button.
- **Autonomous Sorting & Thresholds:**
  - Wrap **Reset counts** in a native `<dialog closedby="any">` confirmation.
  - Wrap Small/Medium Max thresholds in a real `<form>` with `min`/`max` validation (`smallMax < medMax`) and `:user-invalid` feedback.
- Keep software E-stop disclaimer prominent and accurate.

#### `frontend/control.html` (Manual Controls Upgrades 1–4)
1. **Split XY Cross + Dedicated Z Column + Wrist `R` Stepper + Keyboard Toggle:**
   - Separate the XY planar cross (`+X / -X / +Y / -Y` with `Home` center) from a dedicated vertical Z stack (`+Z Up / -Z Down`) so operators cannot accidentally plunge Z while jogging XY.
   - Add Wrist `R` rotation controls (`-R / +R` in `5°` / `15°` steps) alongside `Close claw` / `Open claw` (`aria-pressed`).
   - High-contrast `1 / 10 / 25 mm` step-size pills (`aria-pressed`).
   - Explicit **Keyboard Jog: Off / On** toggle (`aria-pressed`): only active when armed and focus is outside form inputs (`WASD` / Arrows for XY, `Q`/`E` for Z, `Space` for E-stop).
2. **2D Top-Down SVG Workspace Mini-Map & Axis Limit Bars:**
   - Lightweight inline SVG plotting Dobot Magician Lite reachable bounds (`X: 100–320`, `Y: -220–220`), the pickup zone (`X: 200–260`, `Y: -40–40`), saved `Home` / `Small` / `Medium` / `Large` bin markers, live arm `(X, Y)` crosshair, and a vertical `Z` (`-60..180`) gauge.
   - Axis limit progress bars beneath the X/Y/Z/R Digital Readout turning amber within 10% of workspace limits.
3. **Saved Poses & Teach Panel:**
   - Cards for `Home`, `Small Bin`, `Medium Bin`, and `Large Bin` displaying their persisted `(X, Y, Z, R)` coordinates from `status.poses`, each with a **Go** button (`POST /api/move` / `/api/home`) and a **Save Here** button (`POST /api/config/teach`).
4. **Collapsible Live Camera Preview:**
   - Native `<details>` panel embedding `/api/video_feed` (lazy-connected when expanded so idle bandwidth stays low when DobotLab is open side-by-side).
5. **Move to Position `<form>`:**
   - Numeric `X`, `Y`, `Z`, and optional `R` inputs with workspace-bound `min`/`max` attributes and `:user-invalid` feedback (blank `R` preserves current wrist angle).

## Chosen Layout Mockup

Option A (**Two-Column Operator Console**) selected and saved at [2026-12-07-phase3-operator-console.html](file:///c:/Users/ajcbu/.gemini/antigravity/scratch/SIGNALS-AGROBOT/docs/mockups/2026-12-07-phase3-operator-console.html).

## Verification

- Add frontend & static-route tests in `tests/` verifying `/styles/tokens.css`, `/styles/app.css`, `/js/api.js`, `/js/login.js`, `/js/admin.js`, `/js/control.js` return `200`, path traversal returns `404`, and HTML templates contain zero inline `onclick=` handlers, zero hardcoded credentials, accurate E-stop disclaimers, `<dialog>` confirmations, and expected ARIA/form attributes.
- Run `.venv\Scripts\python.exe -m pytest -v`.
- Restart local FastAPI daemon and verify live `login.html` -> `admin.html` -> `control.html` (SSE updates, bridge pill, camera switcher, split jog pad, SVG workspace map, saved-pose Go/Teach, and E-stop) in the browser.

## Verification Log

- `node --check` passed on `frontend/js/api.js`, `frontend/js/login.js`, `frontend/js/admin.js`, and `frontend/js/control.js`.
- `.venv\Scripts\python.exe -m pytest -v`: **25 passed** in `4.51s`, including `tests/test_frontend.py` (CSS/JS MIME types, traversal `404` guard, zero inline `onclick=` / `style=`, safety disclaimers, `<dialog closedby="any">`, and Option A control primitives).
- Live FastAPI server (`http://127.0.0.1:8000`): verified `200` on `/login.html`, `/admin.html`, `/control.html`, `/styles/tokens.css`, `/styles/app.css`, `/js/api.js`, `/js/login.js`, `/js/admin.js`, `/js/control.js`, `/api/login`, and `/api/status` (with live DobotLab bridge connected).
