import os
import re
from pathlib import Path

from ..config.enums import MarkType
from ..config.models import Config
from ..models.log_buffer import LogBuffer
from ..models.types import CrawlersResult, FileInfo
from ..utils import nfd2c, split_path
from .pipeline import OutputPaths
from .utils import render_name_template


def _get_folder_path(
    success_folder: Path, file_info: FileInfo, res: CrawlersResult, config: Config
) -> tuple[Path, str]:
    folder_name: str = config.folder_name.replace("\\", "/")  # 设置-命名-视频目录名
    folder_path = file_info.file_path.parent

    # 更新模式 或 读取模式
    if config.main_mode == 3 or config.main_mode == 4:
        if config.update_mode == "c":
            folder_name = folder_path.name
            return folder_path, folder_name
        elif "bc" in config.update_mode:
            folder_name = config.update_b_folder
            success_folder = folder_path.parent
            if "a" in config.update_mode:
                success_folder = success_folder.parent
                folder_name = str(Path(config.update_a_folder) / config.update_b_folder).replace("\\", "/").strip("/")
        elif config.update_mode == "d":
            folder_name = config.update_d_folder
            success_folder = folder_path

    # 正常模式 或 整理模式
    else:
        # 关闭软链接，并且成功后移动文件关时，使用原来文件夹
        if config.soft_link == 0 and not config.success_file_move:
            return folder_path, folder_name

    # 当根据刮削模式得到的视频目录名为空时，使用成功输出目录
    if not folder_name:
        return success_folder, ""

    show_4k = MarkType.HD in config.mark_type
    show_cnword = config.folder_cnword
    show_moword = MarkType.SUB in config.mark_type
    should_escape_result = True
    folder_new_name, folder_name, number, originaltitle, outline, title = render_name_template(
        folder_name,
        file_info,
        res,
        show_4k,
        show_cnword,
        show_moword,
        should_escape_result,
        config=config,
    )

    # 去除各种乱七八糟字符后，文件夹名为空时，使用number显示
    folder_name_temp = re.sub(r'[\\/:*?"<>|\r\n]+', "", folder_new_name)
    folder_name_temp = folder_name_temp.replace("//", "/").replace("--", "-").strip("-")
    if not folder_name_temp:
        folder_new_name = number

    # 判断文件夹名长度，超出长度时，截短标题名
    folder_name_max = int(config.folder_name_max)
    if len(folder_new_name) > folder_name_max:
        cut_index = folder_name_max - len(folder_new_name)
        if "originaltitle" in folder_name:
            LogBuffer.log().write(
                f"\n 💡 当前目录名长度：{len(folder_new_name)}，最大允许长度：{folder_name_max}，目录命名时将去除原标题后{abs(cut_index)}个字符!"
            )
            folder_new_name = folder_new_name.replace(originaltitle, originaltitle[0:cut_index])
        elif "title" in folder_name:
            LogBuffer.log().write(
                f"\n 💡 当前目录名长度：{len(folder_new_name)}，最大允许长度：{folder_name_max}，目录命名时将去除标题后{abs(cut_index)}个字符!"
            )
            folder_new_name = folder_new_name.replace(title, title[0:cut_index])
        elif "outline" in folder_name:
            LogBuffer.log().write(
                f"\n 💡 当前目录名长度：{len(folder_new_name)}，最大允许长度：{folder_name_max}，目录命名时将去除简介后{abs(cut_index)}个字符!"
            )
            folder_new_name = folder_new_name.replace(outline, outline[0:cut_index])

    # 替换一些字符
    folder_new_name = folder_new_name.replace("--", "-").strip("-").strip("- .")

    # 用在保存文件时的名字，需要过滤window异常字符 特殊字符
    folder_new_name = re.sub(r'[\\:*?"<>|\r\n]+', "", folder_new_name).strip(" /")

    # 过滤文件夹名字前后的空格
    folder_new_name = folder_new_name.replace(" /", "/").replace(" \\", "\\").replace("/ ", "/").replace("\\ ", "\\")

    # 日文浊音转换（mac的坑,osx10.12以下使用nfd）
    folder_new_name = nfd2c(folder_new_name)

    return success_folder / folder_new_name, folder_new_name


