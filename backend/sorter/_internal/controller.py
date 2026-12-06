"""Thread-safe autonomous sorting loop, manual control, and E-stop coordinator."""

from __future__ import annotations

import asyncio
from collections import deque
from collections.abc import Callable
from datetime import datetime
import threading

from backend.dobot_bridge import (
    ArmBusyError,
    ArmDriver,
    ArmPose,
    BridgeDisconnectedError,
    MotionAbortedError,
)
from backend.vision import VisionPipeline, create_camera_source

from .config import SorterConfig, save_config

_TEACH_TARGETS = frozenset({"home", "small", "medium", "large"})


class SorterController:
    """Coordinates arm motion, vision detection, sorting counters, and E-stop safety."""

    def __init__(
        self,
        config: SorterConfig,
        driver: ArmDriver,
        vision: VisionPipeline,
    ) -> None:
        self._config = config
        self._driver = driver
        self._vision = vision

        self._state_lock = threading.RLock()
        self._cmd_lock = threading.Lock()
        self._abort_event = threading.Event()
        self._listeners_lock = threading.Lock()
        self._listeners: set[tuple[asyncio.AbstractEventLoop, asyncio.Event]] = set()

        self._mode = "idle"
        self._active_manual_cmd: str | None = None
        self._active_jog_axis = "idle"
        self._jog_watchdog: threading.Timer | None = None
        self._jog_watchdog_timeout_s = 1.2
        self._counts = {"small": 0, "medium": 0, "large": 0}
        self._small_max_mm = float(config.small_max_mm)
        self._med_max_mm = float(config.med_max_mm)
        self._log: deque[str] = deque(maxlen=40)

        self._auto_thread: threading.Thread | None = None
        self._closed = False

        if hasattr(self._driver, "add_state_callback"):
            self._driver.add_state_callback(self._notify_listeners)

        self._vision.set_thresholds(self._small_max_mm, self._med_max_mm)
        driver_state = self._driver.get_state()
        self._add_log(
            f"[Ready] AgroBotics controller active (driver={driver_state.driver_name}, sim={driver_state.sim})."
        )

    @property
    def is_closed(self) -> bool:
        """Whether the controller is shutting down."""
        return self._closed

    def subscribe(self, loop: asyncio.AbstractEventLoop, event: asyncio.Event) -> None:
        """Register an asyncio event to wake when controller or bridge state changes."""
        with self._listeners_lock:
            self._listeners.add((loop, event))

    def unsubscribe(self, loop: asyncio.AbstractEventLoop, event: asyncio.Event) -> None:
        """Remove a previously registered SSE listener."""
        with self._listeners_lock:
            self._listeners.discard((loop, event))

    def _notify_listeners(self) -> None:
        with self._listeners_lock:
            snapshot = list(self._listeners)
        for loop, event in snapshot:
            try:
                loop.call_soon_threadsafe(event.set)
            except RuntimeError:
                pass

    def _add_log(self, msg: str) -> None:
        stamp = datetime.now().strftime("%H:%M:%S")
        with self._state_lock:
            self._log.appendleft(f"[{stamp}] {msg}")
        self._notify_listeners()

    def _stop_auto_worker(self) -> None:
        self._abort_event.set()
        self._vision.set_conveyor_running(False)
        thread = self._auto_thread
        if thread is not None and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=2.5)
        self._auto_thread = None

    def _cancel_jog_watchdog(self) -> None:
        with self._state_lock:
            timer = self._jog_watchdog
            self._jog_watchdog = None
        if timer is not None:
            timer.cancel()

    def _arm_jog_watchdog(self) -> None:
        self._cancel_jog_watchdog()
        timer = threading.Timer(self._jog_watchdog_timeout_s, self._on_jog_watchdog_expired)
        timer.daemon = True
        with self._state_lock:
            if self._closed or self._active_jog_axis == "idle":
                return
            self._jog_watchdog = timer
        timer.start()

    def _on_jog_watchdog_expired(self) -> None:
        with self._state_lock:
            if self._active_jog_axis == "idle":
                return
            expired_axis = self._active_jog_axis
            self._active_jog_axis = "idle"
            self._jog_watchdog = None
        try:
            self._driver.jog_hold("idle")
        except Exception:
            pass
        self._add_log(f"Hold-jog '{expired_axis}' auto-stopped (dead-man timeout).")

    def set_auto(self, on: bool) -> None:
        """Start or pause the autonomous vision-guided mango-sorting loop."""
        if on:
            if self._active_jog_axis != "idle":
                self.jog_hold("idle")
            if self._cmd_lock.locked():
                raise ArmBusyError(
                    "Arm is busy executing a manual command. Wait for completion or trigger E-STOP."
                )
            arm_state = self._driver.get_state()
            if arm_state.driver_name == "versepy" and not arm_state.bridge_connected:
                raise BridgeDisconnectedError(
                    "DobotLab Virtual Simulation is not connected. Run simulation/mango_sorting_arm.py in DobotLab first."
                )
            with self._state_lock:
                if self._mode == "auto" and self._auto_thread and self._auto_thread.is_alive():
                    return
                self._abort_event.clear()
                self._mode = "auto"
                self._auto_thread = threading.Thread(
                    target=self._auto_loop,
                    name="auto-sorter",
                    daemon=True,
                )
                self._auto_thread.start()
            self._add_log("Autonomous camera-guided sorting started.")
        else:
            with self._state_lock:
                was_auto = self._mode == "auto"
                self._mode = "idle"
            self._stop_auto_worker()
            try:
                self._driver.set_conveyor(False)
            except Exception:
                pass
            if was_auto:
                self._add_log("Autonomous sorting paused.")
            else:
                self._notify_listeners()

    def _check_auto_active(self) -> None:
        with self._state_lock:
            is_auto = self._mode == "auto"
        if not is_auto or self._abort_event.is_set() or self._closed:
            raise MotionAbortedError("Autonomous cycle interrupted.")

    def _auto_loop(self) -> None:
        stable_frames = 0
        last_label: str | None = None
        required = self._config.vision.stable_frames_required

        try:
            self._vision.set_conveyor_running(True)
            self._driver.set_conveyor(True)

            while not self._closed:
                self._check_auto_active()
                det = self._vision.get_latest_detection()
                if det is None:
                    stable_frames = 0
                    last_label = None
                    self._abort_event.wait(timeout=0.05)
                    continue

                if det.label == last_label:
                    stable_frames += 1
                else:
                    last_label = det.label
                    stable_frames = 1

                if stable_frames < required:
                    self._abort_event.wait(timeout=0.05)
                    continue

                # Mango stabilized in ROI: halt conveyor and execute pick-and-place.
                self._vision.set_conveyor_running(False)
                self._driver.set_conveyor(False)
                stable_frames = 0
                last_label = None

                size_key = det.label.lower()
                with self._state_lock:
                    bin_pose = self._config.bins[size_key]

                # Preserve current wrist angle (r=None) over the conveyor to avoid unnecessary spin.
                self._check_auto_active()
                self._driver.move(
                    det.pick_x, det.pick_y, self._config.safe_z, None, self._abort_event
                )
                self._driver.set_claw(False)
                self._check_auto_active()
                self._driver.move(
                    det.pick_x, det.pick_y, self._config.pick_z, None, self._abort_event
                )
                self._driver.set_claw(True)
                self._vision.consume_active_mango()
                self._check_auto_active()
                self._driver.move(
                    det.pick_x, det.pick_y, self._config.safe_z, None, self._abort_event
                )
                self._check_auto_active()
                self._driver.move(
                    bin_pose.x, bin_pose.y, self._config.safe_z, bin_pose.r, self._abort_event
                )
                self._check_auto_active()
                self._driver.move(
                    bin_pose.x, bin_pose.y, self._config.drop_z, bin_pose.r, self._abort_event
                )
                self._driver.set_claw(False)
                self._check_auto_active()
                self._driver.move(
                    bin_pose.x, bin_pose.y, self._config.safe_z, bin_pose.r, self._abort_event
                )

                with self._state_lock:
                    self._counts[size_key] += 1
                self._add_log(
                    f"Vision: {det.label} ({det.length_mm:.0f}mm) -> Picked & sorted to {size_key.upper()} bin."
                )

                self._check_auto_active()
                self._vision.set_conveyor_running(True)
                self._driver.set_conveyor(True)

        except MotionAbortedError:
            pass
        except Exception as exc:
            with self._state_lock:
                self._mode = "idle"
            self._vision.set_conveyor_running(False)
            try:
                self._driver.set_conveyor(False)
            except Exception:
                pass
            self._add_log(f"Auto sorting stopped: {exc}")

    def emergency_stop(self) -> None:
        """Immediately preempt active motion, pause sorting, stop conveyor, and open claw."""
        self._cancel_jog_watchdog()
        with self._state_lock:
            self._mode = "idle"
            self._active_jog_axis = "idle"
        self._abort_event.set()
        self._vision.set_conveyor_running(False)
        self._driver.stop()
        thread = self._auto_thread
        if thread is not None and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=1.5)
        self._auto_thread = None
        self._add_log("EMERGENCY STOP -> Motion halted, conveyor stopped, claw OPEN.")

    def _prepare_manual(self) -> None:
        with self._state_lock:
            was_auto = self._mode == "auto"
            self._mode = "manual"
        self._stop_auto_worker()
        if was_auto or self._driver.get_state().conveyor_running:
            try:
                self._driver.set_conveyor(False)
            except Exception:
                pass
        self._abort_event.clear()

    def _run_manual(self, cmd_name: str, action: Callable[[], None]) -> None:
        if self._active_jog_axis != "idle":
            self.jog_hold("idle")
        if not self._cmd_lock.acquire(blocking=False):
            raise ArmBusyError(
                "Arm is busy executing another command. Wait for completion or trigger E-STOP."
            )
        try:
            with self._state_lock:
                self._active_manual_cmd = cmd_name
            self._notify_listeners()
            self._prepare_manual()
            action()
        finally:
            with self._state_lock:
                self._active_manual_cmd = None
            self._cmd_lock.release()
            self._notify_listeners()

    def home(self) -> None:
        """Pause auto mode and move arm to calibrated Home pose."""
        self._run_manual("home", lambda: self._driver.home(self._abort_event))
        hp = self._driver.get_state().pose
        self._add_log(
            f"Dobot moved to Home ({hp.x:.0f}, {hp.y:.0f}, {hp.z:.0f}, R={hp.r:.0f})."
        )

    def move(self, x: float, y: float, z: float, r: float | None = None) -> None:
        """Pause auto mode and move arm to validated XYZ[R] coordinates."""
        self._run_manual("move", lambda: self._driver.move(x, y, z, r, self._abort_event))
        self._add_log(f"Manual move to ({float(x):.1f}, {float(y):.1f}, {float(z):.1f}) mm.")

    def jog(self, dx: float, dy: float, dz: float) -> None:
        """Pause auto mode and jog arm by validated relative mm offsets."""
        self._run_manual("jog", lambda: self._driver.jog(dx, dy, dz, self._abort_event))
        self._add_log(f"Manual jog dX:{dx:+.1f}, dY:{dy:+.1f}, dZ:{dz:+.1f} mm.")

    def jog_hold(self, axis: str, is_joint: bool = False) -> None:
        """Start, keep alive, or stop continuous hold-to-jog with a dead-man safety watchdog."""
        normalized = axis.strip().lower()
        if normalized == "idle":
            self._cancel_jog_watchdog()
            with self._state_lock:
                was_active = self._active_jog_axis != "idle"
                self._active_jog_axis = "idle"
            try:
                self._driver.jog_hold("idle", is_joint=False)
            except Exception:
                pass
            if was_active:
                self._notify_listeners()
            return

        if self._cmd_lock.locked():
            raise ArmBusyError(
                "Arm is busy executing another command. Wait for completion or trigger E-STOP."
            )

        joint_flag = bool(is_joint) or normalized.startswith("j")
        with self._state_lock:
            prev_axis = self._active_jog_axis
            was_auto = self._mode == "auto"
        if was_auto or prev_axis == "idle":
            self._prepare_manual()

        self._driver.jog_hold(normalized, is_joint=joint_flag)
        with self._state_lock:
            self._active_jog_axis = normalized
        self._arm_jog_watchdog()
        if prev_axis != normalized:
            mode_label = "joint" if joint_flag else "Cartesian"
            self._add_log(f"Continuous hold-jog started: {normalized.upper()} ({mode_label}).")
        else:
            self._notify_listeners()

    def set_claw(self, closed: bool) -> None:
        """Pause auto mode and open or close the gripper claw."""
        self._run_manual("claw", lambda: self._driver.set_claw(bool(closed)))
        self._add_log(f"Manual claw {'CLOSED' if closed else 'OPEN'}.")

    def set_speed(self, speed_ratio: int) -> int:
        """Update arm JOG and PTP speed ratio (10..100%)."""
        ratio = int(speed_ratio)
        self._driver.set_speed(ratio)
        self._add_log(f"Arm speed set to {ratio}%.")
        return ratio

    def teach_pose(self, target: str, pose: ArmPose | None = None) -> ArmPose:
        """Persist the current (or provided) arm pose as home or a sorting bin target."""
        normalized = target.strip().lower()
        if normalized not in _TEACH_TARGETS:
            raise ValueError(
                f"Invalid teach target '{target}'. Expected one of: home, small, medium, large."
            )
        resolved = pose if pose is not None else self._driver.get_state().pose
        self._config.workspace_bounds.validate(resolved)
        with self._state_lock:
            if normalized == "home":
                self._config.home_pose = resolved
                self._driver.set_home_pose(resolved)
            else:
                self._config.bins[normalized] = resolved
            self._config.small_max_mm = self._small_max_mm
            self._config.med_max_mm = self._med_max_mm
            save_config(self._config)
        self._add_log(
            f"Taught {normalized.upper()} pose -> ({resolved.x:.1f}, {resolved.y:.1f}, {resolved.z:.1f}, R={resolved.r:.1f})."
        )
        return resolved

    def reset_counts(self) -> None:
        """Reset Small/Medium/Large sorted mango counters to zero."""
        with self._state_lock:
            self._counts = {"small": 0, "medium": 0, "large": 0}
        self._add_log("Mango size counters reset to 0.")

    def calibrate_camera(self, known_length_mm: float = 100.0) -> float:
        """Calibrate pixel-to-mm scale against the known reference object in ROI."""
        px_per_mm = self._vision.calibrate(known_length_mm=known_length_mm)
        self._add_log(f"Camera ROI calibrated: {px_per_mm:.3f} px/mm.")
        return px_per_mm

    def set_camera_source(
        self, source_spec: str, persist: bool = False
    ) -> dict[str, object]:
        """Validate, open, and switch the active vision source at runtime."""
        new_source, normalized = create_camera_source(source_spec, self._config.vision)
        self._vision.set_source(new_source, normalized)
        if persist:
            with self._state_lock:
                self._config.vision.camera_source = normalized
                self._config.small_max_mm = self._small_max_mm
                self._config.med_max_mm = self._med_max_mm
                save_config(self._config)
        info = self._vision.get_source_info()
        self._add_log(f"Switched camera source -> {info['source']} ({info['kind']}).")
        return info

    def set_thresholds(self, small_max_mm: float, med_max_mm: float) -> None:
        """Validate and update mango length classification thresholds."""
        s_val = float(small_max_mm)
        m_val = float(med_max_mm)
        if s_val <= 0 or s_val >= m_val:
            raise ValueError("Thresholds must satisfy 0 < smallMax < medMax.")
        with self._state_lock:
            self._small_max_mm = s_val
            self._med_max_mm = m_val
        self._vision.set_thresholds(s_val, m_val)
        self._add_log(f"Updated thresholds: Small < {s_val:.0f}mm, Medium <= {m_val:.0f}mm.")

    def get_status(self) -> dict[str, object]:
        """Return status JSON matching frontend/admin.html and frontend/control.html."""
        arm_state = self._driver.get_state()
        driver_jog = getattr(self._driver, "active_jog_axis", None)
        if driver_jog == "idle":
            with self._state_lock:
                if self._active_jog_axis != "idle":
                    self._active_jog_axis = "idle"
                    self._cancel_jog_watchdog()
        det = self._vision.get_latest_detection()
        with self._state_lock:
            active_cmd = self._active_manual_cmd or arm_state.active_command
            busy = bool(self._active_manual_cmd is not None or arm_state.busy)
            return {
                "mode": self._mode,
                "sim": arm_state.sim,
                "clawClosed": arm_state.claw_closed,
                "pos": arm_state.pose.to_dict(),
                "joints": list(arm_state.joints) if arm_state.joints is not None else None,
                "counts": dict(self._counts),
                "thresholds": {
                    "smallMax": self._small_max_mm,
                    "medMax": self._med_max_mm,
                },
                "detection": det.to_dict() if det is not None else None,
                "camera": self._vision.get_source_info(),
                "bridgeConnected": arm_state.bridge_connected,
                "driver": arm_state.driver_name,
                "busy": busy,
                "activeCommand": active_cmd,
                "jogAxis": self._active_jog_axis,
                "speedRatio": arm_state.speed_ratio,
                "bounds": self._config.workspace_bounds.to_dict(),
                "poses": {
                    "home": self._config.home_pose.to_dict(),
                    "bins": {
                        k: v.to_dict() for k, v in self._config.bins.items()
                    },
                },
                "log": list(self._log),
            }

    def close(self) -> None:
        """Shut down sorting worker, vision loop, and driver safely."""
        self._closed = True
        self._cancel_jog_watchdog()
        self._notify_listeners()
        self._stop_auto_worker()
        self._vision.stop()
        self._driver.close()
