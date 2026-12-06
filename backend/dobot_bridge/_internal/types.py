"""Shared arm types, safety bounds, and ArmDriver protocol."""

from __future__ import annotations

from dataclasses import dataclass
import math
import threading
from typing import Protocol


class WorkspaceError(ValueError):
    """Raised when a target pose violates configured arm safety limits."""


class BridgeDisconnectedError(RuntimeError):
    """Raised when a bridge-backed driver has no active DobotLab/DobotLink connection."""


class MotionAbortedError(RuntimeError):
    """Raised when an in-flight motion is interrupted by an emergency stop."""


class ArmBusyError(RuntimeError):
    """Raised when a manual command arrives while another command is already executing."""


@dataclass(frozen=True)
class ArmPose:
    """Cartesian pose + end-effector rotation in millimeters and degrees."""

    x: float
    y: float
    z: float
    r: float = 0.0

    def to_dict(self) -> dict[str, float]:
        """Serialize pose rounded for UI telemetry."""
        return {
            "x": round(float(self.x), 2),
            "y": round(float(self.y), 2),
            "z": round(float(self.z), 2),
            "r": round(float(self.r), 2),
        }


@dataclass(frozen=True)
class WorkspaceBounds:
    """Inclusive Cartesian, radial-reach, and rotation limits for Dobot Magician Lite."""

    x_min: float
    x_max: float
    y_min: float
    y_max: float
    z_min: float
    z_max: float
    r_min: float = -135.0
    r_max: float = 135.0
    radius_min: float = 145.0
    radius_max: float = 310.0

    def to_dict(self) -> dict[str, float]:
        """Serialize bounds for UI workspace rendering and client validation."""
        return {
            "xMin": self.x_min,
            "xMax": self.x_max,
            "yMin": self.y_min,
            "yMax": self.y_max,
            "zMin": self.z_min,
            "zMax": self.z_max,
            "rMin": self.r_min,
            "rMax": self.r_max,
            "radiusMin": self.radius_min,
            "radiusMax": self.radius_max,
        }

    def validate(self, pose: ArmPose) -> None:
        """Validate pose finiteness, Cartesian box, radial reach ring, and rotation bounds."""
        for axis, val in (("x", pose.x), ("y", pose.y), ("z", pose.z), ("r", pose.r)):
            if not math.isfinite(val):
                raise WorkspaceError(f"Coordinate {axis} must be a finite number.")
        if not (self.x_min <= pose.x <= self.x_max):
            raise WorkspaceError(
                f"X={pose.x:.1f}mm is outside workspace bounds [{self.x_min}, {self.x_max}]."
            )
        if not (self.y_min <= pose.y <= self.y_max):
            raise WorkspaceError(
                f"Y={pose.y:.1f}mm is outside workspace bounds [{self.y_min}, {self.y_max}]."
            )
        if not (self.z_min <= pose.z <= self.z_max):
            raise WorkspaceError(
                f"Z={pose.z:.1f}mm is outside workspace bounds [{self.z_min}, {self.z_max}]."
            )
        if not (self.r_min <= pose.r <= self.r_max):
            raise WorkspaceError(
                f"R={pose.r:.1f}deg is outside workspace bounds [{self.r_min}, {self.r_max}]."
            )
        radius = math.hypot(pose.x, pose.y)
        if radius < self.radius_min:
            raise WorkspaceError(
                f"Radial reach {radius:.1f}mm is inside inner joint limit ({self.radius_min:.0f}mm)."
            )
        if radius > self.radius_max:
            raise WorkspaceError(
                f"Radial reach {radius:.1f}mm exceeds outer arm reach ({self.radius_max:.0f}mm)."
            )

    def axis_block_reason(self, pose: ArmPose, axis: str) -> str | None:
        """Return a human-readable reason if jogging further along `axis` would exceed limits."""
        if axis.startswith("j"):
            return None
        if axis == "x+" and pose.x >= self.x_max:
            return f"X is already at upper workspace bound ({self.x_max:.0f}mm)."
        if axis == "x-" and pose.x <= self.x_min:
            return f"X is already at lower workspace bound ({self.x_min:.0f}mm)."
        if axis == "y+" and pose.y >= self.y_max:
            return f"Y is already at upper workspace bound ({self.y_max:.0f}mm)."
        if axis == "y-" and pose.y <= self.y_min:
            return f"Y is already at lower workspace bound ({self.y_min:.0f}mm)."
        if axis == "z+" and pose.z >= self.z_max:
            return f"Z is already at upper workspace bound ({self.z_max:.0f}mm)."
        if axis == "z-" and pose.z <= self.z_min:
            return f"Z is already at lower workspace bound ({self.z_min:.0f}mm)."
        if axis == "r+" and pose.r >= self.r_max:
            return f"R is already at upper rotation bound ({self.r_max:.0f}deg)."
        if axis == "r-" and pose.r <= self.r_min:
            return f"R is already at lower rotation bound ({self.r_min:.0f}deg)."

        radius = math.hypot(pose.x, pose.y)
        dr = 0.0
        if axis == "x+":
            dr = pose.x
        elif axis == "x-":
            dr = -pose.x
        elif axis == "y+":
            dr = pose.y
        elif axis == "y-":
            dr = -pose.y

        if radius >= self.radius_max and dr > 0:
            return f"Radial reach {radius:.1f}mm is at outer arm limit ({self.radius_max:.0f}mm)."
        if radius <= self.radius_min and dr < 0:
            return f"Radial reach {radius:.1f}mm is at inner joint limit ({self.radius_min:.0f}mm)."
        return None


@dataclass(frozen=True)
class ArmState:
    """Current arm pose, peripheral status, and simulation/bridge metadata."""

    pose: ArmPose
    claw_closed: bool
    conveyor_running: bool
    sim: bool
    bridge_connected: bool
    driver_name: str
    busy: bool = False
    active_command: str | None = None
    speed_ratio: int = 100
    joints: tuple[float, float, float, float] | None = None


class ArmDriver(Protocol):
    """Unified interface for simulated and live Dobot drivers."""

    def set_home_pose(self, pose: ArmPose) -> None: ...

    def set_speed(self, speed_ratio: int) -> None: ...

    def home(self, abort_event: threading.Event) -> None: ...

    def move(
        self,
        x: float,
        y: float,
        z: float,
        r: float | None,
        abort_event: threading.Event,
    ) -> None: ...

    def jog(
        self,
        dx: float,
        dy: float,
        dz: float,
        abort_event: threading.Event,
    ) -> None: ...

    def jog_hold(self, axis: str, is_joint: bool = False) -> None: ...

    def set_claw(self, closed: bool) -> None: ...

    def set_conveyor(self, running: bool) -> None: ...

    def stop(self) -> None: ...

    def get_state(self) -> ArmState: ...

    def close(self) -> None: ...
