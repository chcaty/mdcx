"""输出目录占用检查、附属文件整理、视频移动和链接。"""

from collections.abc import Callable
from contextlib import ExitStack
from dataclasses import dataclass
from pathlib import Path

import aiofiles.os

from ..base.file import (
    move_bif,
    move_other_file,
    move_torrent,
    newtdisk_creat_symlink,
)
from ..base.history import ScrapeHistory
from ..base.path_claims import PathClaims
from ..config.enums import Switch
from ..config.extend import MoviePathSetting
from ..config.models import Config
from ..models.flags import FileDoneDict, _Flags
from ..models.log_buffer import LogBuffer
from ..models.types import OtherInfo
from ..utils.file import copy_file_async, move_file_async
from .existing_files import deal_old_files
from .file import creat_folder, move_movie
from .naming import get_output_name
from .pipeline import Movie, Output


@dataclass(slots=True)
class MovieStorage:
    config: Config
    flags: _Flags
    paths_for: Callable[[Path], MoviePathSetting]
    history: ScrapeHistory
    claims: PathClaims

    def _reserve(self, path: Path, source: Path) -> bool:
        if self.config.soft_link != 0:
            return True
        owners = self.flags.file_new_path_dic.setdefault(path, [])
        owners.append(source)
        if len(owners) == 1:
            return True
        owners.sort(reverse=True)
        LogBuffer.error().write(
            "存在重复文件（指刮削后的文件路径相同！），请检查:\n    🍁 " + "\n    🍁 ".join(map(str, owners))
        )
        return False

    async def prepare(self, movie: Movie, lifetime: ExitStack) -> Output | None:
        file, data = movie.file, movie.data
        folders = self.paths_for(file.file_path)
        paths = get_output_name(file, data, folders.success_folder, file.file_ex, config=self.config)
        for target in (paths.video, paths.nfo, paths.poster, paths.thumb, paths.fanart):
            lifetime.enter_context(self.claims.hold(target))
        if not self._reserve(paths.video, file.file_path):
            return None
        other = OtherInfo.empty()
        if not await creat_folder(
            other,
            data,
            paths.folder,
            file.file_path,
            paths.video,
            paths.named_thumb,
            paths.named_poster,
            config=self.config,
        ):
            return None
        if not self.flags.file_done_dic.get(data.number):
            self.flags.file_done_dic[data.number] = FileDoneDict(
                poster=None,
                thumb=None,
                fanart=None,
                trailer=None,
                local_poster=None,
                local_thumb=None,
                local_fanart=None,
                local_trailer=None,
            )
        return Output(paths, other, file.file_path, folders.movie_path, folders.success_folder)

    async def reconcile(self, movie: Movie, out: Output) -> tuple[bool, bool]:
        paths = out.paths
        return await deal_old_files(
            movie.data.number,
            out.other,
            movie.file.folder_path,
            paths.folder,
            out.source_path,
            paths.named_thumb,
            paths.named_poster,
            paths.named_fanart,
            paths.nfo,
            paths.poster,
            paths.thumb,
            paths.fanart,
            config=self.config,
            flags=self.flags,
        )

    async def move(self, movie: Movie, out: Output, *, sort_only: bool) -> bool:
        file, paths = movie.file, out.paths
        if not sort_only:
            source, target = file.folder_path, paths.folder
            if file.has_sub:
                await move_sub(source, target, file.file_name, file.sub_list, paths.stem, config=self.config)
            await move_torrent(source, target, file.file_name, movie.number, paths.stem)
            await move_bif(source, target, file.file_name, paths.stem)
            await move_other_file(movie.data.number, source, target, file.file_name, paths.stem)
        return await move_movie(out.other, file, out.source_path, paths.video, config=self.config)

    async def record(self, source: Path, target: Path) -> None:
        await self.history.record(source, target)

    async def finish(self, movie: Movie, out: Output) -> None:
        paths, other = out.paths, out.other
        if self.config.auto_link:
            if self.config.success_file_move:
                relative = paths.folder.relative_to(out.success_root, walk_up=True)
            else:
                relative = movie.file.folder_path.relative_to(out.media_root, walk_up=True)
            copy = Switch.COPY_NETDISK_NFO in self.config.switch_on
            await newtdisk_creat_symlink(copy, paths.folder, Path(self.config.localdisk_path) / relative)
        other.poster_path, other.thumb_path, other.fanart_path = paths.poster, paths.thumb, paths.fanart
        if not await aiofiles.os.path.exists(paths.thumb) and await aiofiles.os.path.exists(paths.fanart):
            other.thumb_path = paths.fanart


async def move_sub(
    folder_old_path: Path,
    folder_new_path: Path,
    file_name: str,
    sub_list: list[str],
    naming_rule: str,
    *,
    config: Config,
) -> None:
    copy_flag = False

    # 更新模式 或 读取模式
    if config.main_mode > 2:
        if config.update_mode == "c" and not config.success_file_rename:
            return

    # 软硬链接开时，复制字幕（EMBY 显示字幕）
    elif config.soft_link > 0:
        copy_flag = True

    # 成功移动关、成功重命名关时，返回
    elif not config.success_file_move and not config.success_file_rename:
        return

    for sub in sub_list:
        sub_old_path = str(folder_old_path / (file_name + sub))
        sub_new_path = str(folder_new_path / (naming_rule + sub))
        sub_new_path_chs = str(folder_new_path / (naming_rule + ".chs" + sub))
        if config.subtitle_add_chs and ".chs" not in sub:
            sub_new_path = sub_new_path_chs
        if await aiofiles.os.path.exists(sub_old_path) and not await aiofiles.os.path.exists(sub_new_path):
            if copy_flag:
                if not await copy_file_async(sub_old_path, sub_new_path):
                    LogBuffer.log().write("\n 🔴 Sub copy failed!")
                    return
            elif not await move_file_async(sub_old_path, sub_new_path):
                LogBuffer.log().write("\n 🔴 Sub move failed!")
                return
        LogBuffer.log().write("\n 🍀 Sub done!")
