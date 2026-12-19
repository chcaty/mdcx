import re
from pathlib import Path

import aiofiles
import aiofiles.os
from lxml import etree

from ..config.enums import (
    Language,
    ReadMode,
)
from ..config.models import Config
from ..gen.field_enums import CrawlerResultFields
from ..manual import ManualConfig
from ..models.log_buffer import LogBuffer
from ..models.types import CrawlersResult, OtherInfo
from ..number import get_number_letters
from ..runtime import current_runtime
from ..utils.language import is_japanese


async def restore_missing_outline(data: CrawlersResult, video: Path, *, config: Config | None = None) -> None:
    """仅从同名且明确标注相同番号的 NFO 恢复简介，不采用其它外部字段。"""
    if config is None:
        config = current_runtime().config
    if data.outline or not data.number or not config.get_field_config(CrawlerResultFields.OUTLINE).site_prority:
        return
    if data.originalplot:
        data.outline = data.originalplot
        data.outline_from = data.field_sources.get(CrawlerResultFields.ORIGINALPLOT, "")
        return
    path = video.with_suffix(".nfo")
    try:
        if await aiofiles.os.path.islink(path) or not await aiofiles.os.path.isfile(path):
            return
        async with aiofiles.open(path, "rb") as stream:
            content = await stream.read(2 * 1024 * 1024 + 1)
        if len(content) > 2 * 1024 * 1024:
            return
        root = etree.fromstring(content, etree.XMLParser(resolve_entities=False, no_network=True))
        if root.tag != "movie" or root.getroottree().docinfo.doctype or len(root.findall("num")) != 1:
            return
        if root.findtext("num", "").strip().casefold() != data.number.strip().casefold():
            return
        original = root.findtext("originalplot", "").strip()
        plot = original or root.findtext("plot", "").strip() or root.findtext("outline", "").strip()
        if plot:
            data.outline = plot
            data.outline_from = "local"
            if original:
                data.originalplot = original
                data.field_sources[CrawlerResultFields.ORIGINALPLOT] = "local"
            LogBuffer.log().write("\n 联网未取得简介，已从同番号 NFO 恢复")
    except (OSError, etree.XMLSyntaxError):
        LogBuffer.log().write("\n 本地 NFO 无法读取，跳过简介恢复")


