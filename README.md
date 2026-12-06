# SIGNALS-AGROBOT (AgroBotics Mango Sorter)

AgroBotics is a FastAPI web application for controlling a simulated **Dobot Magician Lite** robotic arm sorting mangoes by size (`Small`, `Medium`, and `Large`) using an OpenCV vision pipeline and a **DobotLab Virtual Simulation** bridge.

---

## Required Applications

To run the web app and control the DobotLab Virtual Simulation, install the following on your Windows host:

1. **Python 3.11+** (verified on Python 3.14.3) — runs the FastAPI backend, OpenCV pipeline, and test suite.
2. **[DobotLab Desktop](https://www.dobot.us/download-center/)** — runs the 3D **Virtual Simulation Lab** (`Magician Lite`, `sceneType: 5`) and allows the local Python bridge script (`simulation/mango_sorting_arm.py`) to communicate with the FastAPI server on `http://127.0.0.1:8000`.
3. **[DobotLink](https://www.dobot.us/download-center/)** — official Dobot background service listening on `ws://127.0.0.1:9090`, required by DobotLab Desktop to connect to virtual or physical arms.
4. **Modern Web Browser** — used on the host PC (`http://127.0.0.1:8000`) or any device on the same LAN (`http://<PC-LAN-IP>:8000`) to access the operator UI.

> **Note:** If you only want to test the web app without DobotLab Desktop, set `DOBOT_DRIVER=mock` in `.env` to use the built-in workspace-bounded `MockSimDriver`.

---

## Repository Structure

```text
SIGNALS-AGROBOT/
├── .env.example                          # Environment variable template (copy to .env)
├── .gitignore
├── AGENTS.md
├── README.md
├── config/
│   └── sorter_config.json                # Home pose, Magician Lite workspace bounds, bins, thresholds, ROI
├── backend/
│   ├── app.py                            # FastAPI server, page routes, /api/* and /api/bridge/* endpoints
│   ├── auth/                             # scrypt password hashing + HMAC-SHA256 HttpOnly session cookies
│   ├── dobot_bridge/                     # MockSimDriver, VersePyBridgeDriver, DobotLinkRpcDriver
│   ├── vision/                           # Synthetic conveyor stream, OpenCV MangoDetector, MJPEG feed
│   └── sorter/                           # Thread-safe SorterController (auto sorting, manual jog/move, E-stop)
├── frontend/
│   ├── login.html                        # Session sign-in / registration page
│   ├── admin.html                        # Vision feed, bounding-box overlay, thresholds, auto sort, E-stop
│   ├── control.html                      # Manual 1/10/25 mm jog, XYZ move, Home, and gripper control
│   └── assets/                           # Static images (image.jpg, logo.jpg)
├── simulation/
│   ├── mango_sorting_arm.py              # Python bridge script to import into DobotLab's Python editor
│   └── Mango sorting arm.versepy         # DobotLab Virtual Simulation project (sceneType: 5)
├── scripts/
│   └── probe_dobot_bridge.py             # Diagnostic tool for DobotLink WebSocket and bridge ping
├── tests/                                # Pytest suite (auth, vision, sorter, API, VersePy bridge)
└── docs/
    └── plans/
        └── 2026-12-06-dobot-mango-sorter.md
```

---

## Setup (Windows PowerShell)

1. **Create a Python virtual environment and install dependencies:**
   Required packages: `fastapi`, `uvicorn[standard]`, `numpy`, `opencv-python-headless`, `python-dotenv`, `websockets`, `pytest`, `httpx`.
   ```powershell
   python -m venv .venv
   .venv\Scripts\python.exe -m pip install --only-binary :all: fastapi "uvicorn[standard]" numpy opencv-python-headless python-dotenv websockets pytest httpx
   ```

2. **Create a local `.env` file from `.env.example` (never commit `.env`):**
   ```powershell
   Copy-Item .env.example .env
   ```
   Edit `.env` and set strong values for `AGROBOT_SECRET_KEY` and `AGROBOT_ADMIN_PASSWORD` (the server disables env admin login if `AGROBOT_ADMIN_PASSWORD` is empty). Set `DOBOT_DRIVER=versepy` to connect to DobotLab Virtual Simulation, or `DOBOT_DRIVER=mock` to run standalone without DobotLab.

3. **Optional — verify DobotLink is listening on `ws://127.0.0.1:9090`:**
   ```powershell
   .venv\Scripts\python.exe scripts/probe_dobot_bridge.py
   ```

---

## How to Run & Use with DobotLab Virtual Simulation

1. **Start DobotLink:** Ensure **DobotLink** is running in the background on Windows.
2. **Start the FastAPI web server:**
   ```powershell
   .venv\Scripts\python.exe -m backend.app
   ```
   By default, the server binds to `0.0.0.0:8000` (`AGROBOT_HOST` / `AGROBOT_PORT`).
3. **Connect DobotLab Desktop Virtual Simulation:**
   - Open **DobotLab Desktop** and select **Virtual Simulation Lab** (`Magician Lite`, `sceneType: 5`).
   - Switch to the **Python Programming** editor and import `simulation/mango_sorting_arm.py` (DobotLab's Python script uploader filters for `.py` files; `simulation/Mango sorting arm.versepy` holds the matching `.versepy` project JSON).
   - Click the **Connect** (chain-link) icon to the right of the `Magician Lite` dropdown in the Virtual Reality panel until the pose readout lights up.
   - Click **Run window** to open the console, then click **Run program**. Wait until the console prints:
     ```text
     [AgroBotics] Bridge connected. Listening for commands...
     ```
   - *(Optional)* If you set `DOBOT_BRIDGE_TOKEN` in `.env`, set the matching `BRIDGE_TOKEN` constant at the top of `simulation/mango_sorting_arm.py`.
4. **Use the Web App:**
   - Open `http://127.0.0.1:8000` in your browser (or `http://<PC-LAN-IP>:8000` from another device on the same LAN) and sign in on `login.html` using the operator credentials from `.env`.
   - **Admin Dashboard (`admin.html`):**
     - View the MJPEG conveyor stream (`/api/video_feed`), toggle bounding boxes (`Boxes: On/Off`), calibrate the pickup ROI (`Calibrate ROI`), adjust `Small Max` / `Medium Max` thresholds (mm), and click **Start sorting** or **Pause** while watching sorted counts and the activity log.
     - Toggle **Demo Mode** in the top bar for a browser-only preview without hitting the backend.
   - **Manual Control (`control.html`):**
     - Click **Manual** in the top bar (which pauses autonomous sorting) to jog in `1 mm`, `10 mm`, or `25 mm` steps, move to explicit `(X, Y, Z)` coordinates inside workspace bounds, return to **Home**, or **Open** / **Close** the gripper claw.
   - **Emergency Stop:**
     - Click **EMERGENCY STOP** on either page at any time to halt autonomous sorting, stop conveyor/arm motion, and open the claw.

---

## Configuration & Testing

### Environment Variables (`.env`)

| Variable | Default | Purpose |
| --- | --- | --- |
| `AGROBOT_HOST` | `0.0.0.0` | Server bind address (`0.0.0.0` allows LAN access) |
| `AGROBOT_PORT` | `8000` | HTTP server port |
| `AGROBOT_SECRET_KEY` | *(ephemeral if unset)* | HMAC-SHA256 signing key for session cookies |
| `AGROBOT_ADMIN_USER` | `admin` | Operator login username |
| `AGROBOT_ADMIN_PASSWORD` | *(required for login)* | Operator login password |
| `AGROBOT_COOKIE_SECURE` | `false` | Set `true` when serving behind HTTPS |
| `ALLOW_REGISTRATION` | `false` | Enable/disable `/api/register` account creation |
| `DOBOT_DRIVER` | `versepy` | Active driver: `versepy` (DobotLab), `mock` (local sim), or `dobotlink` |
| `DOBOT_BRIDGE_TOKEN` | *(empty — loopback only)* | Shared token for `X-Bridge-Token` on `/api/bridge/*` |
| `DOBOTLINK_WS_URL` | `ws://127.0.0.1:9090` | DobotLink WebSocket endpoint |
| `CAMERA_SOURCE` | `synthetic` | Camera pipeline source (`synthetic` in Stage 1) |

### Scene Coordinates & Workspace Limits

Edit `config/sorter_config.json` to adjust `home_pose`, `workspace_bounds`, `safe_z`, `pick_z`, `drop_z`, `bins` (`small`, `medium`, `large`), default `thresholds`, and `vision` calibration parameters (`roi`, `px_per_mm`, `pickup_world_x_range`, `pickup_world_y_range`).

### Running Automated Tests

```powershell
.venv\Scripts\python.exe -m pytest -v
```

---

## Safety Notice

- The web UI displays a **Simulation** pill whenever `sim` is `true` so simulated arm state is never confused with physical hardware.
- Software **EMERGENCY STOP** (`/api/stop`) halts queued commands, pauses autonomous sorting, stops the conveyor, and opens the gripper, **but it never replaces a physical hardware E-stop** on a live robotic arm.
