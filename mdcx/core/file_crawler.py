import re
from collections.abc import AsyncIterator, Callable
from dataclasses import replace
from itertools import chain
from typing import TYPE_CHECKING

from ..config.enums import DownloadableFile, Language, Website
from ..gen.field_enums import CrawlerResultFields
from ..models.enums import FileMode
from ..models.flags import Flags
from ..models.log_buffer import LogBuffer
from ..models.types import CrawlerInput, CrawlersResult, CrawlTask
from ..number import is_uncensored, numbers_match
from ..utils.dataclass import update
from .field_selection import MULTI_LANGUAGE_WEBSITES, failure_reason, fetch_fields, merge_fields, sprint_source
from .metadata_cache import MetadataCache
from .site_requests import SiteRequest, SiteRequests
from .source_policy import eligible_sites, field_plan, route, speed_sites

if TYPE_CHECKING:
    from ..config.models import Config
    from ..crawler import CrawlerProviderProtocol


# 单片并行补字段，批次内再按站点控制并发和启动频率。底层 HTTP 域名限速仍生效。
_MAX_SITES_PER_MOVIE = 4
_MAX_MOVIES_PER_SITE = 3
_SITE_INTERVAL = 0.25
_CACHE_SIZE = 256


def _deal_res(res: CrawlersResult) -> CrawlersResult:
    # 标签
    tag = re.sub(r",\d+[kKpP],", ",", res.tag)
    tag_rep_word = [",HD高画质", ",HD高畫質", ",高画质", ",高畫質"]
    for each in tag_rep_word:
        if tag.endswith(each):
            tag = tag.replace(each, "")
        tag = tag.replace(each + ",", ",")
    res.tag = tag

    # 发行日期
    release = res.release
    if release:
        release = release.replace("/", "-").strip(". ")
        if len(release) < 10:
            release_list = re.findall(r"(\d{4})-(\d{1,2})-(\d{1,2})", release)
            if release_list:
                r_year, r_month, r_day = release_list[0]
                r_month = "0" + r_month if len(r_month) == 1 else r_month
                r_day = "0" + r_day if len(r_day) == 1 else r_day
                release = r_year + "-" + r_month + "-" + r_day
    res.release = release

    # 评分
    if res.score:
        res.score = f"{float(res.score):.1f}"

    # publisher
    if not res.publisher:
        res.publisher = res.studio

    # 字符转义，避免显示问题
    key_word = [
        "title",
        "originaltitle",
        "number",
        "outline",
        "originalplot",
        "series",
        "studio",
        "publisher",
    ]
    rep_word = {
        "&amp;": "&",
        "&lt;": "<",
        "&gt;": ">",
        "&apos;": "'",
        "&quot;": '"',
        "&lsquo;": "「",
        "&rsquo;": "」",
        "&hellip;": "…",
        "<br/>": "",
        "・": "·",
        """: "「",
        """: "」",
        "...": "…",
        "\xa0": "",
        "\u3000": "",
        "\u2800": "",
    }
    for each in key_word:
        for key, value in rep_word.items():
            # res[each] = res[each].replace(key, value)
            setattr(res, each, getattr(res, each).replace(key, value))

    return res


