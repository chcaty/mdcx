import asyncio
import os
import re
import time
import traceback
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

import aiofiles
import aiofiles.os

from ..config.enums import NoEscape
from ..config.extend import need_clean
from ..config.models import CleanAction, Config
from ..models.enums import FileMode
from ..models.flags import _Flags
from ..models.log_buffer import LogBuffer
from ..runtime import current_runtime
from ..utils import get_current_time, get_used_time
from ..utils.file import delete_file_sync

if TYPE_CHECKING:
    from ..server.signals import ServerSignals
    from ..signals import Signals


@dataclass(slots=True)
class MediaScanner:
    config: Config
    flags: _Flags
    events: "Signals | ServerSignals"
    should_clean: Callable[[Path, str, str], bool]
    remove: Callable[[Path], tuple[bool, str]] = delete_file_sync

    async def check(self, file_path: Path, file_escape_size: float) -> bool:
        if await aiofiles.os.path.islink(file_path):
            file_path = file_path.resolve()
            if NoEscape.CHECK_SYMLINK not in self.config.no_escape:
                return True

        if not await aiofiles.os.path.exists(file_path):
            LogBuffer.error().write("文件不存在")
            return False
        if NoEscape.NO_SKIP_SMALL_FILE not in self.config.no_escape:
            file_size = await aiofiles.os.path.getsize(file_path) / float(1024 * 1024)
            if file_size < file_escape_size:
                LogBuffer.error().write(
                    f"文件小于 {file_escape_size} MB 被过滤!（实际大小 {round(file_size, 2)} MB）已跳过刮削！"
                )
                return False
        return True

    def _clean(self, path: Path, kind: str) -> None:
        ok, error = self.remove(path)
        self.events.show_log_text(f" 🗑 {kind}: {path} " if ok else f" 🗑 {kind} error: {error} ")

    def _candidates(self, root: Path, files: list[str], extensions: list[str]):
        for name in files:
            stem, extension = os.path.splitext(name)
            if re.search(r"^\..+", stem) or any(s in name for s in ("trailer.", "trailers.", "theme_video.")):
                continue
            path = root / name
            if CleanAction.AUTO_CLEAN in self.config.clean_enable and self.should_clean(path, name, extension):
                self._clean(path, "Clean")
                continue
            if extension.lower() not in extensions:
                continue
            # 让文件系统按链接所在目录解析相对目标，避免误删有效链接。
            if path.is_symlink() and NoEscape.CHECK_SYMLINK in self.config.no_escape and not path.exists():
                self._clean(path, "Clean dead link")
                continue
            yield path

    async def collect(self, ignore_dirs: list[Path], media_type: list[str], movie_path: Path) -> list[Path]:
        start_time = time.time()
        total = []
        skip_list = ["skip", ".skip", ".ignore"]
        not_skip_success = NoEscape.SKIP_SUCCESS_FILE not in self.config.no_escape

        self.events.show_traceback_log("🔎 遍历待刮削目录....")

        def task():
            skip = 0
            skip_repeat_softlink = 0
            for root, dirs, files in movie_path.walk(top_down=True):
                for d in dirs.copy():
                    if root / d in ignore_dirs or "behind the scenes" in d:
                        dirs.remove(d)

                if any(marker in files for marker in skip_list):
                    dirs.clear()
                    continue
                for path in self._candidates(root, files, media_type):
                    if path.is_symlink() and path.readlink() == path:
                        skip_repeat_softlink += 1
                    elif not_skip_success or path not in self.flags.success_list:
                        total.append(path)
                    else:
                        skip += 1

            found_count = len(total)
            if found_count >= 100:
                self.events.show_traceback_log(
                    f"✅ Found ({found_count})! "
                    f"Skip successfully scraped ({skip}) repeat softlink ({skip_repeat_softlink})! "
                    f"({get_used_time(start_time)}s)... Still searching, please wait... \u3000"
                )
                self.events.show_log_text(
                    f"    {get_current_time()} Found ({found_count})! "
                    f"Skip successfully scraped ({skip}) repeat softlink ({skip_repeat_softlink})! "
                    f"({get_used_time(start_time)}s)... Still searching, please wait... \u3000"
                )
            return total, skip, skip_repeat_softlink

        total, skip, skip_repeat_softlink = await asyncio.to_thread(task)

        total.sort()
        self.events.show_traceback_log(
            f"🎉 Done!!! Found ({len(total)})! "
            f"Skip successfully scraped ({skip}) repeat softlink ({skip_repeat_softlink})! "
            f"({get_used_time(start_time)}s) \u3000"
        )
        self.events.show_log_text(
            f"    Done!!! Found ({len(total)})! "
            f"Skip successfully scraped ({skip}) repeat softlink ({skip_repeat_softlink})! "
            f"({get_used_time(start_time)}s) \u3000"
        )
        return total

    async def discover(self, file_mode: FileMode, movie_path: Path, ignore_dirs: list[Path]) -> list[Path]:
        movie_list = []
        if file_mode == FileMode.Default:  # 刮削默认视频目录的文件
            if not await aiofiles.os.path.exists(movie_path):
                self.events.show_log_text("\n 🔴 Movie folder does not exist!")
            else:
                self.events.show_log_text(f" 🖥 Movie path: {movie_path}")
                self.events.show_log_text(" 🔎 Searching all videos, Please wait...")
                self.events.set_label_file_path.emit(f"正在遍历待刮削视频目录中的所有视频，请等待...\n {movie_path}")
                if NoEscape.FOLDER in self.config.no_escape or self.config.main_mode == 3 or self.config.main_mode == 4:
                    ignore_dirs = []
                try:
                    # 获取所有需要刮削的影片列表
                    movie_list = await self.collect(ignore_dirs, self.config.media_type, movie_path)
                except Exception:
                    self.events.show_traceback_log(traceback.format_exc())
                    self.events.show_log_text(traceback.format_exc())
                count_all = len(movie_list)
                self.events.show_log_text(" 📺 Find " + str(count_all) + " movies")

        return movie_list


async def movie_lists(ignore_dirs: list[Path], media_type: list[str], movie_path: Path) -> list[Path]:
    """独立工具复用当前配置扫描指定类型的文件。"""
    runtime = current_runtime()
    return await MediaScanner(runtime.config, runtime.flags, runtime.events, need_clean).collect(
        ignore_dirs, media_type, movie_path
    )
