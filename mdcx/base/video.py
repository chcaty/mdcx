import asyncio
import shutil
from pathlib import Path

import aiofiles.os

from ..config.extend import get_movie_path_setting
from ..runtime import current_runtime
from ..utils.file import copy_file_async
from .file import movie_lists
from .image import sync_stills


async def add_del_extras(mode: str) -> None:
    """
    添加/删除剧照
    """
    runtime = current_runtime()
    runtime.events.show_log_text(f"Start {mode} extrafanart extras! \n")

    movie_path = get_movie_path_setting().movie_path
    runtime.events.show_log_text(f" 🖥 Movie path: {movie_path} \n 🔎 Checking all videos, Please wait...")
    media_type = runtime.config.media_type
    movie_list = await movie_lists([], media_type, movie_path)  # 获取所有需要刮削的影片列表

    extrafanart_folder_path_list = []
    for movie in movie_list:
        movie_file_folder_path = movie.parent
        extrafanart_folder_path = movie_file_folder_path / "extrafanart"
        if await aiofiles.os.path.exists(extrafanart_folder_path):
            extrafanart_folder_path_list.append(movie_file_folder_path)
    extrafanart_folder_path_list = list(set(extrafanart_folder_path_list))
    extrafanart_folder_path_list.sort()
    total_count = len(extrafanart_folder_path_list)
    new_count = 0
    for count, each in enumerate(extrafanart_folder_path_list, 1):
        dest = each / "behind the scenes"
        changed = await asyncio.to_thread(sync_stills, each, dest, numbered=False, remove=mode != "add")
        if changed:
            runtime.events.show_log_text(f" {count} {mode}: {dest} ({changed})")
            new_count += 1

    runtime.events.show_log_text(f"\nDone! \n Total: {total_count}  {mode} copy: {new_count} ")
    runtime.events.show_log_text("================================================================================")


async def add_del_theme_videos(mode: str) -> None:
    runtime = current_runtime()
    runtime.events.show_log_text(f"Start {mode} theme videos! \n")

    movie_path = get_movie_path_setting().movie_path
    runtime.events.show_log_text(f" 🖥 Movie path: {movie_path} \n 🔎 Checking all videos, Please wait...")
    movie_type = runtime.config.media_type
    movie_list = await movie_lists([], movie_type, movie_path)  # 获取所有需要刮削的影片列表

    theme_videos_folder_path_dic: dict[Path, Path] = {}
    for movie in movie_list:
        movie_file_folder_path = movie.parent
        trailer_file_path_with_filename = movie.with_name(movie.stem + "-trailer.mp4")
        trailer_file_path_no_filename = movie_file_folder_path / "trailers" / "trailer.mp4"
        if await aiofiles.os.path.exists(trailer_file_path_with_filename):
            theme_videos_folder_path_dic[movie_file_folder_path] = trailer_file_path_with_filename
        elif await aiofiles.os.path.exists(trailer_file_path_no_filename):
            theme_videos_folder_path_dic[movie_file_folder_path] = trailer_file_path_no_filename
    theme_videos_folder_path_list = sorted(theme_videos_folder_path_dic.keys())
    total_count = len(theme_videos_folder_path_list)
    new_count = 0
    count = 0
    for movie_file_folder_path in theme_videos_folder_path_list:
        trailer_file_path = theme_videos_folder_path_dic.get(movie_file_folder_path)
        theme_video = movie_file_folder_path / "backdrops" / "theme_video.mp4"
        theme_video_dir = theme_video.parent
        count += 1
        if trailer_file_path and mode == "add":
            if not await aiofiles.os.path.exists(theme_video):
                if not await aiofiles.os.path.exists(theme_video_dir):
                    await aiofiles.os.mkdir(theme_video_dir)
                await copy_file_async(trailer_file_path, theme_video)
                runtime.events.show_log_text(f" {count} new theme video: \n  {theme_video}")
                new_count += 1
            else:
                runtime.events.show_log_text(f" {count} old theme video: \n  {theme_video}")
        else:
            if await aiofiles.os.path.exists(theme_video_dir):
                shutil.rmtree(theme_video_dir, ignore_errors=True)
                runtime.events.show_log_text(f" {count} del theme video: \n  {theme_video_dir}")
                new_count += 1

    runtime.events.show_log_text(f"\nDone! \n Total: {total_count}  {mode} copy: {new_count} ")
    runtime.events.show_log_text("================================================================================")
