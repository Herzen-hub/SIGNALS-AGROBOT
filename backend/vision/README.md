# backend/vision

Camera source abstraction, OpenCV mango size/pose detection, calibration, and MJPEG streaming.

## Public Interface

- `RoiSpec`, `VisionConfig`, `DetectionResult`, `CameraSource`: Data structures and camera source protocol.
- `SyntheticConveyorSource`: Renders animated `800x450` conveyor frames with moving mangoes and pauses/consumes mangoes in sync with the sorter.
- `MangoDetector`: Runs HSV segmentation, contour filtering (ignoring edge-clipped objects), `minAreaRect` major/minor axis measurement, classification, and pixel-to-Dobot mapping.
- `VisionPipeline`: Background frame/detection loop, `calibrate()`, and MJPEG generator for `/api/video_feed`.

## Non-Goals

- Does not control robotic arm hardware or own sorting state machines.

## Dependencies

- `numpy`, `opencv-python-headless`, and Python standard library (`dataclasses`, `threading`, `time`, `typing`).
