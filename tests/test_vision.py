"""OpenCV mango size detection, edge-clip filtering, and calibration tests."""

from __future__ import annotations

from pathlib import Path

import cv2
import pytest

from backend.vision import (
    MangoDetector,
    OpenCVCameraSource,
    RoiSpec,
    SyntheticConveyorSource,
    VisionConfig,
    VisionPipeline,
    create_camera_source,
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


def _write_test_mango_video(path: Path, length_mm: float = 122.0, frames: int = 3) -> Path:
    roi = RoiSpec(x=0.30, y=0.24, w=0.40, h=0.52)
    synth = SyntheticConveyorSource(width=800, height=450, roi=roi, px_per_mm=1.35)
    frame = synth.render_single_mango_frame(length_mm=length_mm, angle_deg=0.0)
    writer = cv2.VideoWriter(
        str(path),
        cv2.VideoWriter_fourcc(*"MJPG"),
        10.0,
        (800, 450),
    )
    assert writer.isOpened()
    for _ in range(frames):
        writer.write(frame)
    writer.release()
    return path


def test_opencv_video_source_detects_mango_loops_and_calibrates(tmp_path: Path) -> None:
    video_path = _write_test_mango_video(tmp_path / "mangoes.avi", length_mm=122.0, frames=3)
    cfg = VisionConfig(px_per_mm=1.0)
    source, normalized = create_camera_source(str(video_path), cfg)
    assert isinstance(source, OpenCVCameraSource)
    assert source.source_kind == "video"
    assert normalized == str(video_path)

    pipeline = VisionPipeline(source=source, config=cfg)
    try:
        # Read more frames than video length to verify EOF looping.
        for _ in range(6):
            det = pipeline.step_once()
            assert det is not None
            assert det.label == "LARGE"

        calibrated = pipeline.calibrate(known_length_mm=122.0)
        assert abs(calibrated - 1.35) <= 0.12
    finally:
        pipeline.stop()


def test_camera_source_validation_rejects_bad_paths_and_extensions(tmp_path: Path) -> None:
    cfg = VisionConfig()
    secret_like = tmp_path / "not_a_video.txt"
    secret_like.write_text("hello", encoding="utf-8")

    with pytest.raises(ValueError):
        create_camera_source("   ", cfg)
    with pytest.raises(ValueError):
        create_camera_source(str(secret_like), cfg)
    with pytest.raises(ValueError):
        create_camera_source(str(tmp_path / "missing.mp4"), cfg)
    with pytest.raises(ValueError):
        create_camera_source("99", cfg)
