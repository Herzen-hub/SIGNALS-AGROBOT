"""Synthetic/real camera sources, OpenCV mango size detector, and MJPEG pipeline."""

from ._internal.detector import MangoDetector
from ._internal.factory import create_camera_source
from ._internal.opencv_source import OpenCVCameraSource
from ._internal.pipeline import VisionPipeline
from ._internal.synthetic_source import SyntheticConveyorSource
from ._internal.types import (
    CameraSource,
    CameraSourceError,
    DetectionResult,
    RoiSpec,
    VisionConfig,
)

__all__ = [
    "CameraSource",
    "CameraSourceError",
    "DetectionResult",
    "MangoDetector",
    "OpenCVCameraSource",
    "RoiSpec",
    "SyntheticConveyorSource",
    "VisionConfig",
    "VisionPipeline",
    "create_camera_source",
]
