"""Synthetic/real camera sources, OpenCV mango size detector, and MJPEG pipeline."""

from ._internal.detector import MangoDetector
from ._internal.pipeline import VisionPipeline
from ._internal.synthetic_source import SyntheticConveyorSource
from ._internal.types import CameraSource, DetectionResult, RoiSpec, VisionConfig

__all__ = [
    "CameraSource",
    "DetectionResult",
    "MangoDetector",
    "RoiSpec",
    "SyntheticConveyorSource",
    "VisionConfig",
    "VisionPipeline",
]
