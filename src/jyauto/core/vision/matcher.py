"""Unified VisionEngine supporting Unicode paths, corner-transparency masks, and optional RapidOCR."""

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


def imread_unicode(path: Path | str) -> Any:
    """Read an image via numpy.fromfile + cv2.imdecode to support Windows Unicode/Chinese paths."""
    import cv2  # type: ignore[import-untyped]
    import numpy as np  # type: ignore[import-untyped]

    file_path = Path(path)
    if not file_path.exists():
        return None
    buf = np.fromfile(str(file_path), dtype=np.uint8)
    if buf.size == 0:
        return None
    return cv2.imdecode(buf, cv2.IMREAD_COLOR)


def imwrite_unicode(path: Path | str, image: Any) -> bool:
    """Write an image safely to Windows Unicode/Chinese paths using cv2.imencode + tofile."""
    import cv2  # type: ignore[import-untyped]

    file_path = Path(path)
    file_path.parent.mkdir(parents=True, exist_ok=True)
    ext = file_path.suffix.lower() or ".png"
    ok, encoded = cv2.imencode(ext, image)
    if not ok:
        return False
    encoded.tofile(str(file_path))
    return True


def build_corner_transparency_mask(template: Any, tolerance: int = 4) -> Any | None:
    """Build a binary mask ignoring pixels matching the 4-corner background color (DM-style FindPic).

    Returns None if the 4 corners do not share a uniform background color or if the mask is degenerate.
    """
    import numpy as np  # type: ignore[import-untyped]

    if template is None or template.ndim != 3:
        return None
    h, w = template.shape[:2]
    if h < 3 or w < 3:
        return None

    corners = np.array(
        [template[0, 0], template[0, w - 1], template[h - 1, 0], template[h - 1, w - 1]],
        dtype=np.int16,
    )
    ref = corners[0]
    if np.max(np.abs(corners - ref)) > tolerance:
        return None

    diff = np.max(np.abs(template.astype(np.int16) - ref), axis=2)
    mask = np.where(diff > tolerance, 255, 0).astype(np.uint8)
    foreground_pixels = int(np.count_nonzero(mask))
    if foreground_pixels == 0 or foreground_pixels == h * w:
        return None
    return mask


class VisionEngine:
    """Perception facade combining OpenCV template matching and optional OCR."""

    def __init__(
        self,
        templates_dir: Path | str,
        roi_registry: ROIRegistry | None = None,
    ) -> None:
        self.templates_dir = Path(templates_dir)
        self.roi_registry = roi_registry or ROIRegistry()
        self._template_cache: dict[str, tuple[Any, Any | None]] = {}
        self._ocr_engine: Any = None

    def _load_template(self, relative_path: str) -> tuple[Any, Any | None]:
        if relative_path in self._template_cache:
            return self._template_cache[relative_path]

        full_path = self.templates_dir / relative_path
        img = imread_unicode(full_path)
        if img is None:
            return None, None
        mask = build_corner_transparency_mask(img)
        self._template_cache[relative_path] = (img, mask)
        return img, mask

    def clear_cache(self) -> None:
        self._template_cache.clear()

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
        use_corner_mask: bool = True,
    ) -> MatchResult | None:
        """Multi-template OR match returning the first template meeting threshold."""
        if frame is None:
            return None

        import cv2  # type: ignore[import-untyped]
        import numpy as np  # type: ignore[import-untyped]

        sub_frame, roi = self.crop(frame, roi_name)
        if sub_frame.size == 0:
            return None

        for idx, tpl_name in enumerate(template_paths):
            tpl, mask = self._load_template(tpl_name)
            if tpl is None:
                continue
            th, tw = tpl.shape[:2]
            sh, sw = sub_frame.shape[:2]
            if th > sh or tw > sw:
                continue

            if use_corner_mask and mask is not None:
                res = cv2.matchTemplate(sub_frame, tpl, cv2.TM_CCOEFF_NORMED, mask=mask)
            else:
                res = cv2.matchTemplate(sub_frame, tpl, cv2.TM_CCOEFF_NORMED)

            # Guard against NaN/Inf when masked regions have zero variance
            if not np.isfinite(res).all():
                res = np.nan_to_num(res, nan=-1.0, posinf=-1.0, neginf=-1.0)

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

    def find_all_templates(
        self,
        frame: Any,
        template_paths: list[str],
        roi_name: str = "full_screen",
        threshold: float = 0.85,
        use_corner_mask: bool = True,
        min_distance_px: int = 18,
    ) -> list[MatchResult]:
        """Multi-instance, multi-class template matcher with cross-class NMS sorted left-to-right."""
        if frame is None:
            return []

        import cv2  # type: ignore[import-untyped]
        import numpy as np  # type: ignore[import-untyped]

        sub_frame, roi = self.crop(frame, roi_name)
        if sub_frame.size == 0:
            return []

        candidates: list[MatchResult] = []
        sh, sw = sub_frame.shape[:2]

        for idx, tpl_name in enumerate(template_paths):
            tpl, mask = self._load_template(tpl_name)
            if tpl is None:
                continue
            th, tw = tpl.shape[:2]
            if th > sh or tw > sw:
                continue

            if use_corner_mask and mask is not None:
                res = cv2.matchTemplate(sub_frame, tpl, cv2.TM_CCOEFF_NORMED, mask=mask)
            else:
                res = cv2.matchTemplate(sub_frame, tpl, cv2.TM_CCOEFF_NORMED)

            if not np.isfinite(res).all():
                res = np.nan_to_num(res, nan=-1.0, posinf=-1.0, neginf=-1.0)

            ys, xs = np.where(res >= threshold)
            if ys.size == 0:
                continue

            # Keep top local peaks per template (sorted by score desc)
            scores = res[ys, xs]
            order = np.argsort(scores)[::-1]
            for k in order[:40]:
                px = int(xs[k])
                py = int(ys[k])
                abs_x = roi.x1 + px
                abs_y = roi.y1 + py
                candidates.append(
                    MatchResult(
                        matched_index=idx,
                        template_name=tpl_name,
                        score=float(scores[k]),
                        center_x=abs_x + tw // 2,
                        center_y=abs_y + th // 2,
                        bbox=(abs_x, abs_y, abs_x + tw, abs_y + th),
                    )
                )

        if not candidates:
            return []

        # Cross-class NMS by center distance (highest confidence wins)
        candidates.sort(key=lambda m: m.score, reverse=True)
        kept: list[MatchResult] = []
        min_dist_sq = min_distance_px * min_distance_px
        for cand in candidates:
            too_close = False
            for prev in kept:
                dx = cand.center_x - prev.center_x
                dy = cand.center_y - prev.center_y
                if (dx * dx + dy * dy) < min_dist_sq:
                    too_close = True
                    break
            if not too_close:
                kept.append(cand)

        kept.sort(key=lambda m: m.center_x)
        return kept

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
