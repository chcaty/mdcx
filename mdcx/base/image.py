import asyncio
import filecmp
import shutil
import traceback
from pathlib import Path

import aiofiles.os
from PIL import Image

from ..config.enums import DownloadableFile, KeepableFile
from ..config.extend import get_movie_path_setting
from ..models.log_buffer import LogBuffer
from ..runtime import current_runtime
from ..utils.file import check_pic_async, move_file_async
from .file import movie_lists


def sync_stills(folder: Path, destination: Path, *, numbered: bool, remove: bool = False) -> int:
    """只操作剧照文件，保留其它花絮、视频和用户已有的同名文件。"""
    source = folder / "extrafanart"
    if not source.is_dir() or source.is_symlink() or destination.is_symlink():
        return 0
    root = folder.resolve()
    target = destination.resolve()
    if not target.is_relative_to(root) or target == root or target.is_relative_to(source.resolve()):
        return 0
    count = 0
    for picture in source.iterdir():
        if (
            picture.is_symlink()
            or not picture.is_file()
            or picture.suffix.lower() not in {".jpg", ".jpeg", ".png", ".webp"}
        ):
            continue
        name = picture.name.removeprefix("fanart") if numbered else picture.name
        path = target / name
        if remove:
            # 旧版批量复制未去除 fanart 前缀。
            for candidate in {path, target / picture.name}:
                if (
                    not candidate.is_symlink()
                    and candidate.is_file()
                    and filecmp.cmp(candidate, picture, shallow=False)
                ):
                    candidate.unlink()
                    count += 1
            continue
        if path.is_symlink() or path.exists():
            continue
        target.mkdir(parents=True, exist_ok=True)
        try:
            path.hardlink_to(picture)
        except FileExistsError:
            continue
        except OSError:
            # 网络盘等文件系统可能不支持硬链接。
            try:
                with picture.open("rb") as src, path.open("xb") as dst:
                    shutil.copyfileobj(src, dst)
            except FileExistsError:
                continue
        count += 1
    if remove and count:
        try:
            target.rmdir()  # 仅删除空目录
        except OSError:
            pass
    return count


async def extrafanart_copy2(folder_path: Path):
    config = current_runtime().config
    if DownloadableFile.EXTRAFANART_COPY not in config.download_files:
        return
    dest = folder_path / config.extrafanart_folder
    if KeepableFile.EXTRAFANART_COPY in config.keep_files and await aiofiles.os.path.exists(dest):
        return
    count = await asyncio.to_thread(sync_stills, folder_path, dest, numbered=True)
    LogBuffer.log().write(f"\n 🍀 新增剧照副本 {count} 张")


async def extrafanart_extras_copy(folder_path: Path):
    if DownloadableFile.EXTRAFANART_EXTRAS not in current_runtime().config.download_files:
        return True
    if not await aiofiles.os.path.exists(folder_path / "extrafanart"):
        return False
    count = await asyncio.to_thread(sync_stills, folder_path, folder_path / "behind the scenes", numbered=False)
    LogBuffer.log().write(f"\n 🍀 新增花絮图片 {count} 张")
    return True


async def _add_to_pic(pic_path: Path, img_pic: Image.Image, mark_size: int, count: int, mark_name: str):
    # 获取水印图片，生成水印
    runtime = current_runtime()
    mark_fixed = runtime.config.mark_fixed
    mark_pos_corner = runtime.config.mark_pos_corner
    mark_pic_path = ""
    if mark_name == "4K":
        mark_pic_path = runtime.resources.icon_4k_path
    elif mark_name == "8K":
        mark_pic_path = runtime.resources.icon_8k_path
    elif mark_name == "字幕":
        mark_pic_path = runtime.resources.icon_sub_path
    elif mark_name == "有码":
        mark_pic_path = runtime.resources.icon_youma_path
    elif mark_name == "破解":
        mark_pic_path = runtime.resources.icon_umr_path
    elif mark_name == "流出":
        mark_pic_path = runtime.resources.icon_leak_path
    elif mark_name == "无码":
        mark_pic_path = runtime.resources.icon_wuma_path

    if mark_pic_path:
        try:
            img_subt = Image.open(mark_pic_path)
            img_subt = img_subt.convert("RGBA")
            scroll_high = int(img_pic.height * mark_size / 40)
            scroll_width = int(scroll_high * img_subt.width / img_subt.height)
            img_subt = img_subt.resize((scroll_width, scroll_high), resample=Image.Resampling.LANCZOS)
        except Exception:
            runtime.events.show_log_text(f"{traceback.format_exc()}\n Open Pic: {mark_pic_path}")
            print(traceback.format_exc())
            return
        r, g, b, a = img_subt.split()  # 获取颜色通道, 保持png的透明性

        # 固定一个位置
        if mark_fixed == "corner":
            corner_top_left = [(0, 0), (scroll_width, 0), (scroll_width * 2, 0)]
            corner_bottom_left = [
                (0, img_pic.height - scroll_high),
                (scroll_width, img_pic.height - scroll_high),
                (scroll_width * 2, img_pic.height - scroll_high),
            ]
            corner_top_right = [
                (img_pic.width - scroll_width * 4, 0),
                (img_pic.width - scroll_width * 2, 0),
                (img_pic.width - scroll_width, 0),
            ]
            corner_bottom_right = [
                (img_pic.width - scroll_width * 4, img_pic.height - scroll_high),
                (img_pic.width - scroll_width * 2, img_pic.height - scroll_high),
                (img_pic.width - scroll_width, img_pic.height - scroll_high),
            ]
            corner_dic = {
                "top_left": corner_top_left,
                "bottom_left": corner_bottom_left,
                "top_right": corner_top_right,
                "bottom_right": corner_bottom_right,
            }
            mark_postion = corner_dic[mark_pos_corner][count]

        # 封面四个角的位置
        else:
            pos = [
                {"x": 0, "y": 0},
                {"x": img_pic.width - scroll_width, "y": 0},
                {"x": img_pic.width - scroll_width, "y": img_pic.height - scroll_high},
                {"x": 0, "y": img_pic.height - scroll_high},
            ]
            mark_postion = (pos[count]["x"], pos[count]["y"])
        try:  # 图片如果下载不完整时，这里会崩溃，跳过
            img_pic.paste(img_subt, mark_postion, mask=a)
        except Exception:
            runtime.events.show_log_text(traceback.format_exc())
        img_pic = img_pic.convert("RGB")
        temp_pic_path = pic_path.with_suffix(".[MARK].jpg")
        try:
            img_pic.load()
            img_pic.save(temp_pic_path, quality=95, subsampling=0)
        except Exception:
            runtime.events.show_log_text(traceback.format_exc())
        img_subt.close()
        if await check_pic_async(temp_pic_path):
            await move_file_async(temp_pic_path, pic_path)


