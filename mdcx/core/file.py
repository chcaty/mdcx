import os
import traceback
from pathlib import Path

import aiofiles
import aiofiles.os

from ..config.models import Config
from ..consts import IS_MAC, IS_WINDOWS
from ..models.log_buffer import LogBuffer
from ..models.types import BaseCrawlerResult, FileInfo, OtherInfo
from ..runtime import current_events
from ..utils import split_path
from ..utils.file import delete_file_async, move_file_async
from .file_info import get_file_info_v2 as get_file_info_v2


async def creat_folder(
    other: OtherInfo,
    json_data: BaseCrawlerResult,
    folder_new_path: Path,
    file_path: Path,
    file_new_path: Path,
    thumb_new_path_with_filename: Path,
    poster_new_path_with_filename: Path,
    *,
    config: Config,
) -> bool:
    """判断是否创建文件夹，目标文件是否有重复文件。file_new_path是最终路径"""

    other.dont_move_movie = False  # 不需要移动和重命名视频
    other.del_file_path = False  # 在 move movie 时需要删除自己，自己是软链接，目标是原始文件
    dont_creat_folder = False  # 不需要创建文件夹

    # 正常模式、视频模式时，软链接关，成功后不移动文件开时，这时不创建文件夹
    if config.main_mode < 3 and config.soft_link == 0 and not config.success_file_move:
        dont_creat_folder = True

    # 更新模式、读取模式，选择更新c文件时，不创建文件夹
    if config.main_mode > 2 and config.update_mode == "c":
        dont_creat_folder = True

    # 如果不需要创建文件夹，当不重命名时，直接返回
    if dont_creat_folder:
        if not config.success_file_rename:
            other.dont_move_movie = True
            return True

    # 如果不存在目标文件夹，则创建文件夹
    elif not await aiofiles.os.path.isdir(folder_new_path):
        try:
            await aiofiles.os.makedirs(folder_new_path)
            LogBuffer.log().write("\n 🍀 Folder done! (new)")
            return True
        except Exception as e:
            if not await aiofiles.os.path.exists(folder_new_path):
                LogBuffer.log().write(f"\n 🔴 创建目录失败! \n    {str(e)}")
                if len(str(folder_new_path)) > 250:
                    LogBuffer.log().write("可能是目录名过长！")
                    LogBuffer.error().write("创建文件夹失败！可能是目录名过长！")
                else:
                    LogBuffer.log().write("请检查是否有写入权限！")
                    LogBuffer.error().write("创建文件夹失败！请检查是否有写入权限！")
                return False

    try:
        fn_stat = await aiofiles.os.stat(file_new_path)
    except (OSError, ValueError):
        # 目标文件不存在
        return True

    f_stat = await aiofiles.os.stat(file_path)
    # 二者指向同一个文件
    if os.path.samestat(fn_stat, f_stat):
        other.dont_move_movie = True
        if await aiofiles.os.path.exists(thumb_new_path_with_filename):
            other.thumb_path = thumb_new_path_with_filename
        if await aiofiles.os.path.exists(poster_new_path_with_filename):
            other.poster_path = poster_new_path_with_filename
        return True
    else:
        json_data.title = "目标文件已存在，未覆盖"
        LogBuffer.error().write(
            f"元数据刮削成功，但文件整理失败：目标文件已存在。\n ❗️ 当前文件: {file_path}\n ❗️ 已存在: {file_new_path} "
        )
        return False


