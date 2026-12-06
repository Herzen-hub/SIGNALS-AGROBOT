"""Driver factory selecting mock, versepy, or dobotlink implementation."""

from __future__ import annotations

from .dobotlink_driver import DobotLinkRpcDriver
from .mock_driver import MockSimDriver
from .types import ArmDriver, ArmPose, WorkspaceBounds
from .versepy_driver import VersePyBridgeDriver


def create_driver(
    driver_name: str,
    home_pose: ArmPose,
    bounds: WorkspaceBounds,
    ws_url: str = "ws://127.0.0.1:9090",
) -> ArmDriver:
    """Instantiate the configured ArmDriver."""
    normalized = driver_name.strip().lower()
    if normalized == "mock":
        return MockSimDriver(home_pose=home_pose, bounds=bounds)
    if normalized == "versepy":
        return VersePyBridgeDriver(home_pose=home_pose, bounds=bounds)
    if normalized == "dobotlink":
        return DobotLinkRpcDriver(home_pose=home_pose, bounds=bounds, ws_url=ws_url)
    raise ValueError(
        f"Unsupported DOBOT_DRIVER '{driver_name}'. Expected one of: mock, versepy, dobotlink."
    )
