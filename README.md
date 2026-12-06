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

> **Just want to preview the web app without DobotLab?** You can skip DobotLab and DobotLink for now and set `DOBOT_DRIVER=mock` in Step 3 below. The app will use its built-in software simulator instead.

---

## Part 1: One-Time Setup (About 3 Minutes)

You only need to do these three steps once on your computer.

### Step 1: Download the project folder and open Terminal inside it
1. On GitHub, click the green **`<> Code`** button and choose **Download ZIP**.
2. Right-click the downloaded `.zip` file and choose **Extract All…** to unzip it somewhere easy to find (for example, your Desktop or Documents).
3. Open the extracted **`SIGNALS-AGROBOT`** folder.
4. Open a PowerShell terminal inside that folder:
   - **Windows 11:** Right-click an empty spot inside the folder and click **Open in Terminal**.
   - **Windows 10:** Click the folder address bar at the top, type `powershell`, and press **Enter**.

### Step 2: Install the required Python packages
Copy and paste the two lines below into the Terminal window, press **Enter**, and wait 1–2 minutes until the blinking cursor returns:

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install --only-binary :all: fastapi "uvicorn[standard]" numpy opencv-python-headless python-dotenv websockets pytest httpx
```

*(What this installs: `fastapi`, `uvicorn[standard]`, `numpy`, `opencv-python-headless`, `python-dotenv`, `websockets`, `pytest`, and `httpx` inside a private `.venv` folder so nothing else on your PC is changed.)*

### Step 3: Create your personal login file (`.env`)
In the same Terminal window, run these two lines to create your settings file and open it in Notepad:

```powershell
Copy-Item .env.example .env
notepad .env
```

In Notepad, change these three lines to values you choose, then press **Ctrl + S** to save and close Notepad:

```ini
AGROBOT_SECRET_KEY=put-any-long-random-phrase-here-at-least-20-characters
AGROBOT_ADMIN_USER=admin
AGROBOT_ADMIN_PASSWORD=choose-your-own-password
```

- **Using DobotLab 3D Simulation?** Leave `DOBOT_DRIVER=versepy` as-is.
- **Testing without DobotLab?** Change `DOBOT_DRIVER=versepy` to `DOBOT_DRIVER=mock`.
- **Keep `.env` private:** Never share or upload your `.env` file.

---

## Part 2: Running the App with DobotLab (Every Time)

Follow these four steps in order each time you want to use AgroBotics.

### Step 1: Start DobotLink
Open **DobotLink** from your Windows Start Menu if it is not already running. You should see the small DobotLink icon in the bottom-right Windows system tray (near the clock).

### Step 2: Start the AgroBotics web server
Open Terminal inside your `SIGNALS-AGROBOT` folder (same as Part 1, Step 1) and run:

```powershell
.venv\Scripts\python.exe -m backend.app
```

Wait a few seconds until you see:
```text
INFO:     Uvicorn running on http://0.0.0.0:8000 (Press CTRL+C to quit)
```
**Leave this Terminal window open** while you use the app (you can minimize it).

### Step 3: Connect the 3D Arm in DobotLab Desktop
1. Open **DobotLab Desktop** and launch **Virtual Simulation Lab** with the **Magician Lite** robot arm.
2. In the 3D simulation panel, click the **Connect** (chain-link) icon next to the `Magician Lite` dropdown. Wait until the robot's coordinate numbers light up.
3. Switch to the **Python Programming** editor tab in DobotLab.
4. Click **Import** (or **File → Open**) and choose **`simulation/mango_sorting_arm.py`** from your `SIGNALS-AGROBOT` folder.
5. Click **Run window** to open the bottom output console, then click **Run program**.
6. Wait 1–2 seconds until the DobotLab console prints:
   ```text
   [AgroBotics] Bridge connected (keep-alive + 100% sim speed + 25Hz Hold-to-Jog active).
   ```

### Step 4: Open the Web App in your browser
1. Open your browser and go to: **`http://127.0.0.1:8000`**
2. Sign in using the `AGROBOT_ADMIN_USER` and `AGROBOT_ADMIN_PASSWORD` you saved in `.env`.
3. Look at the top bar—you should see a green **`Bridge: Connected`** badge. You are ready to control the arm.

> **Tip — Control from a phone or tablet on the same Wi-Fi:**
> Open a second Terminal window, type `ipconfig`, and look for **IPv4 Address** (for example, `192.168.1.42`). On your phone's browser, open `http://192.168.1.42:8000`.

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
2. Go back to the AgroBotics Terminal window and press **`Ctrl + C`**, then close the window.

---

## Troubleshooting (Common Issues)

| What you see | How to fix it |
| --- | --- |
| `'python' is not recognized` in Terminal | Re-run the Python installer, choose **Modify** (or reinstall), and make sure **`Add python.exe to PATH`** is checked. Then open a brand-new Terminal window. |
| **`Bridge: Offline`** badge in the web app | Check all three: (1) **DobotLink** is running in the system tray, (2) the **Connect** chain-link icon is active in DobotLab's 3D panel, and (3) **`simulation/mango_sorting_arm.py`** is running in DobotLab's Python editor. |
| **`Invalid user or password`** on login | Make sure you created `.env` (not just `.env.example`), set a non-empty `AGROBOT_ADMIN_PASSWORD`, saved the file, and restarted the server (`Ctrl + C`, then run `.venv\Scripts\python.exe -m backend.app` again). |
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
