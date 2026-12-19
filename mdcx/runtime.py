"""为仍由工具和刮削共用的函数提供任务范围内的依赖。"""

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .config.computed import Computed
    from .config.models import Config
    from .config.resources import Resources
    from .models.flags import _Flags
    from .server.signals import ServerSignals
    from .signals import Signals


@dataclass(frozen=True, slots=True)
class BatchRuntime:
    config: "Config"
    computed: "Computed"
    data_folder: Path
    resources: "Resources"
    flags: "_Flags"
    events: "Signals | ServerSignals"

    @contextmanager
    def activate(self) -> Iterator[None]:
        """子任务和 asyncio.to_thread 继承当前绑定，异常或取消也会恢复外层绑定。"""
        token = _active.set(self)
        try:
            yield
        finally:
            _active.reset(token)


_active: ContextVar[BatchRuntime | None] = ContextVar("mdcx_batch", default=None)


def current_runtime() -> BatchRuntime:
    if (runtime := _active.get()) is not None:
        return runtime
    # 仅供未启动批次的独立工具和旧调用方。每次取当前配置，支持切换配置文件。
    from .config.manager import manager
    from .config.resources import resources
    from .models.flags import Flags
    from .signals import signal

    return BatchRuntime(manager.config, manager.computed, manager.data_folder, resources, Flags, signal)


def current_events() -> "Signals | ServerSignals":
    # 初始化资源文件时也可能需要报告错误，此时尚未完成资源装配。
    if (runtime := _active.get()) is not None:
        return runtime.events
    from .signals import signal

    return signal
