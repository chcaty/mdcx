import shutil
import traceback
from pathlib import Path

import aiofiles
import aiofiles.os

from ..config.enums import Switch
from ..config.models import Config
from ..models.flags import _Flags
from ..models.types import OtherInfo
from ..runtime import current_events
from ..utils.file import copy_file_async, delete_file_async, move_file_async


async def _reuse_image(
    target: Path,
    named: Path,
    original: Path,
    simple: Path,
    downloaded: Path | None,
    previous: Path | None,
    *,
    case_sensitive_named: bool,
    case_sensitive_others: bool,
) -> tuple[Path | None, Path | None]:
    """返回本集可直接使用的图片和分集共享的本地图片。下载阶段负责处理同目录的已下载图片。"""
    deferred = False
    try:
        deferred = bool(downloaded and await aiofiles.os.path.exists(downloaded) and downloaded.parent == target.parent)
        if not deferred and not await aiofiles.os.path.exists(target):
            for candidate in (named, original, simple):
                if candidate != target and await aiofiles.os.path.exists(candidate):
                    moved, _ = await move_file_async(candidate, target)
                    if not moved:
                        return None, previous
                    break
            else:
                if previous:
                    await copy_file_async(previous, target)
                return None, previous

        previous = target
        for candidate, sensitive in (
            (original, case_sensitive_named),
            (simple, case_sensitive_others),
            (named, case_sensitive_others),
        ):
            distinct = candidate != target if sensitive else str(candidate).lower() != str(target).lower()
            if distinct and await aiofiles.os.path.exists(candidate):
                await delete_file_async(candidate)
    except Exception:
        current_events().show_log_text(traceback.format_exc())
        return None, previous
    return None if deferred else target, previous


