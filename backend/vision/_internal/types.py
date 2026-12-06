"""Vision configuration, detection payload, and CameraSource protocol."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

import numpy as np


class CameraSourceError(RuntimeError):
    """Raised when a configured camera device, video file, or stream cannot be opened."""


@dataclass(frozen=True)
class RoiSpec:
    """Normalized [0..1] Region of Interest inside the camera frame."""

    x: float
    y: float
    w: float
    h: float


@dataclass
class VisionConfig:
    """Runtime vision parameters and pixel-to-millimeter calibration."""

    camera_source: str = "synthetic"
    frame_width: int = 800
    frame_height: int = 450
    fps: int = 15
    roi: RoiSpec = RoiSpec(x=0.30, y=0.24, w=0.40, h=0.52)
    px_per_mm: float = 1.35
    pickup_world_x_range: tuple[float, float] = (200.0, 260.0)
    pickup_world_y_range: tuple[float, float] = (-40.0, 40.0)
    stable_frames_required: int = 3


@dataclass(frozen=True)
class DetectionResult:
    """Detected mango measurements and normalized overlay box matching UI schema."""

    label: str
    length_mm: float
    width_mm: float
    confidence: float
    pick_x: float
    pick_y: float
    box: dict[str, float]

    def to_dict(self) -> dict[str, object]:
        """Serialize detection to the camelCase JSON shape expected by admin.html."""
        return {
            "label": self.label,
            "lengthMm": round(self.length_mm, 1),
            "widthMm": round(self.width_mm, 1),
            "confidence": round(self.confidence, 1),
            "pickX": round(self.pick_x, 1),
            "pickY": round(self.pick_y, 1),
            "box": {
                "x": round(self.box["x"], 4),
                "y": round(self.box["y"], 4),
                "w": round(self.box["w"], 4),
                "h": round(self.box["h"], 4),
            },
        }


class CameraSource(Protocol):
    """Pluggable frame provider (synthetic conveyor, USB webcam, video file, or IP stream)."""

    source_kind: str

    def read_frame(self) -> np.ndarray: ...

    def set_conveyor_running(self, running: bool) -> None: ...

    def consume_active_mango(self) -> None: ...

    def render_calibration_frame(self, known_length_mm: float = 100.0) -> np.ndarray: ...

    def close(self) -> None: ...
