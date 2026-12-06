"""Synthetic overhead conveyor video source for Stage 1 simulation."""

from __future__ import annotations

from dataclasses import dataclass
import threading
import time

import cv2
import numpy as np

from .types import RoiSpec


@dataclass
class _SyntheticMango:
    cx: float
    cy: float
    length_mm: float
    width_mm: float
    angle_deg: float


class SyntheticConveyorSource:
    """Generates animated 800x450 BGR conveyor frames with moving mangoes."""

    source_kind = "synthetic"

    _CYCLE_SPECS = (
        (84.0, 61.0, 10.0),
        (105.0, 76.0, -8.0),
        (126.0, 90.0, 6.0),
        (88.0, 64.0, -11.0),
        (122.0, 88.0, 9.0),
        (102.0, 74.0, -5.0),
    )

    def __init__(
        self,
        width: int = 800,
        height: int = 450,
        roi: RoiSpec = RoiSpec(x=0.30, y=0.24, w=0.40, h=0.52),
        px_per_mm: float = 1.35,
        belt_speed_px_per_s: float = 120.0,
    ) -> None:
        self.width = int(width)
        self.height = int(height)
        self.roi = roi
        self.true_px_per_mm = float(px_per_mm)
        self._belt_speed = float(belt_speed_px_per_s)

        self._lock = threading.Lock()
        self._conveyor_running = False
        self._slat_offset = 0.0
        self._last_tick = time.monotonic()
        self._cycle_index = 0
        self._mangoes: list[_SyntheticMango] = [self._spawn_mango(initial_x=self.width * 0.5)]

    def _spawn_mango(self, initial_x: float | None = None) -> _SyntheticMango:
        length_mm, width_mm, angle_deg = self._CYCLE_SPECS[
            self._cycle_index % len(self._CYCLE_SPECS)
        ]
        y_offsets = (-22.0, 0.0, 20.0, -12.0, 14.0, -4.0)
        dy = y_offsets[self._cycle_index % len(y_offsets)]
        self._cycle_index += 1
        cx = float(initial_x) if initial_x is not None else -65.0
        cy = self.height * 0.5 + dy
        return _SyntheticMango(
            cx=cx,
            cy=cy,
            length_mm=length_mm,
            width_mm=width_mm,
            angle_deg=angle_deg,
        )

    def _draw_background(self, slat_offset: float) -> np.ndarray:
        frame = np.full((self.height, self.width, 3), (27, 22, 20), dtype=np.uint8)
        belt_top = int(self.height * 0.20)
        belt_bottom = int(self.height * 0.80)
        cv2.rectangle(frame, (0, belt_top), (self.width, belt_bottom), (40, 33, 30), -1)

        spacing = 44
        start_x = int(slat_offset % spacing)
        for x in range(start_x, self.width, spacing):
            cv2.line(frame, (x, belt_top), (x, belt_bottom), (61, 50, 46), 2)

        # Draw ROI guide slightly outside the cropped ROI bounds so HSV detection inside ROI stays clean.
        rx1 = max(2, int(self.roi.x * self.width) - 2)
        ry1 = max(2, int(self.roi.y * self.height) - 2)
        rx2 = min(self.width - 2, int((self.roi.x + self.roi.w) * self.width) + 2)
        ry2 = min(self.height - 2, int((self.roi.y + self.roi.h) * self.height) + 2)
        self._draw_dashed_rect(frame, (rx1, ry1), (rx2, ry2), (36, 139, 245), thickness=2)
        cv2.putText(
            frame,
            "DOBOT PICKUP ZONE (ROI)",
            (rx1 + 4, max(16, ry1 - 8)),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.45,
            (36, 139, 245),
            1,
            cv2.LINE_AA,
        )
        return frame

    @staticmethod
    def _draw_dashed_rect(
        frame: np.ndarray,
        pt1: tuple[int, int],
        pt2: tuple[int, int],
        color: tuple[int, int, int],
        thickness: int = 2,
        dash: int = 8,
        gap: int = 6,
    ) -> None:
        x1, y1 = pt1
        x2, y2 = pt2
        for x in range(x1, x2, dash + gap):
            cv2.line(frame, (x, y1), (min(x + dash, x2), y1), color, thickness)
            cv2.line(frame, (x, y2), (min(x + dash, x2), y2), color, thickness)
        for y in range(y1, y2, dash + gap):
            cv2.line(frame, (x1, y), (x1, min(y + dash, y2)), color, thickness)
            cv2.line(frame, (x2, y), (x2, min(y + dash, y2)), color, thickness)

    def _draw_mango(self, frame: np.ndarray, mango: _SyntheticMango) -> None:
        major_half = max(4, int(round((mango.length_mm * self.true_px_per_mm) / 2.0)))
        minor_half = max(3, int(round((mango.width_mm * self.true_px_per_mm) / 2.0)))
        center = (int(round(mango.cx)), int(round(mango.cy)))

        cv2.ellipse(
            frame,
            center,
            (major_half, minor_half),
            mango.angle_deg,
            0,
            360,
            (10, 128, 226),
            -1,
            lineType=cv2.LINE_AA,
        )
        highlight_center = (center[0] - max(2, major_half // 6), center[1] - max(2, minor_half // 6))
        cv2.ellipse(
            frame,
            highlight_center,
            (max(2, int(major_half * 0.65)), max(2, int(minor_half * 0.65))),
            mango.angle_deg,
            0,
            360,
            (45, 186, 253),
            -1,
            lineType=cv2.LINE_AA,
        )

    def _advance(self, dt_s: float) -> None:
        if dt_s <= 0:
            return
        dx = self._belt_speed * min(dt_s, 0.25)
        self._slat_offset = (self._slat_offset + dx) % 44.0
        for m in self._mangoes:
            m.cx += dx
        self._mangoes = [m for m in self._mangoes if m.cx < self.width + 90]
        if not self._mangoes:
            self._mangoes.append(self._spawn_mango())

    def read_frame(self) -> np.ndarray:
        """Advance conveyor if running and render the current BGR frame."""
        with self._lock:
            now = time.monotonic()
            dt = now - self._last_tick
            self._last_tick = now
            if self._conveyor_running:
                self._advance(dt)
            frame = self._draw_background(self._slat_offset)
            for mango in self._mangoes:
                self._draw_mango(frame, mango)
            return frame

    def set_conveyor_running(self, running: bool) -> None:
        with self._lock:
            self._conveyor_running = bool(running)
            self._last_tick = time.monotonic()

    def consume_active_mango(self) -> None:
        """Remove the mango inside the pickup ROI and queue the next one."""
        with self._lock:
            roi_x1 = self.roi.x * self.width
            roi_x2 = (self.roi.x + self.roi.w) * self.width
            remaining = [m for m in self._mangoes if not (roi_x1 <= m.cx <= roi_x2)]
            if len(remaining) == len(self._mangoes) and remaining:
                remaining.pop(0)
            self._mangoes = remaining
            if not self._mangoes:
                self._mangoes.append(self._spawn_mango())

    def render_calibration_frame(self, known_length_mm: float = 100.0) -> np.ndarray:
        """Render a centered known-size mango reference inside the pickup ROI."""
        with self._lock:
            frame = self._draw_background(self._slat_offset)
            cx = (self.roi.x + self.roi.w * 0.5) * self.width
            cy = (self.roi.y + self.roi.h * 0.5) * self.height
            ref = _SyntheticMango(
                cx=cx,
                cy=cy,
                length_mm=float(known_length_mm),
                width_mm=float(known_length_mm) * 0.72,
                angle_deg=0.0,
            )
            self._draw_mango(frame, ref)
            return frame

    def render_single_mango_frame(
        self,
        length_mm: float,
        width_mm: float | None = None,
        cx_norm: float | None = None,
        cy_norm: float | None = None,
        angle_deg: float = 0.0,
    ) -> np.ndarray:
        """Render a deterministic single-mango frame for tests and inspection."""
        frame = self._draw_background(0.0)
        cx = (self.roi.x + self.roi.w * 0.5) * self.width if cx_norm is None else cx_norm * self.width
        cy = (self.roi.y + self.roi.h * 0.5) * self.height if cy_norm is None else cy_norm * self.height
        mango = _SyntheticMango(
            cx=cx,
            cy=cy,
            length_mm=float(length_mm),
            width_mm=float(length_mm * 0.72 if width_mm is None else width_mm),
            angle_deg=angle_deg,
        )
        self._draw_mango(frame, mango)
        return frame

    def close(self) -> None:
        pass
