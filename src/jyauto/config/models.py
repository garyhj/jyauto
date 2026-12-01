"""Pydantic v2 configuration models for jyauto."""

from __future__ import annotations

import json
from enum import Enum
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field


class OperationMode(str, Enum):
    """Dual-mode execution backend selector."""

    FOREGROUND = "foreground"
    BACKGROUND = "background"
    MOCK = "mock"


class StepActionPolicy(str, Enum):
    """Transition policy when a plan step finishes, exhausts resources, or fails."""

    NEXT = "next"
    STOP = "stop"
    STOP_AND_ALERT = "stop_and_alert"
    LOOP = "loop"


class HotkeySettings(BaseModel):
    start: str = "F6"
    stop: str = "F7"
    pause_resume: str = "F8"
    stop_all: str = "Ctrl+F7"


class GlobalSettings(BaseModel):
    death_max_count: int = Field(default=10, ge=1, le=100)
    death_wait_seconds: int = Field(default=5, ge=1, le=300)
    auto_close_popup: bool = True
    popup_circuit_breaker_limit: int = Field(default=5, ge=1, le=50)
    alert_on_qiyu: bool = True
    alert_on_party_invite: bool = False
    alert_sound: bool = True
    hotkeys: HotkeySettings = Field(default_factory=HotkeySettings)


class CombatSettings(BaseModel):
    skill_rotation: list[str] = Field(default_factory=lambda: ["1", "3", "4", "2", "5", "6"])
    sit_meditate_key: str = "F1"
    mount_key: str = "F2"


class PlanStep(BaseModel):
    id: str
    task: str
    label: str = ""
    enabled: bool = True
    params: dict[str, Any] = Field(default_factory=dict)
    on_finish: StepActionPolicy = StepActionPolicy.NEXT
    on_exhausted: StepActionPolicy = StepActionPolicy.NEXT
    on_error: StepActionPolicy = StepActionPolicy.STOP_AND_ALERT

    @property
    def display_name(self) -> str:
        return self.label or self.task


class ProfileConfig(BaseModel):
    profile_name: str = "默认档案"
    window_title_pattern: str = "九阴真经"
    operation_mode: OperationMode = OperationMode.FOREGROUND
    templates_dir: str = ""
    global_settings: GlobalSettings = Field(default_factory=GlobalSettings)
    combat_settings: CombatSettings = Field(default_factory=CombatSettings)
    task_configs: dict[str, dict[str, Any]] = Field(default_factory=dict)
    plan: list[PlanStep] = Field(default_factory=list)

    @classmethod
    def load(cls, path: Path | str) -> ProfileConfig:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
        return cls.model_validate(raw)

    def save(self, path: Path | str) -> None:
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(
            self.model_dump_json(indent=2),
            encoding="utf-8",
        )
