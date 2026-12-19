import time
import traceback
from io import StringIO
from pathlib import Path

import aiofiles
import aiofiles.os
from lxml import etree

from ..config.enums import (
    DownloadableFile,
    KeepableFile,
    NfoInclude,
    OutlineShow,
    Website,
)
from ..config.models import Config
from ..models.log_buffer import LogBuffer
from ..models.types import CrawlersResult, FileInfo
from ..runtime import current_runtime
from ..utils import get_used_time
from ..utils.file import delete_file_async
from ..utils.xml import escape_cdata, escape_xml_text, is_valid_xml_element_name
from .actor_thumbs import ActorThumbs
from .nfo_cast import (
    _nfo_actors,
)
from .nfo_cast import (
    missing_nfo_fields as missing_nfo_fields,
)
from .nfo_cast import (
    prepare_actor_thumbs as prepare_actor_thumbs,
)
from .nfo_reader import get_nfo_data as get_nfo_data
from .nfo_reader import restore_missing_outline as restore_missing_outline
from .utils import render_name_template


async def write_nfo(
    file_info: FileInfo,
    data: CrawlersResult,
    nfo_file: Path,
    output_dir: Path,
    update=False,
    portraits: ActorThumbs | None = None,
    *,
    prepared_thumbs: dict[str, str] | None = None,
    config: Config | None = None,
) -> bool:
    deps = current_runtime()
    if config is None:
        config = deps.config
    start_time = time.time()
    download_files = config.download_files
    keep_files = config.keep_files
    outline_show = config.outline_format

    if not update:
        # 不写nfo
        # 不下载，不保留时
        if DownloadableFile.NFO not in download_files:
            if KeepableFile.NFO not in keep_files and await aiofiles.os.path.exists(nfo_file):
                await delete_file_async(nfo_file)
            return True

        LogBuffer.log().write(f"\n 🍀 Nfo done! (old)({get_used_time(start_time)}s)")
        return True

    if config.main_mode == 3 or config.main_mode == 4:
        nfo_title_template = config.update_titletemplate
    else:
        nfo_title_template = config.naming_media

    rep = escape_xml_text

    originalplot = rep(data.originalplot)
    originaltitle = rep(data.originaltitle)
    outline = rep(data.outline)
    publisher = rep(data.publisher)
    series = rep(data.series)
    studio = rep(data.studio)
    title = rep(data.title)

    show_4k = False
    show_cnword = False
    show_moword = False
    # 获取在媒体文件中显示的规则，不需要过滤Windows异常字符
    should_escape_result = False
    nfo_title, *_ = render_name_template(
        nfo_title_template,
        file_info,
        data,
        show_4k,
        show_cnword,
        show_moword,
        should_escape_result,
        config=config,
    )
    nfo_title = rep(nfo_title)

    # 获取字段
    nfo_include_new = config.nfo_include_new
    cd_part = file_info.cd_part
    cover = data.thumb
    directors = data.directors
    number = data.number
    poster = data.poster
    release = data.release
    runtime = data.runtime
    tags = data.tags
    trailer = data.trailer
    year = data.year

    try:
        if not await aiofiles.os.path.exists(output_dir):
            await aiofiles.os.makedirs(output_dir)

        code = StringIO()
        print('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>', file=code)
        print("<movie>", file=code)

        # 输出剧情简介
        if outline:
            outline = outline.replace("\n", "<br>")
            if originalplot and originalplot != outline:
                if OutlineShow.SHOW_ZH_JP in outline_show:
                    outline += f"<br>  <br>{originalplot}"
                elif OutlineShow.SHOW_JP_ZH in outline_show:
                    outline = f"{originalplot}<br>  <br>{outline}"
                outline_from = data.outline_from.capitalize().replace("Youdao", "有道").replace("Llm", "LLM")
                if OutlineShow.SHOW_FROM in outline_show and outline_from:
                    outline += f"<br>  <br>由 {outline_from} 提供翻译"
            if NfoInclude.OUTLINE_NO_CDATA in nfo_include_new:
                temp_outline = outline.replace("<br>", "")
                if NfoInclude.PLOT_ in nfo_include_new:
                    print(f"  <plot>{temp_outline}</plot>", file=code)
                if NfoInclude.OUTLINE in nfo_include_new:
                    print(f"  <outline>{temp_outline}</outline>", file=code)
            else:
                if NfoInclude.PLOT_ in nfo_include_new:
                    print("  <plot><![CDATA[" + escape_cdata(outline) + "]]></plot>", file=code)
                if NfoInclude.OUTLINE in nfo_include_new:
                    print("  <outline><![CDATA[" + escape_cdata(outline) + "]]></outline>", file=code)

        # 输出日文剧情简介
        if originalplot and NfoInclude.ORIGINALPLOT in nfo_include_new:
            originalplot = originalplot.replace("\n", "<br>")
            if NfoInclude.OUTLINE_NO_CDATA in nfo_include_new:
                temp_originalplot = originalplot.replace("<br>", "")
                print(f"  <originalplot>{temp_originalplot}</originalplot>", file=code)
            else:
                print("  <originalplot><![CDATA[" + escape_cdata(originalplot) + "]]></originalplot>", file=code)

        # 输出发行日期
        if release:
            nfo_tagline = rep(config.nfo_tagline.replace("release", release))
            if nfo_tagline:
                print("  <tagline>" + nfo_tagline + "</tagline>", file=code)
            if NfoInclude.PREMIERED in nfo_include_new:
                print("  <premiered>" + release + "</premiered>", file=code)
            if NfoInclude.RELEASEDATE in nfo_include_new:
                print("  <releasedate>" + release + "</releasedate>", file=code)
            if NfoInclude.RELEASE_ in nfo_include_new:
                print("  <release>" + release + "</release>", file=code)

        # 输出番号
        print("  <num>" + number + "</num>", file=code)

        # 输出标题
        if cd_part and NfoInclude.TITLE_CD in nfo_include_new:
            nfo_title += " " + cd_part[1:].upper()
        print("  <title>" + nfo_title + "</title>", file=code)

        # 输出原标题
        if NfoInclude.ORIGINALTITLE in nfo_include_new:
            if number != title:
                print("  <originaltitle>" + number + " " + originaltitle + "</originaltitle>", file=code)
            else:
                print("  <originaltitle>" + originaltitle + "</originaltitle>", file=code)

        # 输出类标题
        if NfoInclude.SORTTITLE in nfo_include_new:
            if cd_part:
                originaltitle += " " + cd_part[1:].upper()
            if number != title:
                print("  <sorttitle>" + number + " " + originaltitle + "</sorttitle>", file=code)
            else:
                print("  <sorttitle>" + number + "</sorttitle>", file=code)

        # 输出国家和分级
        country = data.country

        # 输出家长分级
        if NfoInclude.MPAA in nfo_include_new:
            if country == "JP":
                print("  <mpaa>JP-18+</mpaa>", file=code)
            else:
                print("  <mpaa>NC-17</mpaa>", file=code)

        # 输出自定义分级
        if NfoInclude.CUSTOMRATING in nfo_include_new:
            if country == "JP":
                print("  <customrating>JP-18+</customrating>", file=code)
            else:
                print("  <customrating>NC-17</customrating>", file=code)

        # 输出国家
        if NfoInclude.COUNTRY in nfo_include_new:
            print(f"  <countrycode>{country}</countrycode>", file=code)
            print(f"  <country>{country}</country>", file=code)

        if NfoInclude.ACTOR in nfo_include_new:
            actors = _nfo_actors(data, config)
            thumbs = prepared_thumbs
            if thumbs is None:
                thumbs = await prepare_actor_thumbs(data, output_dir, portraits, config=config)
            for name in actors:
                print("  <actor>", file=code)
                print("    <name>" + rep(name) + "</name>", file=code)
                print("    <type>Actor</type>", file=code)
                if thumbs.get(name):
                    print("    <thumb>" + rep(thumbs[name]) + "</thumb>", file=code)
                print("  </actor>", file=code)

        # 输出导演
        if NfoInclude.DIRECTOR in nfo_include_new:
            for name in directors:
                print("  <director>" + rep(name) + "</director>", file=code)

        # 输出公众评分、影评人评分
        try:
            if data.score:
                score = float(data.score)
                if NfoInclude.SCORE in nfo_include_new:
                    print("  <rating>" + str(score) + "</rating>", file=code)
                if NfoInclude.CRITICRATING in nfo_include_new:
                    print("  <criticrating>" + str(int(score * 10)) + "</criticrating>", file=code)
        except Exception:
            print(traceback.format_exc())

        # 输出我想看人数
        try:
            if data.wanted and NfoInclude.WANTED in nfo_include_new:
                print("  <votes>" + data.wanted + "</votes>", file=code)
        except Exception:
            pass

        # 输出年代
        if str(year) and NfoInclude.YEAR in nfo_include_new:
            print("  <year>" + str(year) + "</year>", file=code)

        # 输出时长
        if str(runtime) and NfoInclude.RUNTIME in nfo_include_new:
            print("  <runtime>" + str(runtime).replace(" ", "") + "</runtime>", file=code)

        # 输出合集(使用演员)
        if NfoInclude.ACTOR_SET in nfo_include_new:
            for name in data.actors:
                print("  <set>", file=code)
                print("    <name>" + rep(name) + "</name>", file=code)
                print("  </set>", file=code)

        # 输出合集(使用系列)
        if NfoInclude.SERIES_SET in nfo_include_new and series:
            print("  <set>", file=code)
            print("    <name>" + series + "</name>", file=code)
            print("  </set>", file=code)

        # 输出系列
        if series and NfoInclude.SERIES in nfo_include_new:
            print("  <series>" + series + "</series>", file=code)

        # 输出片商/制作商
        if studio:
            if NfoInclude.STUDIO in nfo_include_new:
                print("  <studio>" + studio + "</studio>", file=code)
            if NfoInclude.MAKER in nfo_include_new:
                print("  <maker>" + studio + "</maker>", file=code)

        # 输出发行商 label（厂牌/唱片公司） publisher（发行商）
        if publisher:
            if NfoInclude.PUBLISHER in nfo_include_new:
                print("  <publisher>" + publisher + "</publisher>", file=code)
            if NfoInclude.LABEL in nfo_include_new:
                print("  <label>" + publisher + "</label>", file=code)

        # 输出 tag
        if NfoInclude.TAG in nfo_include_new:
            for t in tags:
                if t:
                    print("  <tag>" + rep(t) + "</tag>", file=code)

        # 输出 genre
        if NfoInclude.GENRE in nfo_include_new:
            for t in tags:
                if t:
                    print("  <genre>" + rep(t) + "</genre>", file=code)

        # 输出封面地址
        if poster and NfoInclude.POSTER in nfo_include_new:
            print("  <poster>" + rep(poster) + "</poster>", file=code)

        # 输出背景地址
        if cover and NfoInclude.COVER in nfo_include_new:
            print("  <cover>" + rep(cover) + "</cover>", file=code)

        # 输出预告片
        if trailer and NfoInclude.TRAILER in nfo_include_new:
            print("  <trailer>" + rep(trailer) + "</trailer>", file=code)

        # external id
        if data.fanza_id:
            print(f'  <uniqueid type="fanza">{rep(data.fanza_id)}</uniqueid>', file=code)
        for site, u in data.external_ids.items():
            if u:
                safe_id = rep(str(u))
                provider_tag = f"{site.value}id"
                if is_valid_xml_element_name(provider_tag):
                    print(f"  <{provider_tag}>{safe_id}</{provider_tag}>", file=code)
                print(f'  <uniqueid type="{site.value}">{safe_id}</uniqueid>', file=code)
        # 没有时使用搜索关键词填充 javdbsearchid # todo 允许配置其他网站的后备字段, 允许控制是否输出该字段
        if not data.external_ids.get(Website.JAVDB):
            print(f"  <javdbsearchid>{number}</javdbsearchid>", file=code)

        print("</movie>", file=code)

        nfo_content = code.getvalue()
        etree.fromstring(nfo_content.encode("UTF-8"))
        await delete_file_async(nfo_file)  # 避免115出现重复文件
        async with aiofiles.open(nfo_file, "w", encoding="UTF-8") as f:
            await f.write(nfo_content)
            LogBuffer.log().write(f"\n 🍀 Nfo done! (new)({get_used_time(start_time)}s)")
            return True

    except Exception as e:
        LogBuffer.log().write(f"\n 🔴 Nfo failed! \n     {str(e)}")
        deps.events.show_traceback_log(traceback.format_exc())
        deps.events.show_log_text(traceback.format_exc())
        return False
