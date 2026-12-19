"""下载、复用及校验主图。"""

import asyncio
import time
from collections.abc import AsyncIterator
from pathlib import Path

import aiofiles
import aiofiles.os

from ..base.web import (
    download_file_with_filepath,
)
from ..config.enums import DownloadableFile
from ..models.log_buffer import LogBuffer
from ..models.types import CrawlersResult, OtherInfo
from ..utils import get_used_time, split_path
from ..utils.file import check_pic_async, copy_file_async, delete_file_async, move_file_async, valid_picture
from .artwork_context import ArtworkContext
from .hd_covers import _get_big_poster, _get_big_thumb
from .hd_covers import get_big_pic_by_amazon as get_big_pic_by_amazon
from .image import cut_thumb_to_poster
from .stills import extrafanart_download as extrafanart_download
from .trailers import trailer_download as trailer_download


async def thumb_download(
    result: CrawlersResult,
    other: OtherInfo,
    cd_part: str,
    folder_new_path: Path,
    thumb_final_path: Path,
    fallback: AsyncIterator[tuple[str, str]] | None = None,
    *,
    context: ArtworkContext | None = None,
) -> bool:
    if context is None:
        context = ArtworkContext.current()
    start_time = time.time()
    if (
        other.thumb_path
        and DownloadableFile.THUMB in context.config.download_files
        and not await valid_picture(other.thumb_path)
    ):
        other.thumb_path = None
    poster_path = other.poster_path
    thumb_path = other.thumb_path
    fanart_path = other.fanart_path

    # 本地存在 thumb.jpg，且勾选保留旧文件时，不下载
    if thumb_path and DownloadableFile.THUMB in context.config.keep_files:
        LogBuffer.log().write(f"\n 🍀 Thumb done! (old)({get_used_time(start_time)}s) ")
        return True

    # 如果thumb不下载，看fanart、poster要不要下载，都不下载则返回
    if DownloadableFile.THUMB not in context.config.download_files:
        if (
            DownloadableFile.POSTER in context.config.download_files
            and (DownloadableFile.POSTER not in context.config.keep_files or not poster_path)
            or DownloadableFile.FANART in context.config.download_files
            and (DownloadableFile.FANART not in context.config.keep_files or not fanart_path)
        ):
            pass
        else:
            return True

    # 尝试复制其他分集。看分集有没有下载，如果下载完成则可以复制，否则就自行下载
    if cd_part:
        done_thumb_path = context.flags.file_done_dic.get(result.number, {}).get("thumb")
        if (
            done_thumb_path
            and await aiofiles.os.path.exists(done_thumb_path)
            and split_path(done_thumb_path)[0] == split_path(thumb_final_path)[0]
        ):
            await copy_file_async(done_thumb_path, thumb_final_path)
            LogBuffer.log().write(f"\n 🍀 Thumb done! (copy cd-thumb)({get_used_time(start_time)}s) ")
            result.thumb_from = "copy cd-thumb"
            other.thumb_path = thumb_final_path
            return True

    # 获取高清背景图
    await _get_big_thumb(result, other, context)

    async def candidates():
        yield result.thumb_from, result.thumb
        if fallback is not None:
            async for item in fallback:
                yield item
        else:
            for item in result.thumb_list:
                yield item

    thumb_final_path_temp = thumb_final_path
    if await aiofiles.os.path.exists(thumb_final_path):
        thumb_final_path_temp = thumb_final_path.with_suffix(".[DOWNLOAD].jpg")
    tried = set()
    async for cover_from, cover_url in candidates():
        if not cover_url or cover_url in tried:
            continue
        tried.add(cover_url)
        if not await download_file_with_filepath(cover_url, thumb_final_path_temp, folder_new_path):
            continue
        cover_size = await check_pic_async(thumb_final_path_temp)
        if not cover_size:
            continue
        if (
            cover_from.startswith("Google")
            and cover_size != other.thumb_size
            and not (
                cover_size[0] >= 800
                and other.thumb_size[1]
                and abs(cover_size[0] / cover_size[1] - other.thumb_size[0] / other.thumb_size[1]) <= 0.1
            )
        ):
            await delete_file_async(thumb_final_path_temp)
            continue
        if thumb_final_path_temp != thumb_final_path:
            await aiofiles.os.replace(thumb_final_path_temp, thumb_final_path)
        if cd_part:
            context.flags.file_done_dic[result.number].update({"thumb": thumb_final_path})
        # 只在图片通过解码校验后更新来源，确保 NFO 和本地文件一致。
        result.thumb_from, result.thumb = cover_from, cover_url
        other.thumb_marked = False
        other.thumb_path = thumb_final_path
        LogBuffer.log().write(f"\n 🍀 Thumb done! ({cover_from})({get_used_time(start_time)}s) ")
        return True

    # 下载失败，本地有图
    if thumb_path:
        LogBuffer.log().write("\n 🟠 Thumb download failed! 将继续使用之前的图片！")
        LogBuffer.log().write(f"\n 🍀 Thumb done! (old)({get_used_time(start_time)}s) ")
        return True
    else:
        if DownloadableFile.IGNORE_PIC_FAIL in context.config.download_files:
            LogBuffer.log().write("\n 🟠 Thumb download failed! (你已勾选「图片下载失败时，不视为失败！」) ")
            LogBuffer.log().write(f"\n 🍀 Thumb done! (none)({get_used_time(start_time)}s)")
            return True
        else:
            LogBuffer.log().write(
                "\n 🔴 Thumb download failed! 你可以到「设置」-「下载」，勾选「图片下载失败时，不视为失败！」 "
            )
            LogBuffer.error().write(
                "Thumb download failed! 你可以到「设置」-「下载」，勾选「图片下载失败时，不视为失败！」"
            )
            return False