async def add_mark_thread(pic_path: Path, mark_list: list[str]):
    runtime = current_runtime()
    mark_size = runtime.config.mark_size
    mark_fixed = runtime.config.mark_fixed
    mark_pos = runtime.config.mark_pos
    mark_pos_hd = runtime.config.mark_pos_hd
    mark_pos_sub = runtime.config.mark_pos_sub
    mark_pos_mosaic = runtime.config.mark_pos_mosaic
    mark_pos_corner = runtime.config.mark_pos_corner
    try:
        img_pic = Image.open(pic_path)
    except Exception:
        runtime.events.show_log_text(f"{traceback.format_exc()}\n Open Pic: {pic_path}")
        return

    if mark_fixed == "corner":
        count = 0
        if "left" not in mark_pos_corner:
            count = 3 - len(mark_list)
        for mark_name in mark_list:
            await _add_to_pic(pic_path, img_pic, mark_size, count, mark_name)
            count += 1
    else:
        pos = {
            "top_left": 0,
            "top_right": 1,
            "bottom_right": 2,
            "bottom_left": 3,
        }
        mark_pos_count = pos.get(mark_pos, 0)  # 获取自定义位置, 取余配合pos达到顺时针添加的效果
        count_hd = -1
        for mark_name in mark_list:
            if mark_name == "4K" or mark_name == "8K":  # 4K/8K使用固定位置
                count_hd = pos.get(mark_pos_hd, 0)
                await _add_to_pic(pic_path, img_pic, mark_size, count_hd, mark_name)
            elif mark_fixed == "fixed":  # 固定位置
                count = pos.get(mark_pos_sub, 0) if mark_name == "字幕" else pos.get(mark_pos_mosaic, 0)
                await _add_to_pic(pic_path, img_pic, mark_size, count, mark_name)
            else:  # 不固定位置
                if mark_pos_count % 4 == count_hd:
                    mark_pos_count += 1
                if mark_name == "字幕":
                    await _add_to_pic(pic_path, img_pic, mark_size, mark_pos_count % 4, mark_name)  # 添加字幕
                    mark_pos_count += 1
                else:
                    await _add_to_pic(pic_path, img_pic, mark_size, mark_pos_count % 4, mark_name)
    img_pic.close()


async def add_del_extrafanart_copy(mode: str) -> None:
    runtime = current_runtime()
    runtime.events.show_log_text(f"Start {mode} extrafanart copy! \n")

    path_settings = get_movie_path_setting()
    movie_path = path_settings.movie_path
    extrafanart_folder = path_settings.extrafanart_folder
    runtime.events.show_log_text(f" 🖥 Movie path: {movie_path} \n 🔎 Checking all videos, Please wait...")
    movie_type = runtime.config.media_type
    movie_list = await movie_lists([], movie_type, movie_path)  # 获取所有需要刮削的影片列表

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
        dest = each / extrafanart_folder
        changed = await asyncio.to_thread(sync_stills, each, dest, numbered=True, remove=mode != "add")
        if changed:
            runtime.events.show_log_text(f" {count} {mode}: {dest} ({changed})")
            new_count += 1

    runtime.events.show_log_text(f"\nDone! \n Total: {total_count}  {mode} copy: {new_count} ")
    runtime.events.show_log_text("================================================================================")