class FileScraper:
    """按来源策略协调单站和多字段查询，向文件处理层提供同一结果接口。"""

    def __init__(
        self,
        config: "Config",
        crawler_provider: "CrawlerProviderProtocol | None" = None,
        *,
        request: SiteRequest | None = None,
        cache: MetadataCache | None = None,
        single_site: Callable[[], str | None] | None = None,
    ):
        self.config = config
        if request is None:
            if crawler_provider is None:
                raise TypeError("必须提供 crawler_provider 或 request")
            request = SiteRequests(crawler_provider, concurrency=_MAX_MOVIES_PER_SITE, interval=_SITE_INTERVAL)
        self._request = request
        self._cache = cache if cache is not None else MetadataCache(_CACHE_SIZE)
        self._single_site = single_site or (lambda: Flags.website_name)

    def clear_cache(self) -> None:
        self._cache.clear()

    async def _call_crawlers(self, task_input: CrawlerInput, type_sites: set[Website]) -> CrawlersResult | None:
        sites = eligible_sites(task_input, type_sites)
        if self.config.scrape_like == "speed":
            return await self._try_single_sources(task_input, speed_sites(self.config, sites), speed=True)
        plan = field_plan(self.config, sites)
        results = await fetch_fields(self._request, task_input, plan, concurrency=_MAX_SITES_PER_MOVIE)
        return merge_fields(task_input, plan, results)

    async def cast_photos(self, data: CrawlersResult) -> dict[str, str]:
        """缺图时补查演职员表。已查询的站点直接复用作品页的头像候选。"""
        if data.query_cast_photos is None:
            return {}
        if not data.query_cast_photos:
            return data.actor_thumbs
        request = CrawlerInput.empty()
        request.number = data.number
        response = await self._request(request, Website.JAVDATABASE)
        if not response.data or not numbers_match(data.number, response.data.number):
            return {}
        return response.data.actor_thumbs

    async def thumb_candidates(self, task: CrawlTask, result: CrawlersResult) -> AsyncIterator[tuple[str, str]]:
        """主图失效时按原分类和优先级复用已取得的链接，缺少链接再查站点。"""
        known = dict(result.thumb_list)
        request = replace(task)
        route(self.config, request)
        language = self.config.get_field_config(CrawlerResultFields.THUMB).language
        for site in result.thumb_fallback_sites:
            if url := known.get(site.value):
                yield site.value, url
                continue
            if site.value == result.thumb_from:
                continue
            lang = Language.JP if language == Language.UNDEFINED and site in MULTI_LANGUAGE_WEBSITES else language
            try:
                response = await self._request(replace(request, language=lang, org_language=lang), site)
                data = response.data
                if not data or not data.thumb:
                    continue
                yield site.value, data.thumb
            except Exception as exc:
                LogBuffer.log().write(f"\n 主图备用来源 {site} 查询失败: {failure_reason(exc)}")

    async def _try_single_sources(
        self, task_input: CrawlerInput, sites: list[Website], *, speed: bool = False
    ) -> CrawlersResult | None:
        downloads = self.config.download_files
        need_thumb = (
            self.config.main_mode != 2
            and DownloadableFile.IGNORE_PIC_FAIL not in downloads
            and any(f in downloads for f in (DownloadableFile.THUMB, DownloadableFile.POSTER, DownloadableFile.FANART))
        )
        failures = []
        partial = None
        for site in sites:
            try:
                result = await self._call_specific_crawler(task_input, site)
            except Exception as exc:
                failures.append(f"{site.value}: {failure_reason(exc)}")
                continue
            if speed and not result.title.strip():
                failures.append(f"{site.value}: 未取得标题")
                continue
            if speed and need_thumb and not result.thumb:
                # 若所有站点都缺图，保留首个有标题的结果，下载阶段仍可使用本地图片。
                partial = partial or result
                failures.append(f"{site.value}: 未取得封面地址")
                continue
            result.field_log = "\n".join(failures)
            return result

        summary = "\n".join(failures) or "当前分类没有可提供标题的网站"
        if partial is not None:
            partial.field_log = summary
            return partial
        LogBuffer.error().write(summary)
        return None

    async def _call_specific_crawler(self, task_input: CrawlerInput, website: Website) -> CrawlersResult:
        file_number = task_input.number
        short_number = task_input.short_number

        title_language = self.config.get_field_config(CrawlerResultFields.TITLE).language
        org_language = title_language

        if website not in ["airav_cc", "iqqtv", "airav", "avsex", "javlibrary", "mdtv", "madouqu", "lulubar"]:
            title_language = Language.JP

        elif website == "mdtv":
            title_language = Language.ZH_CN

        request = replace(task_input, language=title_language, org_language=org_language)
        web_data = await self._request(request, website)
        web_data_json = web_data.data
        if web_data_json is None:
            raise web_data.debug_info.error or ValueError("返回了空数据")

        res = update(CrawlersResult.empty(), web_data_json)
        if res.thumb:
            res.thumb_list = [(website, res.thumb)]

        # 加入来源信息
        res.field_sources = {
            field: website.value if getattr(res, field.value, None) else "" for field in CrawlerResultFields
        }

        # external_id
        res.external_ids[website] = web_data_json.external_id

        res.site_log = (
            f"\n 🌐 [website] {sprint_source(website, title_language)} ({web_data.debug_info.execution_time:.2f}s)"
        )

        if short_number:
            res.number = file_number

        res.actor_amazon = web_data_json.actors
        res.all_actors = list(dict.fromkeys(chain(res.all_actors, web_data_json.actors)))

        return res

    async def _metadata(
        self, task: CrawlTask, source: Website | set[Website], *, use_cache: bool
    ) -> CrawlersResult | None:
        async def fetch():
            if isinstance(source, Website):
                return await self._try_single_sources(task, [source])
            return await self._call_crawlers(task, source)

        if not use_cache:
            return await fetch()
        return await self._cache.resolve(self.config, task, source, fetch)

    async def _crawl(self, task_input: CrawlTask, website: Website | None, *, use_cache: bool) -> CrawlersResult | None:
        request = replace(task_input)
        source = website if website is not None else route(self.config, request)
        res = await self._metadata(request, source, use_cache=use_cache)
        if res is None:
            return None

        number = task_input.appoint_number or task_input.number
        res.number = number
        mosaic = request.mosaic
        leak, destroyed = task_input.leak, task_input.destroyed
        wuma, youma = task_input.wuma, task_input.youma

        # 马赛克
        if leak:
            res.mosaic = "无码流出"
        elif destroyed:
            res.mosaic = "无码破解"
        elif wuma:
            res.mosaic = "无码"
        elif youma:
            res.mosaic = "有码"
        elif mosaic:
            res.mosaic = mosaic
        if not res.mosaic:
            if is_uncensored(number):
                res.mosaic = "无码"
            else:
                res.mosaic = "有码"

        # 原标题，用于amazon搜索
        res.originaltitle_amazon = res.originaltitle
        if res.actor_amazon:
            for each in res.actor_amazon:  # 去除演员名，避免搜索不到
                try:
                    end_actor = re.compile(rf" {each}$")
                    res.originaltitle_amazon = re.sub(end_actor, "", res.originaltitle_amazon)
                except Exception:
                    pass

        # VR 时下载小封面
        if "VR" in number:
            res.image_download = True

        return res

    def _get_site(self, task_input: CrawlTask, file_mode: FileMode):
        # 获取刮削网站
        website_name = None
        if file_mode == FileMode.Single:  # 刮削单文件（工具页面）
            website_name = self._single_site()
        elif file_mode == FileMode.Again:  # 重新刮削
            website_temp = task_input.website_name
            if website_temp:
                website_name = website_temp
        elif self.config.scrape_like == "single":
            website_name = self.config.website_single

        return website_name

    async def run(self, task_input: CrawlTask, file_mode: FileMode) -> CrawlersResult | None:
        site = self._get_site(task_input, file_mode)
        if site is not None:
            site = Website(site)
        res = await self._crawl(task_input, site, use_cache=file_mode == FileMode.Default and site is None)
        if res is None:
            return None
        return _deal_res(res)