async def deal_old_files(
    number: str,
    info: OtherInfo,
    folder_old_path: Path,
    folder_new_path: Path,
    file_path: Path,
    thumb_new_path_with_filename: Path,
    poster_new_path_with_filename: Path,
    fanart_new_path_with_filename: Path,
    nfo_new_path: Path,
    poster_final_path: Path,
    thumb_final_path: Path,
    fanart_final_path: Path,
    *,
    config: Config,
    flags: _Flags,
) -> tuple[bool, bool]:
    """
    处理本地已存在的thumb、poster、fanart、nfo
    """
    events = current_events()
    nfo_old_path = file_path.with_suffix(".nfo")
    file_name = file_path.stem
    extrafanart_old_path = folder_old_path / "extrafanart"
    extrafanart_new_path = folder_new_path / "extrafanart"
    extrafanart_folder = config.extrafanart_folder
    extrafanart_copy_old_path = folder_old_path / extrafanart_folder
    extrafanart_copy_new_path = folder_new_path / extrafanart_folder
    trailer_name = config.trailer_simple_name
    trailer_old_folder_path = folder_old_path / "trailers"
    trailer_new_folder_path = folder_new_path / "trailers"
    trailer_old_file_path = trailer_old_folder_path / "trailer.mp4"
    trailer_new_file_path = trailer_new_folder_path / "trailer.mp4"
    trailer_old_file_path_with_filename = nfo_old_path.with_name(f"{file_name}-trailer.mp4")
    trailer_new_file_path_with_filename = nfo_new_path.with_name(f"{file_name}-trailer.mp4")
    theme_videos_old_path = folder_old_path / "backdrops"
    theme_videos_new_path = folder_new_path / "backdrops"
    extrafanart_extra_old_path = folder_old_path / "behind the scenes"
    extrafanart_extra_new_path = folder_new_path / "behind the scenes"

    # 图片旧路径转换路径
    poster_old_path_with_filename = file_path.with_name(f"{file_name}-poster.jpg")
    thumb_old_path_with_filename = file_path.with_name(f"{file_name}-thumb.jpg")
    fanart_old_path_with_filename = file_path.with_name(f"{file_name}-fanart.jpg")
    poster_old_path_no_filename = folder_old_path / "poster.jpg"
    thumb_old_path_no_filename = folder_old_path / "thumb.jpg"
    fanart_old_path_no_filename = folder_old_path / "fanart.jpg"
    file_path_list = {
        nfo_old_path,
        nfo_new_path,
        thumb_old_path_with_filename,
        thumb_old_path_no_filename,
        thumb_new_path_with_filename,
        thumb_final_path,
        poster_old_path_with_filename,
        poster_old_path_no_filename,
        poster_new_path_with_filename,
        poster_final_path,
        fanart_old_path_with_filename,
        fanart_old_path_no_filename,
        fanart_new_path_with_filename,
        fanart_final_path,
        trailer_old_file_path_with_filename,
        trailer_new_file_path_with_filename,
    }
    folder_path_list = {
        extrafanart_old_path,
        extrafanart_new_path,
        extrafanart_copy_old_path,
        extrafanart_copy_new_path,
        trailer_old_folder_path,
        trailer_new_folder_path,
        theme_videos_old_path,
        theme_videos_new_path,
        extrafanart_extra_old_path,
        extrafanart_extra_new_path,
    }

    # 视频模式进行清理
    main_mode = config.main_mode
    if main_mode == 2 and Switch.SORT_DEL in config.switch_on:
        for each in file_path_list:
            if await aiofiles.os.path.exists(each):
                await delete_file_async(each)
        for each in folder_path_list:
            if await aiofiles.os.path.isdir(each):
                shutil.rmtree(each, ignore_errors=True)
        return False, False

    # 非视频模式，将本地已有的图片、剧照等文件，按照命名规则，重新命名和移动。这个环节仅应用设置-命名设置，没有应用设置-下载的设置
    # 抢占图片的处理权
    single_folder_catched = False  # 剧照、剧照副本、主题视频 这些单文件夹的处理权，他们只需要处理一次
    pic_final_catched = False  # 最终图片（poster、thumb、fanart）的处理权
    if thumb_new_path_with_filename not in flags.pic_catch_set:
        if thumb_final_path != thumb_new_path_with_filename:
            if thumb_final_path not in flags.pic_catch_set:  # 不带文件名的图片的下载权利（下载权利只给它一个）
                flags.pic_catch_set.add(thumb_final_path)
                pic_final_catched = True
        else:
            pic_final_catched = True  # 带文件名的图片，下载权利给每一个。（如果有一个下载好了，未下载的可以直接复制）
    # 处理 extrafanart、extrafanart副本、主题视频、附加视频
    if pic_final_catched and extrafanart_new_path not in flags.extrafanart_deal_set:
        flags.extrafanart_deal_set.add(extrafanart_new_path)
        single_folder_catched = True
    """
    需要考虑旧文件分集情况（带文件名、不带文件名）、旧文件不同扩展名情况，他们如何清理或保留
    需要考虑新文件分集情况（带文件名、不带文件名）
    需要考虑分集同时刮削如何节省流量
    需要考虑分集带文件名图片是否会有重复水印问题
    """

    # poster_marked True 不加水印，避免二次加水印,；poster_exists 是不是存在本地图片
    info.poster_marked = True
    info.thumb_marked = True
    info.fanart_marked = True
    trailer_exists = True

    # 软硬链接模式，不处理旧的图片
    if config.soft_link != 0:
        return pic_final_catched, single_folder_catched

    """
    保留图片或删除图片说明：
    图片保留的前提条件：非整理模式，并且满足（在保留名单 或 读取模式 或 图片已下载）。此时不清理 poster.jpg thumb.jpg fanart.jpg（在del_noname_pic中清理）。
    图片保留的命名方式：保留时会保留为最终路径 和 文件名-thumb.jpg (thumb 需要复制一份为 文件名-thumb.jpg，避免 poster 没有，要用 thumb 裁剪，或者 fanart 要复制 thumb)
    图片下载的命名方式：新下载的则都保存为 文件名-thumb.jpg（因为多分集同时下载为 thumb.jpg 时会冲突）
    图片下载的下载条件：如果最终路径有内容，则不下载。如果 文件名-thumb.jpg 有内容，也不下载。
    图片下载的复制条件：如果不存在 文件名-thumb.jpg，但是存在 thumb.jpg，则复制 thumb.jpg 为 文件名-thumb.jpg
    最终的图片处理：在最终的 rename pic 环节，如果最终路径有内容，则删除非最终路径的内容；如果最终路径没内容，表示图片是刚下载的，要改成最终路径。
    """

    done = flags.file_done_dic[number]
    info.poster_path, done["local_poster"] = await _reuse_image(
        poster_final_path,
        poster_new_path_with_filename,
        poster_old_path_with_filename,
        poster_old_path_no_filename,
        done["poster"],
        done["local_poster"],
        case_sensitive_named=True,
        case_sensitive_others=False,
    )
    info.thumb_path, done["local_thumb"] = await _reuse_image(
        thumb_final_path,
        thumb_new_path_with_filename,
        thumb_old_path_with_filename,
        thumb_old_path_no_filename,
        done["thumb"],
        done["local_thumb"],
        case_sensitive_named=False,
        case_sensitive_others=False,
    )
    info.fanart_path, done["local_fanart"] = await _reuse_image(
        fanart_final_path,
        fanart_new_path_with_filename,
        fanart_old_path_with_filename,
        fanart_old_path_no_filename,
        done["fanart"],
        done["local_fanart"],
        case_sensitive_named=True,
        case_sensitive_others=True,
    )

    # nfo 处理
    try:
        if await aiofiles.os.path.exists(nfo_new_path):
            if str(nfo_old_path).lower() != str(nfo_new_path).lower() and await aiofiles.os.path.exists(nfo_old_path):
                await delete_file_async(nfo_old_path)
        elif nfo_old_path != nfo_new_path and await aiofiles.os.path.exists(nfo_old_path):
            await move_file_async(nfo_old_path, nfo_new_path)
    except Exception:
        events.show_log_text(traceback.format_exc())

    # trailer
    if trailer_name:  # 预告片名字不含视频文件名
        # trailer最终路径等于已下载路径时，trailer是已下载的，不需要处理
        if await aiofiles.os.path.exists(str(trailer_new_file_path)):
            if await aiofiles.os.path.exists(str(trailer_old_file_path_with_filename)):
                await delete_file_async(trailer_old_file_path_with_filename)
            elif await aiofiles.os.path.exists(str(trailer_new_file_path_with_filename)):
                await delete_file_async(trailer_new_file_path_with_filename)
        elif trailer_old_file_path != trailer_new_file_path and await aiofiles.os.path.exists(
            str(trailer_old_file_path)
        ):
            if not await aiofiles.os.path.exists(str(trailer_new_folder_path)):
                await aiofiles.os.makedirs(str(trailer_new_folder_path))
            await move_file_async(trailer_old_file_path, trailer_new_file_path)
        elif await aiofiles.os.path.exists(str(trailer_new_file_path_with_filename)):
            if not await aiofiles.os.path.exists(str(trailer_new_folder_path)):
                await aiofiles.os.makedirs(str(trailer_new_folder_path))
            await move_file_async(trailer_new_file_path_with_filename, trailer_new_file_path)
        elif await aiofiles.os.path.exists(str(trailer_old_file_path_with_filename)):
            if not await aiofiles.os.path.exists(str(trailer_new_folder_path)):
                await aiofiles.os.makedirs(str(trailer_new_folder_path))
            await move_file_async(trailer_old_file_path_with_filename, trailer_new_file_path)

        # 删除旧文件夹，用不到了
        if trailer_old_folder_path != trailer_new_folder_path and await aiofiles.os.path.exists(
            trailer_old_folder_path
        ):
            shutil.rmtree(trailer_old_folder_path, ignore_errors=True)
        # 删除带文件名文件，用不到了
        if await aiofiles.os.path.exists(trailer_old_file_path_with_filename):
            await delete_file_async(trailer_old_file_path_with_filename)
        if trailer_new_file_path_with_filename != trailer_old_file_path_with_filename and await aiofiles.os.path.exists(
            trailer_new_file_path_with_filename
        ):
            await delete_file_async(trailer_new_file_path_with_filename)
    else:
        # 目标文件带文件名
        if await aiofiles.os.path.exists(trailer_new_file_path_with_filename):
            if (
                trailer_old_file_path_with_filename != trailer_new_file_path_with_filename
                and await aiofiles.os.path.exists(trailer_old_file_path_with_filename)
            ):
                await delete_file_async(trailer_old_file_path_with_filename)
        elif (
            trailer_old_file_path_with_filename != trailer_new_file_path_with_filename
            and await aiofiles.os.path.exists(trailer_old_file_path_with_filename)
        ):
            await move_file_async(trailer_old_file_path_with_filename, trailer_new_file_path_with_filename)
        elif await aiofiles.os.path.exists(trailer_old_file_path):
            await move_file_async(trailer_old_file_path, trailer_new_file_path_with_filename)
        elif trailer_new_file_path != trailer_old_file_path and await aiofiles.os.path.exists(trailer_new_file_path):
            await move_file_async(trailer_new_file_path, trailer_new_file_path_with_filename)
        else:
            trailer_exists = False

        if trailer_exists:
            flags.file_done_dic[number].update({"local_trailer": trailer_new_file_path_with_filename})
            # 删除旧、新文件夹，用不到了(分集使用local trailer复制即可)
            if await aiofiles.os.path.exists(trailer_old_folder_path):
                shutil.rmtree(trailer_old_folder_path, ignore_errors=True)
            if trailer_new_folder_path != trailer_old_folder_path and await aiofiles.os.path.exists(
                trailer_new_folder_path
            ):
                shutil.rmtree(trailer_new_folder_path, ignore_errors=True)
            # 删除带文件名旧文件，用不到了
            if (
                trailer_old_file_path_with_filename != trailer_new_file_path_with_filename
                and await aiofiles.os.path.exists(trailer_old_file_path_with_filename)
            ):
                await delete_file_async(trailer_old_file_path_with_filename)
        else:
            local_trailer = flags.file_done_dic.get(number, {}).get("local_trailer")
            if local_trailer and await aiofiles.os.path.exists(local_trailer):
                await copy_file_async(local_trailer, trailer_new_file_path_with_filename)

    # 处理 extrafanart、extrafanart副本、主题视频、附加视频
    if single_folder_catched:
        # 处理 extrafanart
        try:
            if await aiofiles.os.path.exists(extrafanart_new_path):
                if str(extrafanart_old_path).lower() != str(
                    extrafanart_new_path
                ).lower() and await aiofiles.os.path.exists(extrafanart_old_path):
                    shutil.rmtree(extrafanart_old_path, ignore_errors=True)
            elif await aiofiles.os.path.exists(extrafanart_old_path):
                await move_file_async(extrafanart_old_path, extrafanart_new_path)
        except Exception:
            events.show_log_text(traceback.format_exc())

        # extrafanart副本
        try:
            if not await aiofiles.os.path.exists(extrafanart_copy_new_path) and await aiofiles.os.path.exists(
                extrafanart_copy_old_path
            ):
                await move_file_async(extrafanart_copy_old_path, extrafanart_copy_new_path)
        except Exception:
            events.show_log_text(traceback.format_exc())

        # 主题视频
        if await aiofiles.os.path.exists(theme_videos_new_path):
            if str(theme_videos_old_path).lower() != str(
                theme_videos_new_path
            ).lower() and await aiofiles.os.path.exists(theme_videos_old_path):
                shutil.rmtree(theme_videos_old_path, ignore_errors=True)
        elif await aiofiles.os.path.exists(theme_videos_old_path):
            await move_file_async(theme_videos_old_path, theme_videos_new_path)

        # 附加视频
        if not await aiofiles.os.path.exists(extrafanart_extra_new_path) and await aiofiles.os.path.exists(
            extrafanart_extra_old_path
        ):
            await move_file_async(extrafanart_extra_old_path, extrafanart_extra_new_path)

    return pic_final_catched, single_folder_catched
