import os
import time
import traceback
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

import aiofiles
import aiofiles.os

from ..config.enums import NoEscape, Switch
from ..config.manager import manager
from ..config.models import Config
from ..config.resources import resources
from ..models.flags import Flags, _Flags
from ..signals import signal
from ..utils import executor, get_used_time

if TYPE_CHECKING:
    from ..server.signals import ServerSignals
    from ..signals import Signals


@dataclass(slots=True)
class ScrapeHistory:
    config: Config
    flags: _Flags
    events: "Signals | ServerSignals"
    folder: Path

    async def record(self, old_path: Path | None = None, new_path: Path | None = None) -> None:
        if old_path and NoEscape.RECORD_SUCCESS_FILE in self.config.no_escape:
            # 软硬链接时，保存原路径；否则保存新路径
            if self.config.soft_link != 0:
                self.flags.success_list.add(old_path)
            elif new_path:
                self.flags.success_list.add(new_path)
                if await aiofiles.os.path.islink(new_path):
                    self.flags.success_list.add(old_path)
                    self.flags.success_list.add(new_path.resolve())
        if get_used_time(self.flags.success_save_time) > 5 or not old_path:
            self.flags.success_save_time = time.time()
            try:
                async with aiofiles.open((self.folder / "success.txt"), "w", encoding="utf-8", errors="ignore") as f:
                    await f.writelines(sorted(str(p) + "\n" for p in self.flags.success_list))
            except Exception as e:
                self.events.show_log_text(f"  Save success list Error {str(e)}\n {traceback.format_exc()}")
            self.events.view_success_file_settext.emit(f"查看 ({len(self.flags.success_list)})")

    def save_remaining(self) -> None:
        """This function is intended to be sync."""
        if self.flags.can_save_remain and Switch.REMAIN_TASK in self.config.switch_on:
            try:
                with open((self.folder / "remain.txt"), "w", encoding="utf-8", errors="ignore") as f:
                    f.writelines(sorted(str(p) + "\n" for p in self.flags.remain_list))
                    self.flags.can_save_remain = False
            except Exception as e:
                self.events.show_log_text(f"save remain list error: {str(e)}\n {traceback.format_exc()}")

    def load(self) -> None:
        """This function is intended to be sync"""
        self.flags.success_save_time = time.time()
        if os.path.isfile(self.folder / "success.txt"):
            with open((self.folder / "success.txt"), encoding="utf-8", errors="ignore") as f:
                paths = f.readlines()
                self.flags.success_list = {p for path in paths if path.strip() and (p := Path(path.strip())).suffix}
                executor.run(self.record())
        self.events.view_success_file_settext.emit(f"查看 ({len(self.flags.success_list)})")


def current_history() -> ScrapeHistory:
    return ScrapeHistory(manager.config, Flags, signal, resources.u("."))


async def save_success_list(old_path: Path | None = None, new_path: Path | None = None) -> None:
    await current_history().record(old_path, new_path)


def save_remain_list() -> None:
    current_history().save_remaining()


def get_success_list() -> None:
    current_history().load()