async def poster_download(
    result: CrawlersResult,
    other: OtherInfo,
    cd_part: str,
    folder_new_path: Path,
    poster_final_path: Path,
    *,
    context: ArtworkContext | None = None,
) -> bool:
    if context is None:
        context = ArtworkContext.current()
    start_time = time.time()
    if (
        other.poster_path
        and DownloadableFile.POSTER in context.config.download_files
        and not await valid_picture(other.poster_path)
    ):
        other.poster_path = None
    download_files = context.config.download_files
    keep_files = context.config.keep_files
    poster_path = other.poster_path
    thumb_path = other.thumb_path
    fanart_path = other.fanart_path
    image_cut = ""

    # 不下载poster、不保留poster时，返回
    if DownloadableFile.POSTER not in download_files and DownloadableFile.POSTER not in keep_files:
        if poster_path:
            await delete_file_async(poster_path)
        return True

    # 本地有poster时，且勾选保留旧文件时，不下载
    if poster_path and DownloadableFile.POSTER in keep_files:
        LogBuffer.log().write(f"\n 🍀 Poster done! (old)({get_used_time(start_time)}s)")
        return True

    # 不下载时返回
    if DownloadableFile.POSTER not in download_files:
        return True

    # 尝试复制其他分集。看分集有没有下载，如果下载完成则可以复制，否则就自行下载
    if cd_part:
        done_poster_path = context.flags.file_done_dic.get(result.number, {}).get("poster")
        if (
            done_poster_path
            and await aiofiles.os.path.exists(done_poster_path)
            and split_path(done_poster_path)[0] == split_path(poster_final_path)[0]
        ):
            await copy_file_async(done_poster_path, poster_final_path)
            result.poster_from = "copy cd-poster"
            other.poster_path = poster_final_path
            LogBuffer.log().write(f"\n 🍀 Poster done! (copy cd-poster)({get_used_time(start_time)}s)")
            return True

    # 勾选复制 thumb时：国产，复制thumb；无码，勾选不裁剪时，也复制thumb
    if thumb_path:
        mosaic = result.mosaic
        number = result.number
        copy_flag = False
        if number.startswith("FC2"):
            image_cut = "center"
            if DownloadableFile.IGNORE_FC2 in download_files:
                copy_flag = True
        elif mosaic == "国产" or mosaic == "國產":
            image_cut = "right"
            if DownloadableFile.IGNORE_GUOCHAN in download_files:
                copy_flag = True
        elif mosaic == "无码" or mosaic == "無碼" or mosaic == "無修正":
            image_cut = "center"
            if DownloadableFile.IGNORE_WUMA in download_files:
                copy_flag = True
        elif mosaic == "有码" or mosaic == "有碼":
            if DownloadableFile.IGNORE_YOUMA in download_files:
                copy_flag = True
        if copy_flag:
            await copy_file_async(thumb_path, poster_final_path)
            other.poster_marked = other.thumb_marked
            result.poster_from = "copy thumb"
            other.poster_path = poster_final_path
            LogBuffer.log().write(f"\n 🍀 Poster done! (copy thumb)({get_used_time(start_time)}s)")
            return True

    # 获取高清 poster
    await _get_big_poster(result, other, context)

    # 下载图片
    poster_url = result.poster
    poster_from = result.poster_from
    poster_final_path_temp = poster_final_path
    if await aiofiles.os.path.exists(poster_final_path):
        poster_final_path_temp = poster_final_path.with_suffix(".[DOWNLOAD].jpg")
    if result.image_download:
        start_time = time.time()
        if await download_file_with_filepath(poster_url, poster_final_path_temp, folder_new_path):
            poster_size = await check_pic_async(poster_final_path_temp)
            if poster_size:
                if (
                    not poster_from.startswith("Google")
                    or poster_size == other.poster_size
                    or "media-amazon.com" in poster_url
                ):
                    if poster_final_path_temp != poster_final_path:
                        await move_file_async(poster_final_path_temp, poster_final_path)
                        await delete_file_async(poster_final_path_temp)
                    if cd_part:
                        context.flags.file_done_dic[result.number].update({"poster": poster_final_path})
                    other.poster_marked = False  # 下载的图，还没加水印
                    other.poster_path = poster_final_path
                    LogBuffer.log().write(f"\n 🍀 Poster done! ({poster_from})({get_used_time(start_time)}s)")
                    return True
                else:
                    await delete_file_async(poster_final_path_temp)
                    LogBuffer.log().write(f"\n 🟠 检测到 Poster 分辨率不对{str(poster_size)}! 已删除 ({poster_from})")

    # 判断之前有没有 poster 和 thumb
    if not poster_path and not thumb_path:
        other.poster_path = None
        if DownloadableFile.IGNORE_PIC_FAIL in download_files:
            LogBuffer.log().write("\n 🟠 Poster download failed! (你已勾选「图片下载失败时，不视为失败！」) ")
            LogBuffer.log().write(f"\n 🍀 Poster done! (none)({get_used_time(start_time)}s)")
            return True
        else:
            LogBuffer.log().write(
                "\n 🔴 Poster download failed! 你可以到「设置」-「下载」，勾选「图片下载失败时，不视为失败！」 "
            )
            LogBuffer.error().write(
                "Poster download failed! 你可以到「设置」-「下载」，勾选「图片下载失败时，不视为失败！」"
            )
            return False

    # 使用thumb裁剪
    poster_final_path_temp = poster_final_path.with_suffix(".[CUT].jpg")
    if fanart_path:
        thumb_path = fanart_path
    if thumb_path and await asyncio.to_thread(
        cut_thumb_to_poster, result, thumb_path, poster_final_path_temp, image_cut
    ):
        # 裁剪成功，替换旧图
        await move_file_async(poster_final_path_temp, poster_final_path)
        if cd_part:
            context.flags.file_done_dic[result.number].update({"poster": poster_final_path})
        other.poster_path = poster_final_path
        other.poster_marked = False
        return True

    # 裁剪失败，本地有图
    if poster_path:
        LogBuffer.log().write("\n 🟠 Poster cut failed! 将继续使用之前的图片！")
        LogBuffer.log().write(f"\n 🍀 Poster done! (old)({get_used_time(start_time)}s) ")
        return True
    else:
        if DownloadableFile.IGNORE_PIC_FAIL in download_files:
            LogBuffer.log().write("\n 🟠 Poster cut failed! (你已勾选「图片下载失败时，不视为失败！」) ")
            LogBuffer.log().write(f"\n 🍀 Poster done! (none)({get_used_time(start_time)}s)")
            return True
        else:
            LogBuffer.log().write(
                "\n 🔴 Poster cut failed! 你可以到「设置」-「下载」，勾选「图片下载失败时，不视为失败！」 "
            )
            LogBuffer.error().write("Poster failed！你可以到「设置」-「下载」，勾选「图片下载失败时，不视为失败！」")
            return False


