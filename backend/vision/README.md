# backend/vision

Camera source abstraction, OpenCV mango size/pose detection, calibration, and MJPEG streaming.

## Public Interface

- `RoiSpec`, `VisionConfig`, `DetectionResult`, `CameraSource`, `CameraSourceError`: Data structures, camera source protocol, and device/stream open exception.
- `SyntheticConveyorSource`: Renders animated `800x450` conveyor frames with moving mangoes and pauses/consumes mangoes in sync with the sorter.
- `OpenCVCameraSource`: Captures BGR frames from a USB webcam index (`0`..`16`), looping local video file (`.mp4`, `.avi`, `.mov`, `.mkv`, `.webm`, `.mjpg`, `.mjpeg`), or `rtsp://`/`http://` stream.
- `create_camera_source(source_spec, config)`: Instantiates `SyntheticConveyorSource` or `OpenCVCameraSource` from a string spec.
- `MangoDetector`: Runs HSV segmentation, contour filtering (ignoring edge-clipped objects), `minAreaRect` major/minor axis measurement, classification, and pixel-to-Dobot mapping.
- `VisionPipeline`: Background frame/detection loop, thread-safe `set_source()`, `get_source_info()`, `calibrate()`, and MJPEG generator for `/api/video_feed`.

## Non-Goals

- Does not control robotic arm hardware or own sorting state machines.

## Dependencies

- `numpy`, `opencv-python-headless`, and Python standard library (`dataclasses`, `threading`, `time`, `typing`).
