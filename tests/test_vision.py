"""OpenCV mango size detection, edge-clip filtering, and calibration tests."""

from __future__ import annotations

import pytest

from backend.vision import (
    MangoDetector,
    RoiSpec,
    SyntheticConveyorSource,
    VisionConfig,
    VisionPipeline,
)


def _make_vision(px_per_mm: float = 1.35):
    roi = RoiSpec(x=0.30, y=0.24, w=0.40, h=0.52)
    cfg = VisionConfig(px_per_mm=px_per_mm, roi=roi)
    source = SyntheticConveyorSource(width=800, height=450, roi=roi, px_per_mm=1.35)
    detector = MangoDetector(cfg)
    return cfg, source, detector


@pytest.mark.parametrize(
    ("length_mm", "expected_label"),
    [
        (84.0, "SMALL"),
        (105.0, "MEDIUM"),
        (126.0, "LARGE"),
    ],
)
def test_detector_classifies_mango_sizes(length_mm: float, expected_label: str) -> None:
    _, source, detector = _make_vision()
    frame = source.render_single_mango_frame(length_mm=length_mm, angle_deg=8.0)
    det = detector.detect(frame, small_max_mm=95.0, med_max_mm=115.0)
    assert det is not None
    assert det.label == expected_label
    assert abs(det.length_mm - length_mm) <= 3.5
    assert 82.0 <= det.confidence <= 99.5
    assert 0.0 < det.box["x"] < 1.0
    assert 0.0 < det.box["y"] < 1.0


def test_detector_ignores_edge_clipped_partial_mango() -> None:
    _, source, detector = _make_vision()
    # Center near left ROI boundary (roi.x = 0.30) so contour touches edge margin.
    clipped = source.render_single_mango_frame(length_mm=126.0, cx_norm=0.31)
    assert detector.detect(clipped, small_max_mm=95.0, med_max_mm=115.0) is None


def test_detector_respects_updated_thresholds() -> None:
    _, source, detector = _make_vision()
    frame = source.render_single_mango_frame(length_mm=105.0)
    det = detector.detect(frame, small_max_mm=110.0, med_max_mm=130.0)
    assert det is not None
    assert det.label == "SMALL"


def test_calibration_recovers_true_px_per_mm() -> None:
    cfg, source, _ = _make_vision(px_per_mm=0.90)
    pipeline = VisionPipeline(source=source, config=cfg)
    calibrated = pipeline.calibrate(known_length_mm=100.0)
    assert abs(calibrated - 1.35) <= 0.05
    assert abs(cfg.px_per_mm - 1.35) <= 0.05
