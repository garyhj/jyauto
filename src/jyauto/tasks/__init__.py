from .auto_qte import AutoQTETask
from .env_init import EnvInitTask
from .registry import TaskRegistry
from .stubs import IdleHangTask, LabiaoTask, ShouyeTask, TuanlianTask


def build_default_registry() -> TaskRegistry:
    registry = TaskRegistry()
    for task_cls in (
        EnvInitTask,
        AutoQTETask,
        TuanlianTask,
        ShouyeTask,
        LabiaoTask,
        IdleHangTask,
    ):
        registry.register(task_cls)
    return registry


__all__ = [
    "AutoQTETask",
    "EnvInitTask",
    "IdleHangTask",
    "LabiaoTask",
    "ShouyeTask",
    "TaskRegistry",
    "TuanlianTask",
    "build_default_registry",
]
