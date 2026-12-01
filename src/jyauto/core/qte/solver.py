"""Reusable QTE sequence detection and dispatch engine shared by AutoQTE, Tuanlian, and Shouye."""

from __future__ import annotations

import random
import statistics
import time
from dataclasses import dataclass
from typing import Any

from jyauto.core.fsm.base import TaskContext
from jyauto.core.vision.matcher import MatchResult

KEY_SYMBOLS: dict[str, str] = {
    "up": "↑",
    "down": "↓",
    "left": "←",
    "right": "→",
    "j": "J",
    "k": "K",
    "l": "L",
}

QTE_TEMPLATE_PRESETS: dict[str, list[tuple[str, str]]] = {
    "default": [
        ("dailies/qte_up.png", "up"),
        ("dailies/qte_down.png", "down"),
        ("dailies/qte_left.png", "left"),
        ("dailies/qte_right.png", "right"),
        ("dailies/qte_j.png", "j"),
        ("dailies/qte_k.png", "k"),
        ("dailies/qte_l.png", "l"),
    ],
    "legacy_bmp": [
        ("团练-上.bmp", "up"),
        ("团练-下.bmp", "down"),
        ("团练-左.bmp", "left"),
        ("团练-右.bmp", "right"),
        ("团练-j.bmp", "j"),
        ("团练-k.bmp", "k"),
        ("团练-l.bmp", "l"),
    ],
}


@dataclass(slots=True)
class QTEConfig:
    roi_name: str = "qte_bar"
    threshold: float = 0.85
    use_corner_mask: bool = True
    min_distance_px: int = 20
    max_row_deviation_px: int = 18
    confirm_frames: int = 2
    cooldown_sec: float = 1.5
    key_hold_ms: int = 40
    key_interval_ms: int = 65
    key_jitter_ms: int = 15
    template_preset: str = "default"


class QTESolver:
    """Detects horizontal QTE key sequences, filters noise, debounces frames, and dispatches keys."""

    def __init__(self, config: QTEConfig | None = None) -> None:
        self.config = config or QTEConfig()
        self._pending_seq: tuple[str, ...] = ()
        self._pending_hits: int = 0
        self._cooldown_until: float = 0.0
        self.rounds_completed: int = 0
        self.keys_pressed: int = 0

    @property
    def template_pairs(self) -> list[tuple[str, str]]:
        return QTE_TEMPLATE_PRESETS.get(self.config.template_preset, QTE_TEMPLATE_PRESETS["default"])

    def reset(self) -> None:
        self._pending_seq = ()
        self._pending_hits = 0
        self._cooldown_until = 0.0

    def filter_row_aligned(self, matches: list[MatchResult]) -> list[MatchResult]:
        """Keep detections aligned on the main horizontal QTE bar and sort left-to-right."""
        if len(matches) <= 1:
            return sorted(matches, key=lambda m: m.center_x)

        median_y = statistics.median(m.center_y for m in matches)
        aligned = [
            m for m in matches if abs(m.center_y - median_y) <= self.config.max_row_deviation_px
        ]
        aligned.sort(key=lambda m: m.center_x)
        return aligned

    def detect_sequence(self, ctx: TaskContext, frame: Any) -> list[str]:
        """Run multi-instance template matching and return ordered key names from left to right."""
        pairs = self.template_pairs
        templates = [tpl for tpl, _ in pairs]
        matches = ctx.vision.find_all_templates(
            frame,
            templates,
            roi_name=self.config.roi_name,
            threshold=self.config.threshold,
            use_corner_mask=self.config.use_corner_mask,
            min_distance_px=self.config.min_distance_px,
        )
        if not matches:
            return []

        aligned = self.filter_row_aligned(matches)
        return [pairs[m.matched_index][1] for m in aligned]

    def format_sequence(self, keys: list[str] | tuple[str, ...]) -> str:
        return "".join(KEY_SYMBOLS.get(k, k.upper()) for k in keys)

    def dispatch_sequence(self, ctx: TaskContext, keys: list[str]) -> None:
        """Press each key in order with slight human-like timing jitter."""
        for idx, key in enumerate(keys):
            if ctx.stop_event.is_set():
                return
            ctx.hal.input.press_key(ctx.hal.window, key, hold_ms=self.config.key_hold_ms)
            self.keys_pressed += 1
            if idx < len(keys) - 1 and self.config.key_interval_ms > 0:
                jitter = random.randint(-self.config.key_jitter_ms, self.config.key_jitter_ms)
                delay_ms = max(15, self.config.key_interval_ms + jitter)
                time.sleep(delay_ms / 1000.0)

    def step(self, ctx: TaskContext, frame: Any, now: float | None = None) -> list[str] | None:
        """Process one frame. Returns the dispatched key sequence if triggered, else None."""
        ts = time.monotonic() if now is None else now
        if ts < self._cooldown_until:
            return None

        seq = self.detect_sequence(ctx, frame)
        if not seq:
            self._pending_seq = ()
            self._pending_hits = 0
            return None

        seq_tuple = tuple(seq)
        if seq_tuple == self._pending_seq:
            self._pending_hits += 1
        else:
            self._pending_seq = seq_tuple
            self._pending_hits = 1

        if self._pending_hits < max(1, self.config.confirm_frames):
            return None

        # Confirmed stable sequence -> dispatch and enter cooldown
        self.dispatch_sequence(ctx, seq)
        self.rounds_completed += 1
        self._pending_seq = ()
        self._pending_hits = 0
        self._cooldown_until = ts + self.config.cooldown_sec
        ctx.log(
            "INFO",
            f"[QTE引擎] 识别并输入序列: {self.format_sequence(seq)} "
            f"(第 {self.rounds_completed} 轮, 累计 {self.keys_pressed} 键)",
        )
        return seq
