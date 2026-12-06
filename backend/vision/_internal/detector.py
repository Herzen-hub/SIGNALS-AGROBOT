"""OpenCV HSV + contour + minAreaRect mango size detector."""

from __future__ import annotations

import cv2
import numpy as np

from .types import DetectionResult, VisionConfig


class MangoDetector:
    """Detects and measures mangoes inside the configured pickup ROI."""

    _HSV_LOW = np.array([10, 80, 80], dtype=np.uint8)
    _HSV_HIGH = np.array([40, 255, 255], dtype=np.uint8)
    _MIN_AREA_PX = 1500.0
    _EDGE_MARGIN_PX = 10

    def __init__(self, config: VisionConfig) -> None:
        self._config = config
        self._kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))

    def measure_major_px(self, frame: np.ndarray) -> float | None:
        """Return major axis length in pixels of the largest valid mango contour in ROI."""
        contour, _ = self._find_primary_contour(frame)
        if contour is None:
            return None
        (_, (w_px, h_px), _) = cv2.minAreaRect(contour)
        return float(max(w_px, h_px))

    def _find_primary_contour(
        self, frame: np.ndarray
    ) -> tuple[np.ndarray | None, tuple[int, int, int, int]]:
        frame_h, frame_w = frame.shape[:2]
        roi = self._config.roi
        rx1 = max(0, int(round(roi.x * frame_w)))
        ry1 = max(0, int(round(roi.y * frame_h)))
        rx2 = min(frame_w, int(round((roi.x + roi.w) * frame_w)))
        ry2 = min(frame_h, int(round((roi.y + roi.h) * frame_h)))
        if rx2 <= rx1 or ry2 <= ry1:
            return None, (0, 0, 1, 1)

        crop = frame[ry1:ry2, rx1:rx2]
        hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
        mask = cv2.inRange(hsv, self._HSV_LOW, self._HSV_HIGH)
        mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, self._kernel)
        mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, self._kernel)

        contours, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        roi_w = rx2 - rx1
        best_contour = None
        best_area = 0.0
        for contour in contours:
            area = cv2.contourArea(contour)
            if area < self._MIN_AREA_PX:
                continue
            bx, _, bw, _ = cv2.boundingRect(contour)
            # Ignore objects clipped by the left/right ROI edges to avoid misclassifying entering/exiting mangoes.
            if bx <= self._EDGE_MARGIN_PX or (bx + bw) >= (roi_w - self._EDGE_MARGIN_PX):
                continue
            if area > best_area:
                best_area = area
                best_contour = contour

        return best_contour, (rx1, ry1, rx2, ry2)

    def detect(
        self,
        frame: np.ndarray,
        small_max_mm: float,
        med_max_mm: float,
    ) -> DetectionResult | None:
        """Run OpenCV mango detection and map pixel coordinates into Dobot space."""
        contour, (rx1, ry1, rx2, ry2) = self._find_primary_contour(frame)
        if contour is None:
            return None

        frame_h, frame_w = frame.shape[:2]
        roi_w = max(1, rx2 - rx1)
        roi_h = max(1, ry2 - ry1)

        area = float(cv2.contourArea(contour))
        hull = cv2.convexHull(contour)
        hull_area = max(1.0, float(cv2.contourArea(hull)))
        solidity = min(1.0, area / hull_area)
        confidence = max(82.0, min(99.5, 78.0 + solidity * 21.5))

        (center_roi, (rect_w, rect_h), _) = cv2.minAreaRect(contour)
        major_px = float(max(rect_w, rect_h))
        minor_px = float(min(rect_w, rect_h))
        px_per_mm = max(0.05, float(self._config.px_per_mm))
        length_mm = major_px / px_per_mm
        width_mm = minor_px / px_per_mm

        if length_mm < small_max_mm:
            label = "SMALL"
        elif length_mm <= med_max_mm:
            label = "MEDIUM"
        else:
            label = "LARGE"

        bx, by, bw, bh = cv2.boundingRect(contour)
        norm_box = {
            "x": (rx1 + bx) / frame_w,
            "y": (ry1 + by) / frame_h,
            "w": bw / frame_w,
            "h": bh / frame_h,
        }

        u = max(0.0, min(1.0, center_roi[0] / roi_w))
        v = max(0.0, min(1.0, center_roi[1] / roi_h))
        wx0, wx1 = self._config.pickup_world_x_range
        wy0, wy1 = self._config.pickup_world_y_range
        pick_x = wx0 + u * (wx1 - wx0)
        pick_y = wy0 + v * (wy1 - wy0)

        return DetectionResult(
            label=label,
            length_mm=length_mm,
            width_mm=width_mm,
            confidence=confidence,
            pick_x=pick_x,
            pick_y=pick_y,
            box=norm_box,
        )
