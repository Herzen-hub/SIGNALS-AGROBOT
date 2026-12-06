# SIGNALS-AGROBOT (AgroBotics Mango Sorter)

AgroBotics is a browser-based control panel for a simulated **Dobot Magician Lite** robotic arm. You can watch a live camera sort mangoes by size (**Small**, **Medium**, **Large**) automatically, or steer the 3D simulated arm yourself from your computer, phone, or tablet.

```text
Your Web Browser  <--->  AgroBotics Local Server  <--->  DobotLab 3D Robot Simulation
(Admin & Manual UI)       (Runs on your Windows PC)       (Magician Lite Virtual Arm)
```

---

## Before You Start: Install These Free Programs

Install these on your Windows PC before running the app:

1. **Python 3.11 or newer** — Download from [python.org/downloads](https://www.python.org/downloads/).
   > **Important:** On the very first screen of the Python installer, **check the box at the bottom that says `Add python.exe to PATH`** before clicking **Install Now**.
2. **DobotLab Desktop** — Download from the [Dobot Download Center](https://www.dobot.us/download-center/). This runs the 3D Virtual Simulation arm.
3. **DobotLink** — Download from the [Dobot Download Center](https://www.dobot.us/download-center/). This small background helper connects DobotLab to the robot.
4. **A Web Browser** — Microsoft Edge, Google Chrome, or Firefox.

> **Just want to preview the web app without DobotLab?** You can skip DobotLab and DobotLink for now and set `DOBOT_DRIVER=mock` in Part 1, Step 2 below. The app will use its built-in software simulator instead.

---

## Part 1: Quick Start (No Coding Required)

### Step 1: Download and unzip the project
1. On GitHub, click the green **`<> Code`** button and choose **Download ZIP**.
2. Right-click the downloaded `.zip` file and choose **Extract All…** to unzip it somewhere easy to find (like your Desktop or Documents).
3. Open the extracted **`SIGNALS-AGROBOT`** folder.

### Step 2: Double-click `start.bat`
Inside the `SIGNALS-AGROBOT` folder, **double-click `start.bat`** (`start` if file extensions are hidden).

- **On your very first run**, `start.bat` automatically:
  1. Sets up a private Python environment and installs the required packages (takes 1–2 minutes).
  2. Creates your personal `.env` settings file with a random security key and opens it in **Notepad**.
  3. In Notepad, find `AGROBOT_ADMIN_PASSWORD=replace-with-strong-password`, replace `replace-with-strong-password` with any password you choose, press **Ctrl + S** to save, and close Notepad.
     - *(Optional: if you want to preview the app **without DobotLab**, also change `DOBOT_DRIVER=versepy` to `DOBOT_DRIVER=mock` before saving.)*
  4. Starts the AgroBotics server and **opens `http://127.0.0.1:8000` in your browser automatically**.
- **On every run after that**, double-clicking `start.bat` skips setup and opens the web app in a couple of seconds.
- **Leave the black `AgroBotics Mango Sorter` window open** while using the app (you can minimize it).

> **Tip — Open on your phone or tablet on the same Wi-Fi:**
> Look at the `Open on Wi-Fi:` address printed at the top of the `start.bat` window (for example, `http://192.168.1.42:8000`) and type that into your phone's browser.

---

## Part 2: Connecting the 3D Arm in DobotLab (Every Time)

Once `start.bat` is running, connect the 3D robot arm in these five steps:

1. **Start DobotLink:** Open **DobotLink** from the Windows Start Menu if it is not already running (look for the small DobotLink icon in the bottom-right taskbar near the clock).
2. **Open DobotLab Desktop:** Launch **Virtual Simulation Lab** with the **Magician Lite** robot arm.
3. **Connect the virtual arm:** Click the **Connect** (chain-link) icon next to the `Magician Lite` dropdown in the 3D panel until the coordinate numbers light up.
4. **Run the bridge script:**
   - Switch to the **Python Programming** tab in DobotLab.
   - Click **Import** (or **File → Open**) and select **`simulation/mango_sorting_arm.py`** from your `SIGNALS-AGROBOT` folder.
   - Open **Run window** and click **Run program**.
   - Wait 1–2 seconds until the console prints:
     ```text
     [AgroBotics] Bridge connected (keep-alive + 100% sim speed + 25Hz Hold-to-Jog active).
     ```
5. **Sign in on the web app:** Go back to your browser (`http://127.0.0.1:8000`), sign in with your username (`admin` by default) and the password you saved in `.env`, and check that the top bar shows **`Bridge: Connected`**.

---

## Part 3: Using the Controls

### Admin Dashboard (`admin.html`)
- **Live Camera View:** Shows the sorting camera with optional detection boxes (**Boxes: On/Off**).
- **Camera Source:** Switch between the built-in **Synthetic Conveyor** demo, a plugged-in USB webcam (`0`), a video file, or a network camera URL.
- **Thresholds & Calibration:** Click **Calibrate ROI** to match pixel sizes to millimeters, or adjust **Small Max** and **Medium Max** sizes.
- **Auto Sorting:** Click **Start sorting** to pick and place mangoes automatically, **Pause** to pause, or **Reset counts** to clear the counters.
- **Demo Mode:** Toggle **Demo Mode: On** in the top bar anytime to click around locally without moving the simulated arm.

### Manual Control (`control.html`)
Click **Manual Control** from the top bar (or navigate directly to `http://127.0.0.1:8000/control.html`):

- **Hold vs. Step:**
  - **Hold** *(default)*: Press and hold any direction button to glide the arm smoothly; let go to stop.
  - **1 mm / 10 mm / 25 mm**: Click once to nudge the arm by an exact distance.
- **Arm (Joint) vs. Linear (XYZ):**
  - **Arm (Joint)** *(default)*: **Rotate Left / Right** smoothly swings the base (`J1`) in a circle without extending or contracting the arm; **Extend / Retract** reaches out or pulls back (`J2`); **Up / Down** lifts straight vertically (`Z`).
  - **Linear (XYZ)**: Moves the gripper along straight X/Y/Z grid lines when you need square table alignment.
- **Base, Wrist, Claw & Speed:** Use **Base Left / Right (J1)**, **-R / +R** (wrist), **Open / Close claw**, and the **Arm Speed (20–100%)** slider.
- **Keyboard Control:** Click **Keyboard Jog: On** to steer with **`W` `A` `S` `D`** (or Arrow keys), **`Q` / `E`** (Up/Down), and **`Space`** (Emergency Stop).
- **2D Workspace Map & Saved Poses:** The shaded circular ring shows the arm's safe reach (`145–310 mm` from the base). Use **Go** to jump to **Home** or any bin, or move the arm somewhere new and click **Save Here** to remember that spot.

### Stopping the App Cleanly
1. Click **Stop** in DobotLab's Python editor.
2. Close the `AgroBotics Mango Sorter` window (or press **`Ctrl + C`** inside it).

---

## Troubleshooting (Common Issues)

| What you see | How to fix it |
| --- | --- |
| `Python 3.11+ was not found` (or `'python' is not recognized`) | Re-run the Python installer, choose **Modify** (or reinstall), and make sure **`Add python.exe to PATH`** is checked. Then double-click `start.bat` again. |
| Windows says **"Windows protected your PC"** when running `start.bat` | This is normal for `.bat` files downloaded in a GitHub ZIP. Click **More info**, then **Run anyway**. |
| **`Bridge: Offline`** badge in the web app | Check all three: (1) **DobotLink** is running in the system tray, (2) the **Connect** chain-link icon is active in DobotLab's 3D panel, and (3) **`simulation/mango_sorting_arm.py`** is running in DobotLab's Python editor. |
| **`First-time setup needed`** banner or **`Invalid user or password`** | Open `.env` in Notepad, set `AGROBOT_ADMIN_PASSWORD` to a real password (not `replace-with-strong-password`), save, and close/re-open `start.bat`. |
| DobotLab shows a joint-limit popup or stops moving | Click **Home** or **EMERGENCY STOP** in the web app (this clears DobotLab alarms automatically). Keep targets inside the shaded ring on the 2D map (`Reach 145–310 mm`, `Z -60 to 150 mm`). |
| Page does not show recent changes | Press **`Ctrl + Shift + R`** in your browser to force a fresh reload. |
| Can't connect from a phone on Wi-Fi | Confirm both devices are on the same Wi-Fi network, and allow Python through Windows Defender Firewall when prompted. |

---

## Safety Notice

- The web UI displays a **Simulation** pill whenever `sim` is `true` so simulated arm state is never confused with physical hardware.
- Software **EMERGENCY STOP** (`/api/stop`) halts queued commands, pauses autonomous sorting, stops the conveyor, and opens the gripper, **but it never replaces a physical hardware E-stop** on a live robotic arm.

---

<details>
<summary><strong>Technical Reference (For Developers &amp; Instructors)</strong></summary>

### Manual PowerShell Setup (Without `start.bat`)

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install --only-binary :all: fastapi "uvicorn[standard]" numpy opencv-python-headless python-dotenv websockets pytest httpx
Copy-Item .env.example .env
.venv\Scripts\python.exe -m backend.app
```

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
| `DOBOT_BRIDGE_TOKEN` | *(empty — loopback only)* | Shared token for `X-Bridge-Token` on `/api/bridge/*` (must also match `BRIDGE_TOKEN` in `simulation/mango_sorting_arm.py` if set) |
| `DOBOTLINK_WS_URL` | `ws://127.0.0.1:9090` | DobotLink WebSocket endpoint |
| `CAMERA_SOURCE` | `synthetic` | Camera source: `synthetic`, USB index (`0`–`16`), local video path, or `rtsp://`/`http://` URL |

### Scene Coordinates & Workspace Limits

Edit `config/sorter_config.json` to adjust `home_pose`, `workspace_bounds` (`x_min/max`, `y_min/max`, `z_min/max`, `r_min/max`, `radius_min/max`), `safe_z`, `pick_z`, `drop_z`, `bins` (`small`, `medium`, `large`), default `thresholds`, and `vision` settings.

### Diagnostics & Automated Tests

Verify DobotLink WebSocket connectivity (`ws://127.0.0.1:9090`):
```powershell
.venv\Scripts\python.exe scripts/probe_dobot_bridge.py
```

Run the full automated test suite:
```powershell
.venv\Scripts\python.exe -m pytest -v
```

### Repository Structure

```text
SIGNALS-AGROBOT/
├── .env.example                          # Environment variable template (copy to .env)
├── .gitignore
├── AGENTS.md
├── README.md
├── start.bat                             # One-click Windows setup & launcher (opens browser automatically)
├── config/
│   └── sorter_config.json                # Home pose, Magician Lite workspace bounds, bins, thresholds, ROI
├── backend/
│   ├── app.py                            # FastAPI server, page routes, SSE /api/events, /api/* and /api/bridge/*
│   ├── auth/                             # scrypt password hashing + HMAC-SHA256 HttpOnly session cookies
│   ├── dobot_bridge/                     # MockSimDriver, VersePyBridgeDriver, DobotLinkRpcDriver
│   ├── vision/                           # Synthetic conveyor + OpenCV camera/video/RTSP sources, MangoDetector
│   └── sorter/                           # Thread-safe SorterController (auto sorting, hold/step jog, teach, E-stop)
├── frontend/
│   ├── login.html                        # Session sign-in / registration page
│   ├── admin.html                        # Live feed, camera switcher, thresholds, auto sort, E-stop
│   ├── control.html                      # Hold/step Arm (Joint) & Linear (XYZ) jog, 2D map, saved poses, E-stop
│   ├── styles/                           # Shared CSS tokens and component styles (tokens.css, app.css)
│   ├── js/                               # ES modules (api.js, login.js, admin.js, control.js)
│   └── assets/                           # Static images (image.jpg, logo.jpg)
├── simulation/
│   ├── mango_sorting_arm.py              # Keep-alive Python bridge script to import into DobotLab
│   └── Mango sorting arm.versepy         # DobotLab Virtual Simulation project (sceneType: 5)
├── scripts/
│   └── probe_dobot_bridge.py             # Diagnostic tool for DobotLink WebSocket and bridge ping
├── tests/                                # Pytest suite (auth, frontend, vision, sorter, API, VersePy bridge)
└── docs/                                 # Implementation plans, mockups, and session summaries
```

</details>