async def fanart_download(
    number: str, other: OtherInfo, cd_part: str, fanart_final_path: Path, *, context: ArtworkContext | None = None
) -> bool:
    """
    复制thumb为fanart
    """
    if context is None:
        context = ArtworkContext.current()
    start_time = time.time()
    if (
        other.fanart_path
        and DownloadableFile.FANART in context.config.download_files
        and not await valid_picture(other.fanart_path)
    ):
        other.fanart_path = None
    thumb_path = other.thumb_path
    fanart_path = other.fanart_path
    download_files = context.config.download_files
    keep_files = context.config.keep_files

    # 不保留不下载时删除返回
    if DownloadableFile.FANART not in keep_files and DownloadableFile.FANART not in download_files:
        if fanart_path and await aiofiles.os.path.exists(fanart_path):
            await delete_file_async(fanart_path)
        return True

    # 保留，并且本地存在 fanart.jpg，不下载返回
    if DownloadableFile.FANART in keep_files and fanart_path:
        LogBuffer.log().write(f"\n 🍀 Fanart done! (old)({get_used_time(start_time)}s)")
        return True

    # 不下载时，返回
    if DownloadableFile.FANART not in download_files:
        return True

    # 尝试复制其他分集。看分集有没有下载，如果下载完成则可以复制，否则就自行下载
    if cd_part:
        done_fanart_path = context.flags.file_done_dic.get(number, {}).get("fanart")
        if (
            done_fanart_path
            and await aiofiles.os.path.exists(done_fanart_path)
            and done_fanart_path.parent == fanart_final_path.parent
        ):
            if fanart_path:
                await delete_file_async(fanart_path)
            await copy_file_async(done_fanart_path, fanart_final_path)
            other.fanart_path = fanart_final_path
            LogBuffer.log().write(f"\n 🍀 Fanart done! (copy cd-fanart)({get_used_time(start_time)}s)")
            return True

    # 复制thumb
    if thumb_path:
        if fanart_path:
            await delete_file_async(fanart_path)
        await copy_file_async(thumb_path, fanart_final_path)
        other.fanart_path = fanart_final_path
        other.fanart_marked = other.thumb_marked
        LogBuffer.log().write(f"\n 🍀 Fanart done! (copy thumb)({get_used_time(start_time)}s)")
        if cd_part:
            context.flags.file_done_dic[number].update({"fanart": fanart_final_path})
        return True
    else:
        # 本地有 fanart 时，不下载
        if fanart_path:
            LogBuffer.log().write("\n 🟠 Fanart copy failed! 未找到 thumb 图片，将继续使用之前的图片！")
            LogBuffer.log().write(f"\n 🍀 Fanart done! (old)({get_used_time(start_time)}s)")
            return True

        else:
            if DownloadableFile.IGNORE_PIC_FAIL in download_files:
                LogBuffer.log().write("\n 🟠 Fanart failed! (你已勾选「图片下载失败时，不视为失败！」) ")
                LogBuffer.log().write(f"\n 🍀 Fanart done! (none)({get_used_time(start_time)}s)")
                return True
            else:
                LogBuffer.log().write(
                    "\n 🔴 Fanart failed! 你可以到「设置」-「下载」，勾选「图片下载失败时，不视为失败！」 "
                )
                LogBuffer.error().write(
                    "Fanart 下载失败！你可以到「设置」-「下载」，勾选「图片下载失败时，不视为失败！」"
                )
                return False


async def verify_main_images(
    other: OtherInfo, thumb: Path, poster: Path, fanart: Path, *, context: ArtworkContext | None = None
) -> bool:
    """复制、裁剪和加水印后，以最终落盘图片为准。"""
    if context is None:
        context = ArtworkContext.current()
    downloads = context.config.download_files
    for kind, path in (
        (DownloadableFile.THUMB, thumb),
        (DownloadableFile.POSTER, poster),
        (DownloadableFile.FANART, fanart),
    ):
        if kind in downloads and not await valid_picture(path):
            other.missing.append(kind.value)
            message = f"{kind.value} 文件缺失或无法解码"
            LogBuffer.log().write(f"\n 🟠 {message}")
            if DownloadableFile.IGNORE_PIC_FAIL not in downloads:
                LogBuffer.error().write(message)
                return False
    return True