async def get_nfo_data(
    file_path: Path, movie_number: str, *, config: Config | None = None
) -> tuple[CrawlersResult | None, OtherInfo | None]:
    deps = current_runtime()
    if config is None:
        config = deps.config
    local_nfo_path = file_path.with_suffix(".nfo")
    local_nfo_name = local_nfo_path.name
    file_folder = file_path.parent
    json_data = CrawlersResult.empty()
    json_data.field_sources = dict.fromkeys(CrawlerResultFields, "local")

    if not await aiofiles.os.path.exists(local_nfo_path):
        LogBuffer.error().write("nfo文件不存在")
        json_data.outline = file_path.name
        json_data.tag = str(file_path)
        return None, None

    async with aiofiles.open(local_nfo_path, encoding="utf-8") as f:
        content = await f.read()
        content = content.replace("<![CDATA[", "").replace("]]>", "")

    parser = etree.HTMLParser(encoding="utf-8")
    xml_nfo = etree.HTML(content.encode("utf-8"), parser)

    title = "".join(xml_nfo.xpath("//title/text()"))
    # 获取不到标题，表示xml错误，重新刮削
    if not title:
        LogBuffer.error().write("nfo文件损坏")
        json_data.outline = file_path.name
        json_data.tag = str(file_path)
        return None, None
    title = re.sub(r" (CD)?\d{1}$", "", title)

    # 获取其他数据
    originaltitle = "".join(xml_nfo.xpath("//originaltitle/text()"))
    number = "".join(xml_nfo.xpath("//num/text()"))
    if not number:
        number = movie_number
    letters = get_number_letters(number)
    title = title.replace(number + " ", "").strip()
    originaltitle = originaltitle.replace(number + " ", "").strip()
    originaltitle_amazon = originaltitle
    if originaltitle:
        for key, value in ManualConfig.SPECIAL_WORD.items():
            originaltitle_amazon = originaltitle_amazon.replace(value, key)
    actor = ",".join(xml_nfo.xpath("//actor/name/text()"))
    for node in xml_nfo.xpath("//actor[name and thumb]"):
        name = node.xpath("normalize-space(name)")
        thumb = node.xpath("normalize-space(thumb)")
        if name and thumb:
            json_data.actor_thumbs[name] = thumb
    originalplot = "".join(xml_nfo.xpath("//originalplot/text()"))
    outline = ""
    temp_outline = re.findall(r"<plot>(.+)</plot>", content)
    if not temp_outline:
        temp_outline = re.findall(r"<outline>(.+)</outline>", content)
    if temp_outline:
        outline = temp_outline[0]
        if "<br>  <br>" in outline:
            temp_from = re.findall(r"<br>  <br>由 .+ 提供翻译", outline)
            if temp_from:
                outline = outline.replace(temp_from[0], "")
                json_data.outline_from = temp_from[0].replace("<br>  <br>由 ", "").replace(" 提供翻译", "")
            outline = outline.replace(originalplot, "").replace("<br>  <br>", "")
    tag = ",".join(xml_nfo.xpath("//tag/text()"))
    release = "".join(xml_nfo.xpath("//release/text()"))
    if not release:
        release = "".join(xml_nfo.xpath("//releasedate/text()"))
    if not release:
        release = "".join(xml_nfo.xpath("//premiered/text()"))
    if release:
        release = release.replace("/", "-").strip(". ")
        if len(release) < 10:
            release_list = re.findall(r"(\d{4})-(\d{1,2})-(\d{1,2})", release)
            if release_list:
                r_year, r_month, r_day = release_list[0]
                r_month = "0" + r_month if len(r_month) == 1 else r_month
                r_day = "0" + r_day if len(r_day) == 1 else r_day
                release = r_year + "-" + r_month + "-" + r_day
    json_data.release = release
    year = "".join(xml_nfo.xpath("//year/text()"))
    runtime = "".join(xml_nfo.xpath("//runtime/text()"))
    score = "".join(xml_nfo.xpath("//rating/text()"))
    if not score:
        score = "".join(xml_nfo.xpath("//rating/text()"))
        if score:
            score = str(int(score) / 10)
    series = "".join(xml_nfo.xpath("//series/text()"))
    director = ",".join(xml_nfo.xpath("//director/text()"))
    studio = "".join(xml_nfo.xpath("//studio/text()"))
    if not studio:
        studio = "".join(xml_nfo.xpath("//maker/text()"))
    publisher = "".join(xml_nfo.xpath("//publisher/text()"))
    if not publisher:
        publisher = "".join(xml_nfo.xpath("//label/text()"))
    cover = "".join(xml_nfo.xpath("//cover/text()")).replace("&amp;", "&")
    poster = "".join(xml_nfo.xpath("//poster/text()")).replace("&amp;", "&")
    trailer = "".join(xml_nfo.xpath("//trailer/text()")).replace("&amp;", "&")
    wanted = "".join(xml_nfo.xpath("//votes/text()"))

    # 判断马赛克
    if "国产" in tag or "國產" in tag:
        json_data.mosaic = "国产"
    elif "破解" in tag:
        json_data.mosaic = "无码破解"
    elif "有码" in tag or "有碼" in tag:
        json_data.mosaic = "有码"
    elif "流出" in tag:
        json_data.mosaic = "流出"
    elif "无码" in tag or "無碼" in tag or "無修正" in tag:
        json_data.mosaic = "无码"
    elif "里番" in tag or "裏番" in tag:
        json_data.mosaic = "里番"
    elif "动漫" in tag or "動漫" in tag:
        json_data.mosaic = "动漫"

    # 获取只有标签的标签（因为启用字段翻译后，会再次重复添加字幕、演员、发行、系列等字段）
    replace_keys = set(filter(None, ["：", ":"] + re.split(r"[,，]", actor)))
    temp_tag_list = list(filter(None, re.split(r"[,，]", tag.replace("中文字幕", ""))))
    only_tag_list = temp_tag_list.copy()
    for each_tag in temp_tag_list:
        for each_key in replace_keys:
            if each_key in each_tag:
                only_tag_list.remove(each_tag)
                break
    tag_only = ",".join(only_tag_list)

    # 获取本地图片路径
    poster_path_1 = file_path.with_name(file_path.stem + "-poster.jpg")
    poster_path_2 = file_folder / "poster.jpg"
    thumb_path_1 = file_path.with_name(file_path.stem + "-thumb.jpg")
    thumb_path_2 = file_folder / "thumb.jpg"
    fanart_path_1 = file_path.with_name(file_path.stem + "-fanart.jpg")
    fanart_path_2 = file_folder / "fanart.jpg"
    if await aiofiles.os.path.isfile(poster_path_1):
        poster_path = poster_path_1
    elif await aiofiles.os.path.isfile(poster_path_2):
        poster_path = poster_path_2
    else:
        poster_path = None
    if await aiofiles.os.path.isfile(thumb_path_1):
        thumb_path = thumb_path_1
    elif await aiofiles.os.path.isfile(thumb_path_2):
        thumb_path = thumb_path_2
    else:
        thumb_path = None
    if await aiofiles.os.path.isfile(fanart_path_1):
        fanart_path = fanart_path_1
    elif await aiofiles.os.path.isfile(fanart_path_2):
        fanart_path = fanart_path_2
    else:
        fanart_path = None

    # 返回数据
    json_data.title = title
    if (
        config.get_field_config(CrawlerResultFields.TITLE).language == Language.JP
        and ReadMode.READ_UPDATE_NFO in config.read_mode
        and originaltitle
    ):
        json_data.title = originaltitle
    json_data.originaltitle = originaltitle
    if is_japanese(originaltitle):
        json_data.originaltitle_amazon = originaltitle
        if actor:
            json_data.actor_amazon = actor.split(",")
    json_data.number = number
    json_data.letters = letters
    json_data.fanza_id = xml_nfo.xpath('normalize-space(//uniqueid[@type="fanza"])')
    json_data.actor = actor
    json_data.all_actor = actor
    json_data.outline = outline
    if (
        config.get_field_config(CrawlerResultFields.OUTLINE).language == Language.JP
        and ReadMode.READ_UPDATE_NFO in config.read_mode
        and originalplot
    ):
        json_data.outline = originalplot
    json_data.originalplot = originalplot
    json_data.tag = tag
    if ReadMode.READ_UPDATE_NFO in config.read_mode:
        json_data.tag = tag_only
    json_data.release = release
    json_data.year = year
    json_data.runtime = runtime
    json_data.score = score
    json_data.director = director
    json_data.series = series
    json_data.studio = studio
    json_data.publisher = publisher
    # json_data.website = website
    json_data.thumb = cover
    if cover:
        json_data.thumb_list.append(("local", cover))
    json_data.poster = poster
    json_data.trailer = trailer
    json_data.wanted = wanted
    info = OtherInfo.empty()
    info.poster_path = poster_path
    info.thumb_path = thumb_path
    info.fanart_path = fanart_path
    LogBuffer.log().write(f"\n 📄 [NFO] {local_nfo_name}")
    deps.events.show_traceback_log(f"{number} {json_data.mosaic}")
    return json_data, info
