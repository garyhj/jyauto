"""Normalized ROI registry and resolution-adaptive coordinate mapping."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True, slots=True)
class PixelROI:
    """Pixel-space bounding box [x1, y1, x2, y2]."""

    x1: int
    y1: int
    x2: int
    y2: int

    @property
    def width(self) -> int:
        return max(0, self.x2 - self.x1)

    @property
    def height(self) -> int:
        return max(0, self.y2 - self.y1)


class ROIRegistry:
    """Loads normalized [0.0..1.0] ROIs and resolves them to any client resolution."""

    def __init__(self, regions: dict[str, tuple[float, float, float, float]] | None = None) -> None:
        self._regions: dict[str, tuple[float, float, float, float]] = dict(regions or {})
        self._regions.setdefault("full_screen", (0.0, 0.0, 1.0, 1.0))

    @classmethod
    def load(cls, path: Path | str) -> ROIRegistry:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
        regions = {
            name: (float(v[0]), float(v[1]), float(v[2]), float(v[3]))
            for name, v in raw.get("regions", {}).items()
        }
        return cls(regions)

    def resolve(self, name: str, frame_width: int, frame_height: int) -> PixelROI:
        if name not in self._regions:
            raise KeyError(f"Unknown ROI name: {name!r}")
        rx1, ry1, rx2, ry2 = self._regions[name]
        x1 = max(0, min(frame_width, int(round(rx1 * frame_width))))
        y1 = max(0, min(frame_height, int(round(ry1 * frame_height))))
        x2 = max(x1, min(frame_width, int(round(rx2 * frame_width))))
        y2 = max(y1, min(frame_height, int(round(ry2 * frame_height))))
        return PixelROI(x1=x1, y1=y1, x2=x2, y2=y2)
