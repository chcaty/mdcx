import os
import re
import traceback
from pathlib import Path

import aiofiles
import aiofiles.os

from ..base.number import remove_escape_string
from ..config.enums import CDChar
from ..config.manager import manager
from ..config.models import Config
from ..models.enums import FileMode
from ..models.flags import Flags, _Flags
from ..models.log_buffer import LogBuffer
from ..models.types import FileInfo
from ..number import get_file_number, get_number_letters, is_uncensored
from ..signals import signal
from ..utils import split_path
from ..utils.file import copy_file_async
from ..utils.path import showFilePath


async def get_file_info_v2(
    file_path: Path,
    copy_sub: bool = True,
    *,
    config: Config | None = None,
    flags: _Flags | None = None,
    escape_strings: list[str] | None = None,
) -> FileInfo:
    if config is None:
        config = manager.config
    if flags is None:
        flags = Flags
    if escape_strings is None:
        escape_strings = manager.computed.escape_string_list
    optional_data = {}
    movie_number = ""
    has_sub = False
    c_word = ""
    cd_part = ""
    destroyed = ""
    leak = ""
    wuma = ""
    youma = ""
    mosaic = ""
    sub_list = []
    cnword_style = config.cnword_style
    if flags.file_mode == FileMode.Again and file_path in flags.new_again_dic:
        temp_number, temp_url, temp_website = flags.new_again_dic[file_path]
        if temp_number:  # 如果指定了番号，则使用指定番号
            movie_number = temp_number
            optional_data["appoint_number"] = temp_number
        if temp_url:
            optional_data["appoint_url"] = temp_url
            optional_data["website_name"] = temp_website
    elif flags.file_mode == FileMode.Single:  # 刮削单文件（工具页面）
        optional_data["appoint_url"] = flags.appoint_url

    # 获取显示路径
    file_path_str = str(file_path).replace("\\", "/")
    file_show_path = showFilePath(file_path_str)

    # 获取文件名
    folder_path, file_full_name = split_path(file_path)  # 获取去掉文件名的路径、完整文件名（含扩展名）
    file_name, file_ex = os.path.splitext(file_full_name)  # 获取文件名（不含扩展名）、扩展名(含有.)
    file_name_temp = file_name + "."
    nfo_old_name = file_name + ".nfo"
    nfo_old_path = folder_path / nfo_old_name
    file_show_name = file_name

    # 软链接时，获取原身路径(用来查询原身文件目录是否有字幕)
    file_ori_path = None
    if await aiofiles.os.path.islink(file_path):
        file_ori_path = file_path.resolve()
    try:
        # 清除防屏蔽字符
        prevent_char = config.prevent_char
        if prevent_char:
            file_path_str = str(file_path).replace(prevent_char, "")
            file_name = file_name.replace(prevent_char, "")

        # 获取番号
        if not movie_number:
            movie_number = get_file_number(file_path_str, escape_strings)

        # 259LUXU-1111, 非mgstage、avsex去除前面的数字前缀
        temp_n = re.findall(r"\d{3,}([a-zA-Z]+-\d+)", movie_number)
        optional_data["short_number"] = temp_n[0] if temp_n else ""

        # 去掉各种乱七八糟的字符
        file_name_cd = remove_escape_string(file_name, "-").replace(movie_number, "-").replace("--", "-").strip()

        # 替换分隔符为-
        cd_char = config.cd_char
        if CDChar.UNDERLINE in cd_char:
            file_name_cd = file_name_cd.replace("_", "-")
        if CDChar.SPACE in cd_char:
            file_name_cd = file_name_cd.replace(" ", "-")
        if CDChar.POINT in cd_char:
            file_name_cd = file_name_cd.replace(".", "-")
        file_name_cd = file_name_cd.lower() + "."  # .作为结尾

        # 获取分集(排除‘番号-C’和‘番号C’作为字幕标识的情况)
        # if '-C' in config.cnword_char:
        #     file_name_cd = file_name_cd.replace('-c.', '.')
        # else:
        #     file_name_cd = file_name_cd.replace('-c.', '-cd3.')
        # if 'C.' in config.cnword_char and file_name_cd.endswith('c.'):
        #     file_name_cd = file_name_cd[:-2] + '.'

        temp_cd = re.compile(r"(vol|case|no|cwp|cwpbd|act)[-\.]?\d+")
        temp_cd_filename = re.sub(temp_cd, "", file_name_cd)
        cd_path_1 = re.findall(r"[-_ .]{1}(cd|part|hd)([0-9]{1,2})", temp_cd_filename)
        cd_path_2 = re.findall(r"-([0-9]{1,2})\.?$", temp_cd_filename)
        cd_path_3 = re.findall(r"(-|\d{2,}|\.)([a-o]{1})\.?$", temp_cd_filename)
        cd_path_4 = re.findall(r"-([0-9]{1})[^a-z0-9]", temp_cd_filename)
        if cd_path_1 and int(cd_path_1[0][1]) > 0:
            cd_part = cd_path_1[0][1]
        elif cd_path_2:
            if len(cd_path_2[0]) == 1 or CDChar.DIGITAL in cd_char:
                cd_part = str(int(cd_path_2[0]))
        elif cd_path_3 and CDChar.LETTER in cd_char:
            letter_list = [
                "",
                "a",
                "b",
                "c",
                "d",
                "e",
                "f",
                "g",
                "h",
                "i",
                "j",
                "k",
                "l",
                "m",
                "n",
                "o",
                "p",
                "q",
                "r",
                "s",
                "t",
                "u",
                "v",
                "w",
                "x",
                "y",
                "z",
            ]
            if cd_path_3[0][1] != "c" or CDChar.ENDC in cd_char:
                cd_part = str(letter_list.index(cd_path_3[0][1]))
        elif cd_path_4 and CDChar.MIDDLE_NUMBER in cd_char:
            cd_part = str(int(cd_path_4[0]))

        # 判断分集命名规则
        if cd_part:
            cd_name = config.cd_name
            if int(cd_part) == 0:
                cd_part = ""
            elif cd_name == 0:
                cd_part = "-cd" + str(cd_part)
            elif cd_name == 1:
                cd_part = "-CD" + str(cd_part)
            else:
                cd_part = "-" + str(cd_part)

        # 判断是否是马赛克破坏版
        umr_style = str(config.umr_style)
        if (
            "-uncensored." in file_path_str.lower()
            or "umr." in file_path_str.lower()
            or "破解" in file_path_str
            or "克破" in file_path_str
            or (umr_style and umr_style in file_path_str)
            or "-u." in file_path_str.lower()
            or "-uc." in file_path_str.lower()
        ):
            destroyed = umr_style
            mosaic = "无码破解"

        # 判断是否国产
        if not mosaic:
            if "国产" in file_path_str or "麻豆" in file_path_str or "國產" in file_path_str:
                mosaic = "国产"
            else:
                md_list = [
                    "国产",
                    "國產",
                    "麻豆",
                    "传媒",
                    "傳媒",
                    "皇家华人",
                    "皇家華人",
                    "精东",
                    "精東",
                    "猫爪影像",
                    "貓爪影像",
                    "91CM",
                    "91MS",
                    "导演系列",
                    "導演系列",
                    "MDWP",
                    "MMZ",
                    "MLT",
                    "MSM",
                    "LAA",
                    "MXJ",
                    "SWAG",
                ]
                for each in md_list:
                    if each in file_path_str:
                        mosaic = "国产"

        # 判断是否流出
        leak_style = str(config.leak_style)
        if not mosaic and (
            "流出" in file_path_str or "leaked" in file_path_str.lower() or (leak_style and leak_style in file_path_str)
        ):
            leak = leak_style
            mosaic = "无码流出"

        # 判断是否无码
        wuma_style = str(config.wuma_style)
        if not mosaic and (
            "无码" in file_path_str
            or "無碼" in file_path_str
            or "無修正" in file_path_str
            or "uncensored" in file_path_str.lower()
            or is_uncensored(movie_number)
        ):
            wuma = wuma_style
            mosaic = "无码"

        # 判断是否有码
        youma_style = config.youma_style
        if not mosaic and ("有码" in file_path_str or "有碼" in file_path_str):
            youma = youma_style
            mosaic = "有码"

        # 查找本地字幕文件
        cnword_list = config.cnword_char
        if "-C." in str(cnword_list).upper():
            cnword_list.append("-C ")
        sub_type_list = config.sub_type  # 本地字幕后缀
        for sub_type in sub_type_list:  # 查找本地字幕, 可能多个
            sub_type_chs = ".chs" + sub_type
            sub_path_chs = folder_path / (file_name + sub_type_chs)
            sub_path = folder_path / (file_name + sub_type)
            if await aiofiles.os.path.exists(sub_path_chs):
                sub_list.append(sub_type_chs)
                c_word = cnword_style  # 中文字幕影片后缀
                has_sub = True
            if await aiofiles.os.path.exists(sub_path):
                sub_list.append(sub_type)
                c_word = cnword_style  # 中文字幕影片后缀
                has_sub = True
            if file_ori_path:  # 原身路径
                sub_path2 = file_ori_path.with_suffix(sub_type)
                if await aiofiles.os.path.exists(sub_path2):
                    c_word = cnword_style  # 中文字幕影片后缀
                    has_sub = True

        # 判断路径名是否有中文字幕字符
        if not has_sub:
            cnword_list.append("-uc.")
            file_name_temp = file_name_temp.upper().replace("CD", "").replace("CARIB", "")  # 去掉cd/carib，避免-c误判
            if CDChar.LETTER in cd_char and CDChar.ENDC in cd_char:
                file_name_temp = re.sub(r"(-|\d{2,}|\.)C\.$", ".", file_name_temp)

            for each in cnword_list:
                if each.upper() in file_name_temp and "無字幕" not in file_path_str and "无字幕" not in file_path_str:
                    c_word = cnword_style  # 中文字幕影片后缀
                    has_sub = True
                    break

        # 判断nfo中是否有中文字幕、马赛克
        if (not has_sub or not mosaic) and await aiofiles.os.path.exists(nfo_old_path):
            try:
                async with aiofiles.open(nfo_old_path, encoding="utf-8") as f:
                    nfo_content = await f.read()
                if not has_sub and ">中文字幕</" in nfo_content:
                    c_word = cnword_style  # 中文字幕影片后缀
                    has_sub = True
                if not mosaic:
                    if ">无码流出</" in nfo_content or ">無碼流出</" in nfo_content:
                        leak = leak_style
                        mosaic = "无码流出"
                    elif ">无码破解</" in nfo_content or ">無碼破解</" in nfo_content:
                        destroyed = umr_style
                        mosaic = "无码破解"
                    elif ">无码</" in nfo_content or ">無碼</" in nfo_content:
                        wuma = wuma_style
                        mosaic = "无码"
                    elif ">有碼</" in nfo_content or ">有碼</" in nfo_content:
                        youma = youma_style
                        mosaic = "有码"
                    elif ">国产</" in nfo_content or ">國產</" in nfo_content:
                        youma = youma_style
                        mosaic = "国产"
                    elif ">里番</" in nfo_content or ">裏番</" in nfo_content:
                        youma = youma_style
                        mosaic = "里番"
                    elif ">动漫</" in nfo_content or ">動漫</" in nfo_content:
                        youma = youma_style
                        mosaic = "动漫"
            except Exception:
                signal.show_traceback_log(traceback.format_exc())

        if not has_sub and await aiofiles.os.path.exists(nfo_old_path):
            try:
                async with aiofiles.open(nfo_old_path, encoding="utf-8") as f:
                    nfo_content = await f.read()
                if "<genre>中文字幕</genre>" in nfo_content or "<tag>中文字幕</tag>" in nfo_content:
                    c_word = cnword_style  # 中文字幕影片后缀
                    has_sub = True
            except Exception:
                signal.show_traceback_log(traceback.format_exc())

        # 查找字幕包目录字幕文件
        subtitle_add = config.subtitle_add
        if not has_sub and copy_sub and subtitle_add:
            subtitle_folder = config.subtitle_folder
            subtitle_add = config.subtitle_add
            if subtitle_add and subtitle_folder:  # 复制字幕开
                for sub_type in sub_type_list:
                    sub_path_1 = os.path.join(subtitle_folder, (movie_number + cd_part + sub_type))
                    sub_path_2 = os.path.join(subtitle_folder, file_name + sub_type)
                    sub_file_name = file_name + sub_type
                    if config.subtitle_add_chs:
                        sub_file_name = file_name + ".chs" + sub_type
                        sub_type = ".chs" + sub_type
                    sub_new_path = folder_path / sub_file_name
                    for sub_path in (sub_path_1, sub_path_2):
                        if await aiofiles.os.path.exists(sub_path):
                            await copy_file_async(sub_path, sub_new_path)
                            LogBuffer.log().write(f"\n\n 🍉 Sub file '{sub_file_name}' copied successfully! ")
                            sub_list.append(sub_type)
                            c_word = cnword_style  # 中文字幕影片后缀
                            has_sub = True
                            break

        file_show_name = movie_number
        suffix_sort_list = config.suffix_sort
        for each in suffix_sort_list:
            if each == "moword":
                file_show_name += destroyed + leak + wuma + youma
            elif each == "cnword":
                file_show_name += c_word
        file_show_name += cd_part

    except Exception:
        signal.show_traceback_log(file_path)
        signal.show_traceback_log(traceback.format_exc())
        signal.show_log_text(traceback.format_exc())
        LogBuffer.log().write("\n" + str(file_path))
        LogBuffer.log().write("\n" + traceback.format_exc())

    return FileInfo(
        number=movie_number,
        letters=get_number_letters(movie_number),
        has_sub=has_sub,
        c_word=c_word,
        cd_part=cd_part,
        destroyed=destroyed,
        leak=leak,
        wuma=wuma,
        youma=youma,
        mosaic=mosaic,
        file_path=Path(file_path),
        folder_path=folder_path,
        file_name=file_name,
        file_ex=file_ex,
        sub_list=sub_list,
        file_show_name=file_show_name,
        file_show_path=Path(file_show_path),
        short_number=optional_data.get("short_number", ""),
        appoint_number=optional_data.get("appoint_number", ""),
        appoint_url=optional_data.get("appoint_url", ""),
        website_name=optional_data.get("website_name", ""),
        definition="",
        codec="",
    )
