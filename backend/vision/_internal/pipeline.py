"""Background vision loop, calibration routine, source switching, and MJPEG generator."""

from __future__ import annotations

import threading
import time
from typing import Iterator

import cv2
import numpy as np

from .detector import MangoDetector
from .types import CameraSource, DetectionResult, VisionConfig


class VisionPipeline:
    """Runs periodic frame capture + OpenCV detection and exposes MJPEG frames."""

    def __init__(
        self,
        source: CameraSource,
        config: VisionConfig,
        small_max_mm: float = 95.0,
        med_max_mm: float = 115.0,
    ) -> None:
        self.source = source
        self.config = config
        self._detector = MangoDetector(config)

        self._lock = threading.Lock()
        self._source_lock = threading.Lock()
        self._small_max_mm = float(small_max_mm)
        self._med_max_mm = float(med_max_mm)
        self._conveyor_running = False

        self._latest_frame: np.ndarray | None = None
        self._latest_jpeg: bytes | None = None
        self._latest_detection: DetectionResult | None = None

        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        """Start background vision capture and detection thread."""
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()
        self.step_once()
        self._thread = threading.Thread(target=self._run_loop, name="vision-loop", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        """Stop background vision thread and release source."""
        self._stop_event.set()
        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None
        with self._source_lock:
            self.source.close()

    def set_thresholds(self, small_max_mm: float, med_max_mm: float) -> None:
        """Update classification thresholds used on subsequent detections."""
        with self._lock:
            self._small_max_mm = float(small_max_mm)
            self._med_max_mm = float(med_max_mm)

    def set_conveyor_running(self, running: bool) -> None:
        """Synchronize synthetic conveyor motion with arm driver state."""
        flag = bool(running)
        with self._source_lock:
            self._conveyor_running = flag
            self.source.set_conveyor_running(flag)

    def set_source(self, new_source: CameraSource, source_spec: str) -> None:
        """Atomically replace the active CameraSource, release the old one, and refresh."""
        with self._source_lock:
            old_source = self.source
            new_source.set_conveyor_running(self._conveyor_running)
            self.source = new_source
            with self._lock:
                self.config.camera_source = source_spec
            old_source.close()
        self.step_once()

    def get_source_info(self) -> dict[str, object]:
        """Return active camera source metadata for status/SSE payloads."""
        with self._source_lock:
            kind = getattr(self.source, "source_kind", "synthetic")
        with self._lock:
            return {
                "source": self.config.camera_source,
                "kind": kind,
                "pxPerMm": round(float(self.config.px_per_mm), 3),
                "width": int(self.config.frame_width),
                "height": int(self.config.frame_height),
            }

    def consume_active_mango(self) -> None:
        """Remove active mango when picked and immediately refresh frame/detection."""
        with self._source_lock:
            self.source.consume_active_mango()
        self.step_once()

    def step_once(self) -> DetectionResult | None:
        """Capture one frame, run OpenCV detection, encode JPEG, and cache results."""
        with self._source_lock:
            frame = self.source.read_frame()
        with self._lock:
            small_max = self._small_max_mm
            med_max = self._med_max_mm
        det = self._detector.detect(frame, small_max_mm=small_max, med_max_mm=med_max)
        ok, encoded = cv2.imencode(".jpg", frame, [int(cv2.IMWRITE_JPEG_QUALITY), 85])
        jpeg_bytes = encoded.tobytes() if ok else None
        with self._lock:
            self._latest_frame = frame
            self._latest_detection = det
            if jpeg_bytes is not None:
                self._latest_jpeg = jpeg_bytes
        return det

    def _run_loop(self) -> None:
        interval = 1.0 / max(1, int(self.config.fps))
        while not self._stop_event.is_set():
            started = time.monotonic()
            try:
                self.step_once()
            except Exception:
                pass
            elapsed = time.monotonic() - started
            remaining = interval - elapsed
            if remaining > 0:
                self._stop_event.wait(timeout=remaining)

    def get_latest_detection(self) -> DetectionResult | None:
        with self._lock:
            return self._latest_detection

    def get_latest_jpeg(self) -> bytes:
        with self._lock:
            jpeg = self._latest_jpeg
        if jpeg is None:
            self.step_once()
            with self._lock:
                jpeg = self._latest_jpeg
        return jpeg or b""

    def calibrate(self, known_length_mm: float = 100.0) -> float:
        """Calibrate px_per_mm against a known-length reference object in the ROI."""
        known = float(known_length_mm)
        if known <= 0:
            raise ValueError("Calibration reference length must be positive.")
        with self._source_lock:
            cal_frame = self.source.render_calibration_frame(known_length_mm=known)
        major_px = self._detector.measure_major_px(cal_frame)
        if major_px is None or major_px <= 0:
            raise ValueError("Calibration target was not detected inside the pickup ROI.")
        new_px_per_mm = round(major_px / known, 3)
        with self._lock:
            self.config.px_per_mm = new_px_per_mm
        self.step_once()
        return new_px_per_mm

    def mjpeg_frames(self, max_frames: int | None = None) -> Iterator[bytes]:
        """Yield multipart MJPEG chunks for /api/video_feed."""
        interval = 1.0 / max(1, int(self.config.fps))
        sent = 0
        while not self._stop_event.is_set():
            frame_bytes = self.get_latest_jpeg()
            if frame_bytes:
                yield (
                    b"--frame\r\n"
                    b"Content-Type: image/jpeg\r\n"
                    + f"Content-Length: {len(frame_bytes)}\r\n\r\n".encode("ascii")
                    + frame_bytes
                    + b"\r\n"
                )
                sent += 1
                if max_frames is not None and sent >= max_frames:
                    break
            time.sleep(interval)
