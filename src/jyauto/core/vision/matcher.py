"""Unified VisionEngine supporting multi-template OR matching and optional RapidOCR."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .roi import PixelROI, ROIRegistry


@dataclass(frozen=True, slots=True)
class MatchResult:
    """Result of a template match in full client-area coordinates."""

    matched_index: int
    template_name: str
    score: float
    center_x: int
    center_y: int
    bbox: tuple[int, int, int, int]


class VisionEngine:
    """Perception facade combining OpenCV template matching and optional OCR."""

    def __init__(
        self,
        templates_dir: Path | str,
        roi_registry: ROIRegistry | None = None,
    ) -> None:
        self.templates_dir = Path(templates_dir)
        self.roi_registry = roi_registry or ROIRegistry()
        self._template_cache: dict[str, Any] = {}
        self._ocr_engine: Any = None

    def _load_template(self, relative_path: str) -> Any:
        if relative_path in self._template_cache:
            return self._template_cache[relative_path]

        import cv2  # type: ignore[import-untyped]

        full_path = self.templates_dir / relative_path
        if not full_path.exists():
            return None
        img = cv2.imread(str(full_path), cv2.IMREAD_COLOR)
        if img is not None:
            self._template_cache[relative_path] = img
        return img

    def crop(self, frame: Any, roi_name: str = "full_screen") -> tuple[Any, PixelROI]:
        height, width = frame.shape[:2]
        roi = self.roi_registry.resolve(roi_name, width, height)
        return frame[roi.y1 : roi.y2, roi.x1 : roi.x2], roi

    def find_any_template(
        self,
        frame: Any,
        template_paths: list[str],
        roi_name: str = "full_screen",
        threshold: float = 0.85,
    ) -> MatchResult | None:
        """Multi-template OR match returning the first template meeting threshold."""
        if frame is None:
            return None

        import cv2  # type: ignore[import-untyped]

        sub_frame, roi = self.crop(frame, roi_name)
        if sub_frame.size == 0:
            return None

        for idx, tpl_name in enumerate(template_paths):
            tpl = self._load_template(tpl_name)
            if tpl is None:
                continue
            th, tw = tpl.shape[:2]
            sh, sw = sub_frame.shape[:2]
            if th > sh or tw > sw:
                continue
            res = cv2.matchTemplate(sub_frame, tpl, cv2.TM_CCOEFF_NORMED)
            _, max_val, _, max_loc = cv2.minMaxLoc(res)
            if float(max_val) >= threshold:
                abs_x = roi.x1 + int(max_loc[0])
                abs_y = roi.y1 + int(max_loc[1])
                return MatchResult(
                    matched_index=idx,
                    template_name=tpl_name,
                    score=float(max_val),
                    center_x=abs_x + tw // 2,
                    center_y=abs_y + th // 2,
                    bbox=(abs_x, abs_y, abs_x + tw, abs_y + th),
                )
        return None

    def read_text(self, frame: Any, roi_name: str = "full_screen") -> list[str]:
        """Optional RapidOCR text reader over a cropped ROI."""
        if frame is None:
            return []
        if self._ocr_engine is None:
            from rapidocr_onnxruntime import RapidOCR  # type: ignore[import-untyped]

            self._ocr_engine = RapidOCR()
        sub_frame, _ = self.crop(frame, roi_name)
        result, _ = self._ocr_engine(sub_frame)
        if not result:
            return []
        return [str(item[1]).strip() for item in result if len(item) >= 2]
