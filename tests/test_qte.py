"""Unit tests for QTESolver (row alignment, debounce, cooldown, duplicate keys) and AutoQTETask."""

from __future__ import annotations

import threading
import unittest
from pathlib import Path
from typing import Any

from jyauto.config.models import OperationMode, ProfileConfig
from jyauto.core.fsm.base import TaskContext, TaskStatus
from jyauto.core.hal.base import WindowInfo
from jyauto.core.hal.factory import create_hal
from jyauto.core.hal.mock_backend import MockCaptureBackend, MockInputBackend
from jyauto.core.qte.solver import QTEConfig, QTESolver
from jyauto.core.vision.matcher import MatchResult, VisionEngine
from jyauto.tasks.auto_qte import AutoQTETask

PROJECT_ROOT = Path(__file__).resolve().parents[1]


class _FakeVisionEngine(VisionEngine):
    """Returns scripted MatchResult lists per tick for deterministic QTE tests."""

    def __init__(self, scripted_matches: list[list[MatchResult]]) -> None:
        super().__init__(PROJECT_ROOT / "assets" / "templates")
        self._scripted = list(scripted_matches)
        self._calls = 0

    def find_all_templates(self, frame: Any, template_paths: list[str], **kwargs: Any) -> list[MatchResult]:
        if not self._scripted:
            return []
        idx = min(self._calls, len(self._scripted) - 1)
        self._calls += 1
        return self._scripted[idx]


def _mk_match(idx: int, cx: int, cy: int, score: float = 0.95) -> MatchResult:
    return MatchResult(
        matched_index=idx,
        template_name=f"tpl_{idx}",
        score=score,
        center_x=cx,
        center_y=cy,
        bbox=(cx - 15, cy - 15, cx + 15, cy + 15),
    )


class TestQTESolver(unittest.TestCase):
    def _make_ctx(self, vision: VisionEngine) -> tuple[TaskContext, MockInputBackend]:
        profile = ProfileConfig(operation_mode=OperationMode.MOCK)
        win = WindowInfo(hwnd=0, title="Mock", left=0, top=0, width=1920, height=1080)
        hal = create_hal(OperationMode.MOCK, win)
        hal.capture = MockCaptureBackend(frames=[object()])
        assert isinstance(hal.input, MockInputBackend)
        ctx = TaskContext(
            profile=profile,
            hal=hal,
            vision=vision,
            stop_event=threading.Event(),
            pause_event=threading.Event(),
            log=lambda _lvl, _msg: None,
            tick_interval_sec=0.0,
        )
        return ctx, hal.input

    def test_row_alignment_and_duplicate_sequence_sorting(self) -> None:
        # indices in default preset: 0=up, 1=down, 2=left, 3=right, 4=j, 5=k, 6=l
        # Scripted sequence: ↓ J ↑ ↓ ↓ J (with an out-of-row noise match at cy=50)
        frame_matches = [
            _mk_match(4, 900, 740),  # J (rightmost)
            _mk_match(1, 700, 742),  # ↓
            _mk_match(0, 780, 739),  # ↑
            _mk_match(4, 740, 741),  # J
            _mk_match(1, 820, 740),  # ↓
            _mk_match(1, 860, 743),  # ↓
            _mk_match(3, 760, 50),   # stray noise far above the QTE bar -> must be filtered out
        ]
        vision = _FakeVisionEngine([frame_matches, frame_matches])
        ctx, mock_in = self._make_ctx(vision)
        solver = QTESolver(
            QTEConfig(confirm_frames=2, cooldown_sec=1.5, key_interval_ms=0, key_jitter_ms=0)
        )

        # Frame 1: debounce pending, no keys pressed yet
        self.assertIsNone(solver.step(ctx, frame=object(), now=10.0))
        self.assertEqual(mock_in.actions, [])

        # Frame 2: confirmed -> dispatches ↓ J ↑ ↓ ↓ J in strict left-to-right order
        dispatched = solver.step(ctx, frame=object(), now=10.05)
        self.assertEqual(dispatched, ["down", "j", "up", "down", "down", "j"])
        self.assertEqual(solver.format_sequence(dispatched or []), "↓J↑↓↓J")
        self.assertEqual([k for _, (k, _) in mock_in.actions], ["down", "j", "up", "down", "down", "j"])

        # Frame 3 during cooldown (10.5 < 11.55): must NOT re-trigger
        self.assertIsNone(solver.step(ctx, frame=object(), now=10.5))
        self.assertEqual(solver.rounds_completed, 1)

    def test_single_frame_flicker_rejected(self) -> None:
        flicker = [_mk_match(3, 800, 740)]  # single-frame stray →
        vision = _FakeVisionEngine([flicker, [], flicker, []])
        ctx, mock_in = self._make_ctx(vision)
        solver = QTESolver(QTEConfig(confirm_frames=2, key_interval_ms=0))

        for t in (1.0, 1.05, 1.10, 1.15):
            self.assertIsNone(solver.step(ctx, frame=object(), now=t))
        self.assertEqual(mock_in.actions, [])

    def test_auto_qte_task_runs_to_max_rounds(self) -> None:
        round1 = [_mk_match(2, 700, 740), _mk_match(1, 750, 740), _mk_match(4, 800, 740)]  # ←↓J
        vision = _FakeVisionEngine([round1, round1])
        ctx, mock_in = self._make_ctx(vision)
        task = AutoQTETask(
            params={
                "max_rounds": 1,
                "confirm_frames": 2,
                "cooldown_sec": 0.0,
                "key_interval_ms": 0,
                "poll_interval_sec": 0.0,
            }
        )
        result = task.run(ctx)
        self.assertEqual(result.status, TaskStatus.COMPLETED)
        self.assertEqual(result.metrics["rounds_completed"], 1)
        self.assertEqual([k for _, (k, _) in mock_in.actions], ["left", "down", "j"])


if __name__ == "__main__":
    unittest.main()
