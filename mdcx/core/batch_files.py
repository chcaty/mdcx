"""批次中的文件扫描、识别和整理善后。"""

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import aiofiles.os

from ..base.file import (
    _clean_empty_fodlers,
    move_file_to_failed_folder,
    newtdisk_creat_symlink,
)
from ..base.history import ScrapeHistory
from ..base.media_scan import MediaScanner
from ..config.enums import Switch
from ..config.extend import MoviePathSetting
from ..config.models import Config
from ..models.enums import FileMode
from ..models.types import FileInfo
from .commands import Override, ScrapeRequest
from .file_info import get_file_info_v2


@dataclass(slots=True)
class BatchFiles:
    config: Config
    paths_for: Callable[[Path | None], MoviePathSetting]
    escape_strings: list[str]
    log: Callable[[str], None]
    scanner: MediaScanner
    history: ScrapeHistory

    async def discover(self, request: ScrapeRequest) -> tuple[Path, list[Path]]:
        paths = self.paths_for(None)
        root = paths.movie_path
        if request.mode == FileMode.Single:
            (path,) = request.paths or ()
            if not await aiofiles.os.path.isfile(path):
                self.log(" 🔴 Movie file does not exist!")
                return root, []
            self.log(f" 🖥 File path: {path}")
            self.log(" 🌐 File url: " + request.overrides[path].url)
            return root, [path]
        if request.paths is not None:
            return root, list(request.paths)
        if self.config.scrape_softlink_path:
            await newtdisk_creat_symlink(Switch.COPY_NETDISK_NFO in self.config.switch_on, root, paths.softlink_path)
            root = paths.softlink_path
        return root, await self.scanner.discover(request.mode, root, paths.ignore_dirs)

    async def identify(self, path: Path, override: Override) -> FileInfo:
        return await get_file_info_v2(path, config=self.config, escape_strings=self.escape_strings, override=override)

    async def failed(self, path: Path, original_folder: Path) -> Path:
        return await move_file_to_failed_folder(self.paths_for(path).failed_folder, path, original_folder)

    async def flush(self) -> None:
        await self.history.record()

    async def clean(self, root: Path, mode: FileMode) -> None:
        await _clean_empty_fodlers(root, mode)
