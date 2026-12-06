"""Thread-safe autonomous sorting loop, manual control, and E-stop coordinator."""

from __future__ import annotations

from collections import deque
from datetime import datetime
import threading
import time

from backend.dobot_bridge import (
    ArmDriver,
    BridgeDisconnectedError,
    MotionAbortedError,
)
from backend.vision import VisionPipeline

from .config import SorterConfig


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

        self._mode = "idle"
        self._counts = {"small": 0, "medium": 0, "large": 0}
        self._small_max_mm = float(config.small_max_mm)
        self._med_max_mm = float(config.med_max_mm)
        self._log: deque[str] = deque(maxlen=40)

        self._auto_thread: threading.Thread | None = None
        self._closed = False

        self._vision.set_thresholds(self._small_max_mm, self._med_max_mm)
        driver_state = self._driver.get_state()
        self._add_log(
            f"[Ready] AgroBotics controller active (driver={driver_state.driver_name}, sim={driver_state.sim})."
        )

    def _add_log(self, msg: str) -> None:
        stamp = datetime.now().strftime("%H:%M:%S")
        with self._state_lock:
            self._log.appendleft(f"[{stamp}] {msg}")

    def _stop_auto_worker(self) -> None:
        self._abort_event.set()
        self._vision.set_conveyor_running(False)
        thread = self._auto_thread
        if thread is not None and thread.is_alive() and thread is not threading.current_thread():
            thread.join(timeout=2.5)
        self._auto_thread = None

    def set_auto(self, on: bool) -> None:
        """Start or pause the autonomous vision-guided mango-sorting loop."""
        if on:
            arm_state = self._driver.get_state()
            if arm_state.driver_name == "versepy" and not arm_state.bridge_connected:
                raise BridgeDisconnectedError(
                    "DobotLab Virtual Simulation is not connected. Run simulation/Mango sorting arm.versepy in DobotLab first."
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
                bin_pose = self._config.bins[size_key]

                self._check_auto_active()
                self._driver.move(
                    det.pick_x, det.pick_y, self._config.safe_z, 0.0, self._abort_event
                )
                self._driver.set_claw(False)
                self._check_auto_active()
                self._driver.move(
                    det.pick_x, det.pick_y, self._config.pick_z, 0.0, self._abort_event
                )
                self._driver.set_claw(True)
                self._vision.consume_active_mango()
                self._check_auto_active()
                self._driver.move(
                    det.pick_x, det.pick_y, self._config.safe_z, 0.0, self._abort_event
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
        with self._state_lock:
            self._mode = "idle"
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

    def home(self) -> None:
        """Pause auto mode and move arm to calibrated Home pose."""
        self._prepare_manual()
        with self._cmd_lock:
            self._driver.home(self._abort_event)
        hp = self._config.home_pose
        self._add_log(f"Dobot moved to Home ({hp.x:.0f}, {hp.y:.0f}, {hp.z:.0f}, {hp.r:.0f}).")

    def move(self, x: float, y: float, z: float, r: float | None = None) -> None:
        """Pause auto mode and move arm to validated XYZ[R] coordinates."""
        self._prepare_manual()
        with self._cmd_lock:
            self._driver.move(x, y, z, r, self._abort_event)
        self._add_log(f"Manual move to ({float(x):.1f}, {float(y):.1f}, {float(z):.1f}) mm.")

    def jog(self, dx: float, dy: float, dz: float) -> None:
        """Pause auto mode and jog arm by validated relative mm offsets."""
        self._prepare_manual()
        with self._cmd_lock:
            self._driver.jog(dx, dy, dz, self._abort_event)
        self._add_log(f"Manual jog dX:{dx:+.1f}, dY:{dy:+.1f}, dZ:{dz:+.1f} mm.")

    def set_claw(self, closed: bool) -> None:
        """Pause auto mode and open or close the gripper claw."""
        self._prepare_manual()
        with self._cmd_lock:
            self._driver.set_claw(bool(closed))
        self._add_log(f"Manual claw {'CLOSED' if closed else 'OPEN'}.")

    def reset_counts(self) -> None:
        """Reset Small/Medium/Large sorted mango counters to zero."""
        with self._state_lock:
            self._counts = {"small": 0, "medium": 0, "large": 0}
        self._add_log("Mango size counters reset to 0.")

    def calibrate_camera(self) -> float:
        """Calibrate pixel-to-mm scale against the known reference object in ROI."""
        px_per_mm = self._vision.calibrate()
        self._add_log(f"Camera ROI calibrated: {px_per_mm:.3f} px/mm.")
        return px_per_mm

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
        det = self._vision.get_latest_detection()
        with self._state_lock:
            return {
                "mode": self._mode,
                "sim": arm_state.sim,
                "clawClosed": arm_state.claw_closed,
                "pos": arm_state.pose.to_dict(),
                "counts": dict(self._counts),
                "thresholds": {
                    "smallMax": self._small_max_mm,
                    "medMax": self._med_max_mm,
                },
                "detection": det.to_dict() if det is not None else None,
                "bridgeConnected": arm_state.bridge_connected,
                "driver": arm_state.driver_name,
                "log": list(self._log),
            }

    def close(self) -> None:
        """Shut down sorting worker, vision loop, and driver safely."""
        self._closed = True
        self._stop_auto_worker()
        self._vision.stop()
        self._driver.close()
