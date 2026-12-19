import asyncio
import shutil
import time
from asyncio import to_thread
from pathlib import Path
from uuid import uuid4

import aiofiles
import aiofiles.os

from ..base.web import (
    download_extrafanart_task,
)
from ..config.enums import DownloadableFile
from ..models.log_buffer import LogBuffer
from ..utils import get_used_time
from ..utils.file import valid_picture
from .artwork_context import ArtworkContext


async def _ensure_still(url: str, folder: Path, index: int, keep: bool) -> bool:
    path = folder / f"fanart{index}.jpg"
    if keep and await valid_picture(path):
        return True
    # 下载和解码完成后再原子替换。网络失败或任务取消时保留旧图。
    pending = folder / f".{uuid4().hex}.jpg"
    try:
        if not await download_extrafanart_task((url, pending, folder, path.name)):
            return False
        await aiofiles.os.replace(pending, path)
        return True
    finally:
        await asyncio.to_thread(pending.unlink, missing_ok=True)


async def extrafanart_download(
    extrafanart: list[str], extrafanart_from: str, folder_new_path: Path, *, context: ArtworkContext | None = None
) -> bool | None:
    if context is None:
        context = ArtworkContext.current()
    start_time = time.time()
    download_files = context.config.download_files
    keep_files = context.config.keep_files
    extrafanart_folder_path = folder_new_path / "extrafanart"

    # 不下载不保留时删除返回
    if DownloadableFile.EXTRAFANART not in download_files and DownloadableFile.EXTRAFANART not in keep_files:
        if await aiofiles.os.path.exists(extrafanart_folder_path):
            await to_thread(shutil.rmtree, extrafanart_folder_path, ignore_errors=True)
        return

    if DownloadableFile.EXTRAFANART not in download_files:
        return True
    if not extrafanart:
        return None

    if extrafanart_folder_path.is_symlink() or extrafanart_folder_path.is_junction():
        LogBuffer.log().write("\n 跳过链接指向的剧照目录")
        return False
    keep = DownloadableFile.EXTRAFANART in keep_files
    await aiofiles.os.makedirs(extrafanart_folder_path, exist_ok=True)
    results = await asyncio.gather(
        *(
            LogBuffer.child(_ensure_still, url, extrafanart_folder_path, index, keep)
            for index, url in enumerate(extrafanart, 1)
        ),
        return_exceptions=True,
    )
    count = sum(result is True for result in results)
    complete = count == len(results)
    status = "🍀 剧照齐全" if complete else "🟠 剧照不完整"
    LogBuffer.log().write(f"\n {status} ({extrafanart_from} {count}/{len(results)})({get_used_time(start_time)}s)")
    return complete
