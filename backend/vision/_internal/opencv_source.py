"""OpenCV VideoCapture source for USB webcams, looping local videos, and RTSP/HTTP streams."""

from __future__ import annotations

from pathlib import Path
import threading

import cv2
import numpy as np

from .types import CameraSourceError, RoiSpec

_ALLOWED_VIDEO_EXTS = frozenset(
    {".mp4", ".avi", ".mov", ".mkv", ".webm", ".mjpg", ".mjpeg"}
)
_STREAM_PREFIXES = ("rtsp://", "rtsps://", "http://", "https://")
_MAX_WEBCAM_INDEX = 16


def parse_camera_spec(spec: str) -> tuple[str, int | str]:
    """Validate and classify a non-synthetic camera source string.

    Returns (kind, capture_target) where kind is 'webcam', 'video', or 'stream'.
    Raises ValueError for invalid format, unsupported file extension, or missing file.
    """
    cleaned = spec.strip()
    if not cleaned:
        raise ValueError("Camera source must not be empty.")

    if cleaned.isdigit():
        idx = int(cleaned)
        if idx < 0 or idx > _MAX_WEBCAM_INDEX:
            raise ValueError(
                f"Webcam index {idx} is out of supported range [0, {_MAX_WEBCAM_INDEX}]."
            )
        return "webcam", idx

    lower = cleaned.lower()
    if lower.startswith(_STREAM_PREFIXES):
        return "stream", cleaned

    candidate = Path(cleaned)
    if candidate.suffix.lower() not in _ALLOWED_VIDEO_EXTS:
        allowed = ", ".join(sorted(_ALLOWED_VIDEO_EXTS))
        raise ValueError(
            f"Unsupported camera source '{cleaned}'. Use 'synthetic', a webcam index (0..{_MAX_WEBCAM_INDEX}), "
            f"an rtsp:// or http:// stream URL, or a video file ({allowed})."
        )

    if not candidate.is_absolute() and not candidate.is_file():
        repo_candidate = Path(__file__).resolve().parents[3] / candidate
        if repo_candidate.is_file():
            candidate = repo_candidate

    if not candidate.is_file():
        raise ValueError(f"Video file not found: '{cleaned}'.")
    return "video", str(candidate.resolve())


class OpenCVCameraSource:
    """Captures BGR frames from a USB webcam, local video file, or IP camera stream."""

    def __init__(
        self,
        spec: str,
        width: int = 800,
        height: int = 450,
        roi: RoiSpec = RoiSpec(x=0.30, y=0.24, w=0.40, h=0.52),
    ) -> None:
        self.spec = spec.strip()
        self.source_kind, target = parse_camera_spec(self.spec)
        self.width = int(width)
        self.height = int(height)
        self.roi = roi

        self._lock = threading.Lock()
        self._closed = False
        self._cap = cv2.VideoCapture(target)
        if not self._cap.isOpened():
            self._cap.release()
            raise CameraSourceError(
                f"Unable to open {self.source_kind} camera source '{self.spec}'."
            )

        if self.source_kind == "webcam":
            self._cap.set(cv2.CAP_PROP_FRAME_WIDTH, float(self.width))
            self._cap.set(cv2.CAP_PROP_FRAME_HEIGHT, float(self.height))

        ok, first_frame = self._cap.read()
        if not ok or first_frame is None or first_frame.size == 0:
            self._cap.release()
            raise CameraSourceError(
                f"Opened {self.source_kind} source '{self.spec}', but failed to read an initial frame."
            )

        self._primed_frame: np.ndarray | None = first_frame
        self._last_raw_frame: np.ndarray = first_frame

    @staticmethod
    def _draw_dashed_rect(
        frame: np.ndarray,
        pt1: tuple[int, int],
        pt2: tuple[int, int],
        color: tuple[int, int, int],
        thickness: int = 2,
        dash: int = 8,
        gap: int = 6,
    ) -> None:
        x1, y1 = pt1
        x2, y2 = pt2
        for x in range(x1, x2, dash + gap):
            cv2.line(frame, (x, y1), (min(x + dash, x2), y1), color, thickness)
            cv2.line(frame, (x, y2), (min(x + dash, x2), y2), color, thickness)
        for y in range(y1, y2, dash + gap):
            cv2.line(frame, (x1, y), (x1, min(y + dash, y2)), color, thickness)
            cv2.line(frame, (x2, y), (x2, min(y + dash, y2)), color, thickness)

    def _prepare_frame(self, raw: np.ndarray) -> np.ndarray:
        if raw.shape[1] != self.width or raw.shape[0] != self.height:
            frame = cv2.resize(raw, (self.width, self.height), interpolation=cv2.INTER_AREA)
        else:
            frame = raw.copy()

        # Draw ROI guide outside the detector crop bounds so HSV segmentation stays clean.
        rx1 = max(2, int(self.roi.x * self.width) - 2)
        ry1 = max(2, int(self.roi.y * self.height) - 2)
        rx2 = min(self.width - 2, int((self.roi.x + self.roi.w) * self.width) + 2)
        ry2 = min(self.height - 2, int((self.roi.y + self.roi.h) * self.height) + 2)
        self._draw_dashed_rect(frame, (rx1, ry1), (rx2, ry2), (36, 139, 245), thickness=2)
        cv2.putText(
            frame,
            "DOBOT PICKUP ZONE (ROI)",
            (rx1 + 4, max(16, ry1 - 8)),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.45,
            (36, 139, 245),
            1,
            cv2.LINE_AA,
        )
        return frame

    def read_frame(self) -> np.ndarray:
        """Read next frame, looping local video files at EOF."""
        with self._lock:
            if self._closed:
                return self._prepare_frame(self._last_raw_frame)

            if self._primed_frame is not None:
                raw = self._primed_frame
                self._primed_frame = None
                self._last_raw_frame = raw
                return self._prepare_frame(raw)

            ok, frame = self._cap.read()
            if (not ok or frame is None) and self.source_kind == "video":
                self._cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
                ok, frame = self._cap.read()

            if ok and frame is not None and frame.size > 0:
                self._last_raw_frame = frame
                return self._prepare_frame(frame)

            return self._prepare_frame(self._last_raw_frame)

    def set_conveyor_running(self, running: bool) -> None:
        # Live cameras and recorded video feeds stream independently of conveyor state.
        pass

    def consume_active_mango(self) -> None:
        # Real frames reflect the physical scene or recorded footage directly.
        pass

    def render_calibration_frame(self, known_length_mm: float = 100.0) -> np.ndarray:
        """Return the current live frame so calibration measures a real reference in ROI."""
        del known_length_mm
        return self.read_frame()

    def close(self) -> None:
        with self._lock:
            if not self._closed:
                self._closed = True
                self._cap.release()
