import asyncio
import time
import traceback
from dataclasses import dataclass, field
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock
from typing import TYPE_CHECKING

import aiofiles
import aiofiles.os

from ..config.enums import NoEscape, Switch
from ..config.models import Config
from ..models.flags import _Flags
from ..runtime import current_runtime
from ..utils import get_used_time

if TYPE_CHECKING:
    from ..server.signals import ServerSignals
    from ..signals import Signals


# 只保护同一进程内 history 文件的读改写，锁内不访问任务状态。
_history_io = Lock()


def _read_paths(path: Path) -> set[Path]:
    try:
        lines = path.read_text(encoding="utf-8", errors="ignore").splitlines()
    except FileNotFoundError:
        return set()
    return {p for line in lines if line.strip() and (p := Path(line.strip())).suffix}


def _write_paths(path: Path, paths: set[Path], *, merge: bool = False) -> None:
    with _history_io:
        if merge:
            paths = _read_paths(path) | paths
        path.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(
            dir=path.parent, mode="w", encoding="utf-8", errors="ignore", delete_on_close=False
        ) as stream:
            stream.writelines(sorted(str(p) + "\n" for p in paths))
            stream.close()
            Path(stream.name).replace(path)


@dataclass(slots=True)
class ScrapeHistory:
    config: Config
    flags: _Flags
    events: "Signals | ServerSignals"
    folder: Path

    checkpoint: Path | None = None
    _added: set[Path] = field(default_factory=set, init=False)
    _flush_lock: asyncio.Lock = field(default_factory=asyncio.Lock, init=False)

    @property
    def success_path(self) -> Path:
        return self.folder / "success.txt"

    def load(self) -> None:
        """扫描前读取一次。其它批次的新记录不改变本批的跳过规则。"""
        self.flags.success_list = _read_paths(self.success_path)
        self.flags.success_save_time = time.time()
        self.events.view_success_file_settext.emit(f"查看 ({len(self.flags.success_list)})")

    def replace(self, paths: set[Path]) -> None:
        """桌面端明确编辑或清空历史列表。"""
        _write_paths(self.success_path, paths)
        self.flags.success_list = paths.copy()
        self.events.view_success_file_settext.emit(f"查看 ({len(paths)})")

    async def record(self, old_path: Path | None = None, new_path: Path | None = None) -> None:
        if old_path and NoEscape.RECORD_SUCCESS_FILE in self.config.no_escape:
            # 软硬链接时，保存原路径；否则保存新路径
            if self.config.soft_link != 0:
                self._added.add(old_path)
            elif new_path:
                self._added.add(new_path)
                if await aiofiles.os.path.islink(new_path):
                    self._added.update((old_path, new_path.resolve()))
            self.flags.success_list.update(self._added)
        if old_path and get_used_time(self.flags.success_save_time) <= 5:
            return
        async with self._flush_lock:
            if not self._added:
                return
            self.flags.success_save_time = time.time()
            pending = self._added.copy()
            try:
                await asyncio.to_thread(_write_paths, self.success_path, pending, merge=True)
            except OSError as exc:
                self.events.show_log_text(f"  Save success list Error {exc}\n {traceback.format_exc()}")
                return
            self._added.difference_update(pending)
            self.events.view_success_file_settext.emit(f"查看 ({len(self.flags.success_list)})")

    def save_remaining(self) -> None:
        if not self.flags.can_save_remain or Switch.REMAIN_TASK not in self.config.switch_on:
            return
        path = self.checkpoint or self.folder / "remain.txt"
        self.flags.can_save_remain = False
        try:
            remaining = set(self.flags.remain_list)
            if remaining or path.exists():
                _write_paths(path, remaining)
        except OSError as exc:
            self.flags.can_save_remain = True
            self.events.show_log_text(f"save remain list error: {exc}\n {traceback.format_exc()}")


def current_history() -> ScrapeHistory:
    runtime = current_runtime()
    return ScrapeHistory(runtime.config, runtime.flags, runtime.events, runtime.data_folder / "userdata")


async def save_success_list(old_path: Path | None = None, new_path: Path | None = None) -> None:
    history = current_history()
    if old_path is None:
        await asyncio.to_thread(history.replace, history.flags.success_list.copy())
    else:
        await history.record(old_path, new_path)
        await history.record()


def save_remain_list() -> None:
    current_history().save_remaining()


def get_success_list() -> None:
    current_history().load()
