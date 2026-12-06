"""Camera source factory supporting synthetic, USB webcam, video file, and IP streams."""

from __future__ import annotations

from .opencv_source import OpenCVCameraSource
from .synthetic_source import SyntheticConveyorSource
from .types import CameraSource, VisionConfig


def create_camera_source(
    source_spec: str,
    config: VisionConfig,
) -> tuple[CameraSource, str]:
    """Instantiate the requested CameraSource and return (source, normalized_spec)."""
    cleaned = source_spec.strip()
    if not cleaned:
        raise ValueError("Camera source must not be empty.")

    if cleaned.lower() == "synthetic":
        return (
            SyntheticConveyorSource(
                width=config.frame_width,
                height=config.frame_height,
                roi=config.roi,
                px_per_mm=config.px_per_mm,
            ),
            "synthetic",
        )

    source = OpenCVCameraSource(
        spec=cleaned,
        width=config.frame_width,
        height=config.frame_height,
        roi=config.roi,
    )
    return source, cleaned