async def move_movie(
    other: OtherInfo, file_info: FileInfo, file_path: Path, file_new_path: Path, *, config: Config
) -> bool:
    # 明确不需要移动的，直接返回
    events = current_events()
    if other.dont_move_movie:
        LogBuffer.log().write(f"\n 🍀 Movie done! \n 🙉 [Movie] {file_path}")
        return True

    # 明确要删除自己的，删除后返回
    if other.del_file_path:
        await delete_file_async(file_path)
        LogBuffer.log().write(f"\n 🍀 Movie done! \n 🙉 [Movie] {file_new_path}")
        file_info.file_path = file_new_path
        return True

    # 软链接模式开时，先删除目标文件，再创建软链接(需考虑自身是软链接的情况)
    if config.soft_link == 1:
        raw = file_path
        # 自身是软链接时，获取真实路径
        file_path = file_path.resolve()
        # 删除目标路径存在的文件，否则会创建失败，
        await delete_file_async(file_new_path)
        try:
            await aiofiles.os.symlink(file_path, file_new_path)
            file_info.file_path = file_new_path
            LogBuffer.log().write(f"\n 🍀 创建软链接完成 \n    软链接文件: {file_new_path} \n    源文件: {file_path}")
            return True
        except Exception as e:
            if IS_WINDOWS:
                LogBuffer.log().write(
                    f"\n 🔴 创建软链接失败. 注意：Windows 平台输出目录必须是本地磁盘, 不支持挂载的 NAS 盘或网盘. 如果是本地磁盘, 请尝试以管理员身份运行！\n{str(e)}\n 🙉 [Movie] {raw}"
                )
            else:
                LogBuffer.log().write(f"\n 🔴 创建软链接失败\n{str(e)}\n 🙉 [Movie] {raw}")
            events.show_traceback_log(traceback.format_exc())
            events.show_log_text(traceback.format_exc())
            return False

    # 硬链接模式开时，创建硬链接
    elif config.soft_link == 2:
        try:
            await delete_file_async(file_new_path)
            await aiofiles.os.link(file_path, file_new_path)
            file_info.file_path = file_new_path
            LogBuffer.log().write(f"\n 🍀 硬链接! \n    HadrLink file: {file_new_path} \n    Source file: {file_path}")
            return True
        except Exception as e:
            if IS_MAC:
                LogBuffer.log().write(
                    "\n 🔴 创建硬链接失败. "
                    "注意：硬链接要求待刮削文件和输出目录必须是同盘, 不支持跨卷, 如要跨卷可以尝试软链接模式. "
                    "另外, Mac 平台非本地磁盘不支持创建硬链接, 请选择软链接模式. "
                    f"\n{str(e)}"
                )
            else:
                LogBuffer.log().write(
                    f"\n 🔴 创建硬链接失败. "
                    f"硬链接要求待刮削文件和输出目录必须是同盘, 不支持跨卷. "
                    f"如要跨卷可以尝试软链接模式.\n{str(e)} "
                )
            LogBuffer.error().write("创建硬链接失败")
            events.show_traceback_log(traceback.format_exc())
            events.show_log_text(traceback.format_exc())
            return False

    # 其他情况，就移动文件
    result, error_info = await move_file_async(file_path, file_new_path)
    if result:
        LogBuffer.log().write(f"\n 🍀 Movie done! \n 🙉 [Movie] {file_new_path}")
        if await aiofiles.os.path.islink(file_new_path):
            LogBuffer.log().write(f"\n    此文件是软链接. 源文件: {file_new_path.resolve()}")
        file_info.file_path = file_new_path
        return True
    else:
        if "are the same file" in error_info.lower():  # 大小写不同，win10 用raidrive 挂载 google drive 改名会出错
            if file_info.cd_part:
                temp_folder, temp_file = split_path(str(file_new_path))
                if temp_file not in await aiofiles.os.listdir(temp_folder):
                    await move_file_async(str(file_path), str(file_new_path) + ".MDCx.tmp")
                    await move_file_async(str(file_new_path) + ".MDCx.tmp", str(file_new_path))
            LogBuffer.log().write(f"\n 🍀 Movie done! \n 🙉 [Movie] {file_new_path}")
            file_info.file_path = file_new_path
            return True
        LogBuffer.log().write(f"\n 🔴 移动视频文件到成功文件夹失败!\n    {error_info}")
        return False