def _generate_file_name(cd_part, file_info: FileInfo, res: CrawlersResult, config: Config) -> str:
    file_path = file_info.file_path
    file_full_name = split_path(file_path)[1]
    file_name, file_ex = os.path.splitext(file_full_name)

    # 如果成功后不重命名，则返回原来名字
    if not config.success_file_rename:
        return file_name

    # 更新模式 或 读取模式
    if config.main_mode == 3 or config.main_mode == 4:
        file_name_template = config.update_c_filetemplate
    # 正常模式 或 整理模式
    else:
        file_name_template = config.naming_file

    # 获取文件信息
    show_4k = MarkType.HD in config.mark_type
    show_cnword = config.file_cnword
    show_moword = MarkType.SUB in config.mark_type
    should_escape_result = True
    file_name, file_name_template, number, originaltitle, outline, title = render_name_template(
        file_name_template,
        file_info,
        res,
        show_4k,
        show_cnword,
        show_moword,
        should_escape_result,
        config=config,
    )

    file_name += cd_part

    # 去除各种乱七八糟字符后，文件名为空时，使用number显示
    file_name_temp = re.sub(r'[\\/:*?"<>|\r\n]+', "", file_name)
    file_name_temp = file_name_temp.replace("//", "/").replace("--", "-").strip("-")
    if not file_name_temp:
        file_name = number

    # 插入防屏蔽字符（115）
    prevent_char = config.prevent_char
    if prevent_char:
        file_char_list = list(file_name)
        file_name = prevent_char.join(file_char_list)

    # 判断文件名长度，超出长度时，截短文件名
    file_name_max = int(config.file_name_max)
    if len(file_name) > file_name_max:
        cut_index = file_name_max - len(file_name) - len(file_ex)

        # 如果没有防屏蔽字符，截短标题或者简介，这样不影响其他字段阅读
        if not prevent_char:
            if "originaltitle" in file_name_template:
                LogBuffer.log().write(
                    f"\n 💡 当前文件名长度：{len(file_name)}，最大允许长度：{file_name_max}，文件命名时将去除原标题后{abs(cut_index)}个字符!"
                )
                file_name = file_name.replace(originaltitle, originaltitle[:cut_index])
            elif "title" in file_name_template:
                LogBuffer.log().write(
                    f"\n 💡 当前文件名长度：{len(file_name)}，最大允许长度：{file_name_max}，文件命名时将去除标题后{abs(cut_index)}个字符!"
                )
                file_name = file_name.replace(title, title[:cut_index])
            elif "outline" in file_name_template:
                LogBuffer.log().write(
                    f"\n 💡 当前文件名长度：{len(file_name)}，最大允许长度：{file_name_max}，文件命名时将去除简介后{abs(cut_index)}个字符!"
                )
                file_name = file_name.replace(outline, outline[:cut_index])

        # 加了防屏蔽字符，直接截短
        else:
            file_name = file_name[:cut_index]

    # 替换一些字符
    file_name = file_name.replace("//", "/").replace("--", "-").strip("-")

    # 用在保存文件时的名字，需要过滤window异常字符 特殊字符
    file_name = re.sub(r'[\\/:*?"<>|\r\n]+', "", file_name).strip()

    # 过滤文件名字前后的空格
    file_name = file_name.replace(" /", "/").replace(" \\", "\\").replace("/ ", "/").replace("\\ ", "\\").strip()

    # 日文浊音转换（mac的坑,osx10.12以下使用nfd）
    file_name = nfd2c(file_name)

    return file_name


def get_output_name(
    file_info: FileInfo, json_data: CrawlersResult, success_folder: Path, file_ex: str, *, config: Config
) -> OutputPaths:
    # =====================================================================================更新输出文件夹名
    folder_new_path, folder_name = _get_folder_path(success_folder, file_info, json_data, config)
    # =====================================================================================更新实体文件命名规则
    naming_rule = _generate_file_name(file_info.cd_part, file_info, json_data, config)
    # =====================================================================================生成文件和nfo新路径
    file_new_name = naming_rule + file_ex.lower()
    nfo_new_name = naming_rule + ".nfo"
    file_new_path = folder_new_path / file_new_name
    nfo_new_path = folder_new_path / nfo_new_name
    # =====================================================================================生成图片下载路径
    poster_new_name = naming_rule + "-poster.jpg"
    thumb_new_name = naming_rule + "-thumb.jpg"
    fanart_new_name = naming_rule + "-fanart.jpg"
    poster_new_path_with_filename = folder_new_path / poster_new_name
    thumb_new_path_with_filename = folder_new_path / thumb_new_name
    fanart_new_path_with_filename = folder_new_path / fanart_new_name
    # =====================================================================================生成图片最终路径
    # 如果图片命名规则不加文件名并且视频目录不为空
    if config.pic_simple_name and folder_name:
        poster_final_name = "poster.jpg"
        thumb_final_name = "thumb.jpg"
        fanart_final_name = "fanart.jpg"
    else:
        poster_final_name = naming_rule + "-poster.jpg"
        thumb_final_name = naming_rule + "-thumb.jpg"
        fanart_final_name = naming_rule + "-fanart.jpg"
    poster_final_path = folder_new_path / poster_final_name
    thumb_final_path = folder_new_path / thumb_final_name
    fanart_final_path = folder_new_path / fanart_final_name

    return OutputPaths(
        folder_new_path,
        file_new_path,
        nfo_new_path,
        poster_new_path_with_filename,
        thumb_new_path_with_filename,
        fanart_new_path_with_filename,
        naming_rule,
        poster_final_path,
        thumb_final_path,
        fanart_final_path,
    )
