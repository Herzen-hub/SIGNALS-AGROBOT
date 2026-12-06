# backend/dobot_bridge

Single service layer for controlling simulated or connected Dobot Magician Lite arms with enforced workspace safety bounds.

## Public Interface

- `ArmPose`, `ArmState`, `WorkspaceBounds`: Pose, telemetry snapshot, and Magician Lite XYZ/R safety limits.
- `WorkspaceError`, `BridgeDisconnectedError`, `MotionAbortedError`: Domain exceptions for invalid coordinates, disconnected DobotLab bridge, and E-stop preemption.
- `ArmDriver`: Protocol implemented by `MockSimDriver`, `VersePyBridgeDriver`, and `DobotLinkRpcDriver`.
- `create_driver(driver_name, home_pose, bounds, ws_url=...)`: Driver factory (`"mock"`, `"versepy"`, `"dobotlink"`).

## Non-Goals

- Does not implement sorting state machines, HTTP routing, or computer vision.
- Simulated drivers always report `sim=True` and never mask a disconnected bridge as connected hardware.

## Dependencies

- Python standard library (`collections`, `dataclasses`, `json`, `math`, `threading`, `time`, `typing`, `uuid`) and `websockets` (for `DobotLinkRpcDriver`).
