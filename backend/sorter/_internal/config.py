"""Typed configuration loader for config/sorter_config.json."""

from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path

from backend.dobot_bridge import ArmPose, WorkspaceBounds
from backend.vision import RoiSpec, VisionConfig


@dataclass
class SorterConfig:
    """Complete runtime configuration for arm limits, bins, thresholds, and vision."""

    arm_model: str
    home_pose: ArmPose
    workspace_bounds: WorkspaceBounds
    safe_z: float
    pick_z: float
    drop_z: float
    bins: dict[str, ArmPose]
    small_max_mm: float
    med_max_mm: float
    vision: VisionConfig


def _pose_from_dict(raw: dict[str, object]) -> ArmPose:
    return ArmPose(
        x=float(raw["x"]),
        y=float(raw["y"]),
        z=float(raw["z"]),
        r=float(raw.get("r", 0.0)),
    )


def load_config(path: str | Path | None = None) -> SorterConfig:
    """Load sorter configuration from JSON, defaulting to config/sorter_config.json."""
    target = (
        Path(path)
        if path is not None
        else Path(__file__).resolve().parents[2] / "config" / "sorter_config.json"
    )
    raw = json.loads(target.read_text(encoding="utf-8"))

    wb = raw["workspace_bounds"]
    bounds = WorkspaceBounds(
        x_min=float(wb["x_min"]),
        x_max=float(wb["x_max"]),
        y_min=float(wb["y_min"]),
        y_max=float(wb["y_max"]),
        z_min=float(wb["z_min"]),
        z_max=float(wb["z_max"]),
        r_min=float(wb.get("r_min", -90.0)),
        r_max=float(wb.get("r_max", 90.0)),
    )

    home_pose = _pose_from_dict(raw["home_pose"])
    bounds.validate(home_pose)

    bins: dict[str, ArmPose] = {}
    for key in ("small", "medium", "large"):
        pose = _pose_from_dict(raw["bins"][key])
        bounds.validate(pose)
        bins[key] = pose

    thresholds = raw["thresholds"]
    small_max = float(thresholds["small_max_mm"])
    med_max = float(thresholds["med_max_mm"])
    if small_max <= 0 or small_max >= med_max:
        raise ValueError("Invalid thresholds in config: require 0 < small_max_mm < med_max_mm.")

    v = raw["vision"]
    roi_raw = v["roi"]
    vision_cfg = VisionConfig(
        camera_source=str(v.get("camera_source", "synthetic")),
        frame_width=int(v.get("frame_width", 800)),
        frame_height=int(v.get("frame_height", 450)),
        fps=int(v.get("fps", 15)),
        roi=RoiSpec(
            x=float(roi_raw["x"]),
            y=float(roi_raw["y"]),
            w=float(roi_raw["w"]),
            h=float(roi_raw["h"]),
        ),
        px_per_mm=float(v.get("px_per_mm", 1.35)),
        pickup_world_x_range=(
            float(v["pickup_world_x_range"][0]),
            float(v["pickup_world_x_range"][1]),
        ),
        pickup_world_y_range=(
            float(v["pickup_world_y_range"][0]),
            float(v["pickup_world_y_range"][1]),
        ),
        stable_frames_required=max(1, int(v.get("stable_frames_required", 3))),
    )

    return SorterConfig(
        arm_model=str(raw.get("arm_model", "magician_lite")),
        home_pose=home_pose,
        workspace_bounds=bounds,
        safe_z=float(raw["safe_z"]),
        pick_z=float(raw["pick_z"]),
        drop_z=float(raw["drop_z"]),
        bins=bins,
        small_max_mm=small_max,
        med_max_mm=med_max,
        vision=vision_cfg,
    )
