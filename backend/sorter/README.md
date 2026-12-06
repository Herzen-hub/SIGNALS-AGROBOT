# backend/sorter

Configuration loader and thread-safe autonomous/manual mango-sorting coordinator.

## Public Interface

- `SorterConfig`: Typed configuration loaded from `config/sorter_config.json`.
- `load_config(path) -> SorterConfig`: Reads and validates sorter, bin, workspace, and vision configuration.
- `SorterController`: Coordinates `ArmDriver` and `VisionPipeline` (`get_status`, `set_auto`, `emergency_stop`, `home`, `move`, `jog`, `set_claw`, `reset_counts`, `calibrate_camera`, `set_thresholds`, `close`).

## Non-Goals

- Does not implement HTTP routes, cookies, or OpenCV frame processing directly.

## Dependencies

- `backend.dobot_bridge`, `backend.vision`, and Python standard library (`collections`, `dataclasses`, `json`, `pathlib`, `threading`, `time`).
