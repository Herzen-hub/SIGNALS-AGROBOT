# backend/dobot_bridge

Single service layer for controlling simulated or connected Dobot Magician Lite arms with enforced workspace safety bounds.

## Public Interface

- `ArmPose`, `ArmState`, `WorkspaceBounds`: Pose, telemetry snapshot (`busy`, `active_command`), and Magician Lite XYZ/R safety limits.
- `WorkspaceError`, `BridgeDisconnectedError`, `MotionAbortedError`, `ArmBusyError`: Domain exceptions for invalid coordinates, disconnected DobotLab bridge, E-stop preemption, and overlapping manual commands.
- `ArmDriver`: Protocol implemented by `MockSimDriver`, `VersePyBridgeDriver`, and `DobotLinkRpcDriver` (`home`, `move`, `jog`, `jog_hold`, `set_speed`, `set_home_pose`, `set_claw`, `set_conveyor`, `stop`, `get_state`).
- `VersePyBridgeDriver`: Supports command long-polling (`poll_next_command`), telemetry acks (`report_state`), and out-of-band heartbeat + E-stop delivery (`record_heartbeat`).
- `create_driver(driver_name, home_pose, bounds, ws_url=...)`: Driver factory (`"mock"`, `"versepy"`, `"dobotlink"`).

## Non-Goals

- Does not implement sorting state machines, HTTP routing, or computer vision.
- Simulated drivers always report `sim=True` and never mask a disconnected bridge as connected hardware.

## Dependencies

- Python standard library (`collections`, `dataclasses`, `json`, `math`, `threading`, `time`, `typing`, `uuid`) and `websockets` (for `DobotLinkRpcDriver`).
