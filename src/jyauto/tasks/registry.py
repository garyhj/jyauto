"""Task plugin registry mapping task_id to BaseTask subclasses."""

from __future__ import annotations

from typing import Any

from jyauto.core.fsm.base import BaseTask


class TaskRegistry:
    """Central registry for all available automation tasks."""

    def __init__(self) -> None:
        self._tasks: dict[str, type[BaseTask]] = {}

    def register(self, task_cls: type[BaseTask]) -> type[BaseTask]:
        self._tasks[task_cls.task_id] = task_cls
        return task_cls

    def create(self, task_id: str, params: dict[str, Any] | None = None) -> BaseTask:
        if task_id not in self._tasks:
            raise KeyError(f"Task {task_id!r} is not registered")
        return self._tasks[task_id](params=params)

    def list_tasks(self) -> list[tuple[str, str]]:
        return [(tid, cls.display_name) for tid, cls in self._tasks.items()]
