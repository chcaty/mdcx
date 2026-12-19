"""一个批次只控制自己的根任务。调用方可以位于 GUI 线程。"""

import asyncio
from threading import Lock
from uuid import uuid4


class BatchControl:
    def __init__(self) -> None:
        self.id = uuid4().hex
        self._lock = Lock()
        self._owner: asyncio.Task | None = None
        self._gate = asyncio.Event()
        self._paused = False
        self._cancelled = False
        self._finished = False

    def attach(self) -> None:
        task = asyncio.current_task()
        if task is None:
            raise RuntimeError("批次需要在异步任务中运行")
        with self._lock:
            if self._owner is not None or self._finished:
                raise RuntimeError("每个批次只能执行一次")
            self._owner = task

    def detach(self) -> None:
        # 进入资源释放阶段后，迟到的停止请求不能取消清理或外层任务。
        with self._lock:
            self._owner = None
            self._finished = True

    def pause(self) -> None:
        """暂停后续文件的调度，已开始的文件可以完成写入。"""
        with self._lock:
            if not self._finished and not self._cancelled:
                self._paused = True

    def resume(self) -> None:
        with self._lock:
            self._paused = False
            if self._owner is not None:
                self._owner.get_loop().call_soon_threadsafe(self._gate.set)

    def cancel(self) -> None:
        with self._lock:
            if self._cancelled or self._finished:
                return
            self._cancelled = True
            if self._owner is not None:
                self._owner.get_loop().call_soon_threadsafe(self._cancel_owner)

    def _cancel_owner(self) -> None:
        with self._lock:
            if self._owner is not None:
                self._owner.cancel()

    async def checkpoint(self) -> None:
        while True:
            with self._lock:
                if self._cancelled:
                    raise asyncio.CancelledError
                if not self._paused:
                    return
                self._gate.clear()
            await self._gate.wait()
