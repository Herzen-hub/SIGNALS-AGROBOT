"""Typed configuration loader and atomic saver for config/sorter_config.json."""

from __future__ import annotations

from dataclasses import dataclass
import json
import os
from pathlib import Path
import uuid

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
    source_path: Path | None = None


def _default_config_path() -> Path:
    return Path(__file__).resolve().parents[3] / "config" / "sorter_config.json"


def _pose_from_dict(raw: dict[str, object]) -> ArmPose:
    return ArmPose(
        x=float(raw["x"]),
        y=float(raw["y"]),
        z=float(raw["z"]),
        r=float(raw.get("r", 0.0)),
    )


def load_config(path: str | Path | None = None) -> SorterConfig:
    """Load sorter configuration from JSON, defaulting to config/sorter_config.json."""
    target = Path(path) if path is not None else _default_config_path()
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
        radius_min=float(wb.get("radius_min", 145.0)),
        radius_max=float(wb.get("radius_max", 310.0)),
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
        source_path=target,
    )


def save_config(config: SorterConfig, path: str | Path | None = None) -> Path:
    """Persist sorter configuration atomically to JSON."""
    target = (
        Path(path)
        if path is not None
        else (config.source_path if config.source_path is not None else _default_config_path())
    )
    wb = config.workspace_bounds
    v = config.vision
    payload = {
        "arm_model": config.arm_model,
        "home_pose": config.home_pose.to_dict(),
        "workspace_bounds": {
            "x_min": wb.x_min,
            "x_max": wb.x_max,
            "y_min": wb.y_min,
            "y_max": wb.y_max,
            "z_min": wb.z_min,
            "z_max": wb.z_max,
            "r_min": wb.r_min,
            "r_max": wb.r_max,
            "radius_min": wb.radius_min,
            "radius_max": wb.radius_max,
        },
        "safe_z": config.safe_z,
        "pick_z": config.pick_z,
        "drop_z": config.drop_z,
        "bins": {
            key: config.bins[key].to_dict() for key in ("small", "medium", "large")
        },
        "thresholds": {
            "small_max_mm": config.small_max_mm,
            "med_max_mm": config.med_max_mm,
        },
        "vision": {
            "camera_source": v.camera_source,
            "frame_width": v.frame_width,
            "frame_height": v.frame_height,
            "fps": v.fps,
            "roi": {
                "x": v.roi.x,
                "y": v.roi.y,
                "w": v.roi.w,
                "h": v.roi.h,
            },
            "px_per_mm": v.px_per_mm,
            "pickup_world_x_range": [
                v.pickup_world_x_range[0],
                v.pickup_world_x_range[1],
            ],
            "pickup_world_y_range": [
                v.pickup_world_y_range[0],
                v.pickup_world_y_range[1],
            ],
            "stable_frames_required": v.stable_frames_required,
        },
    }
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.parent / f".{target.name}.{uuid.uuid4().hex[:8]}.tmp"
    tmp.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, target)
    return target
