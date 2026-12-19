import asyncio
import threading
from collections.abc import Awaitable, Callable
from warnings import deprecated
from weakref import WeakKeyDictionary


class LogBuffer:
    # 任务结束后即使调用方未显式清理，也不会因为 id 复用而串到下一个任务。
    all_buffers: WeakKeyDictionary[asyncio.Task | threading.Thread, dict[str, "LogBuffer"]] = WeakKeyDictionary()

    @staticmethod
    def _owner() -> asyncio.Task | threading.Thread:
        try:
            task = asyncio.current_task()
        except RuntimeError:
            task = None
        return task if task is not None else threading.current_thread()

    @staticmethod
    def _get_buffer(category: str) -> "LogBuffer":
        buffers = LogBuffer.all_buffers.setdefault(LogBuffer._owner(), {})
        if category not in buffers:
            buffers[category] = LogBuffer()
        return buffers[category]

    @staticmethod
    def child[**P, T](func: Callable[P, Awaitable[T]], *args: P.args, **kwargs: P.kwargs):
        """在创建子任务前捕获父日志，结束或取消时归并并清理。"""
        log, error = LogBuffer.log(), LogBuffer.error()

        async def run() -> T:
            try:
                return await func(*args, **kwargs)
            finally:
                log.buffer.extend(LogBuffer.log().buffer)
                error.buffer.extend(LogBuffer.error().buffer)
                LogBuffer.clear_task()

        return run()

    @staticmethod
    def clear_task():
        """清除当前任务（线程或协程）的日志缓冲区"""
        LogBuffer.all_buffers.pop(LogBuffer._owner(), None)

    @staticmethod
    def clear_thread():
        """兼容旧版 API，实际上调用 clear_task()"""
        LogBuffer.clear_task()

    @staticmethod
    def log() -> "LogBuffer":
        return LogBuffer._get_buffer("log")

    @staticmethod
    @deprecated("仅用于向后兼容")
    def info() -> "LogBuffer":
        return LogBuffer._get_buffer("info")

    @staticmethod
    def error() -> "LogBuffer":
        return LogBuffer._get_buffer("error")

    @staticmethod
    @deprecated("内容不会被任何位置使用")
    def req() -> "LogBuffer":
        return LogBuffer._get_buffer("req")

    def __init__(self):
        self.buffer = []

    def write(self, message, with_task_name=False):
        """
        写入日志消息

        Args:
            message: 日志消息
            with_task_name: 是否在日志消息前添加任务名称
        """
        if with_task_name:
            task_name = LogBuffer.get_task_name()
            message = f"[{task_name}] {message}"
        self.buffer.append(message)

    def get(self):
        return "".join(self.buffer)

    def last(self):
        if len(self.buffer) == 0:
            return ""
        return self.buffer[-1]

    def clear(self):
        self.buffer.clear()

    @staticmethod
    def get_task_name() -> str:
        """获取当前任务的名称（线程名或协程名）"""
        try:
            task = asyncio.current_task()
            if task:
                return task.get_name()
        except RuntimeError:
            pass

        return threading.current_thread().name or "unknown"
