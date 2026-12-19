"""按文件类别、厂牌及字段优先级生成来源计划，不发起网络请求。"""

import re
from typing import TYPE_CHECKING

from ..config.enums import Language, Website
from ..gen.field_enums import CrawlerResultFields
from ..manual import ManualConfig
from ..models.types import CrawlerInput, CrawlTask

if TYPE_CHECKING:
    from ..config.models import Config


type FieldPlan = dict[CrawlerResultFields, tuple[list[Website], Language]]


def route(config: "Config", task: CrawlTask) -> Website | set[Website]:
    """只对本次请求的副本规范化番号与分类，保留原文件信息。"""
    number = task.number
    path = str(task.file_path or "").lower()
    if (
        task.mosaic in ("国产", "國產")
        or (re.search(r"([^A-Z]|^)MD[A-Z-]*\d{4,}", number) and "MDVR" not in number)
        or re.search(r"MKY-[A-Z]+-\d{3,}", number)
        or re.fullmatch(r"IDG[-_ ]?\d{3,}", number, re.I)
    ):
        task.mosaic = "国产"
        return config.website_guochan
    if number.upper().startswith("KIN8"):
        return Website.KIN8
    if number.upper().startswith("DLID"):
        return Website.GETCHU
    if "getchu" in path or "里番" in path or "裏番" in path:
        return Website.GETCHU_DMM
    if "mywife" in path:
        return Website.MYWIFE
    if "FC2" in number.upper():
        if not re.search(r"\d{5,}", number):
            raise ValueError(f"未识别的 FC2 番号: {number}")
        return config.website_fc2
    if re.search(r"[^.]+\.\d{2}\.\d{2}\.\d{2}", number) or ("欧美" in path and "东欧美" not in path):
        return config.website_oumei
    if task.mosaic in ("无码", "無碼"):
        return config.website_wuma
    if task.short_number or "SIRO" in number.upper():
        return config.website_suren
    if match := re.fullmatch(r"([a-zA-Z]{2,})00(\d{3,})", number):
        if Website.DMM in config.website_youma:
            return {Website.DMM}
        task.number = f"{match[1].upper()}-{match[2]}"
    return config.website_youma


def eligible_sites(task_input: CrawlerInput, type_sites: set[Website]) -> set[Website]:
    # 片商专站只查询本厂牌，手动指定单站仍可直接刮削。
    number = task_input.number.upper()
    if not number.startswith("DLD"):
        type_sites = type_sites - {Website.DAHLIA}
    if not number.startswith("FA"):
        type_sites = type_sites - {Website.FANTASTICA}

    return type_sites


def speed_sites(config: "Config", type_sites: set[Website]) -> list[Website]:
    # 速度模式只取一个站点的整份结果。分类组是集合，按标题优先级稳定排序。
    order = config.get_field_config(CrawlerResultFields.TITLE).site_prority
    candidates = dict.fromkeys([*order, *sorted(type_sites)])
    sites = [
        s for s in candidates if s in type_sites and s not in (Website.VOICEAVI, Website.JAVCODEWIKI, Website.KOYOICHI)
    ]
    return sites


def field_plan(config: "Config", type_sites: set[Website]) -> FieldPlan:
    plan = {}
    for field in ManualConfig.REDUCED_FIELDS:
        item = config.get_field_config(field)
        plan[field] = ([site for site in item.site_prority if site in type_sites], item.language)
    return plan
