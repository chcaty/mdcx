import asyncio
import os
import re
from collections import OrderedDict, defaultdict
from collections.abc import AsyncIterator
from copy import deepcopy
from dataclasses import replace
from itertools import chain
from typing import TYPE_CHECKING
from weakref import WeakValueDictionary

from aiolimiter import AsyncLimiter
from patchright.async_api import Error as PatchrightError

from ..config.enums import DownloadableFile, Language, Website
from ..gen.field_enums import CrawlerResultFields
from ..manual import ManualConfig
from ..models.enums import FileMode
from ..models.flags import Flags
from ..models.log_buffer import LogBuffer
from ..models.types import CrawlerDebugInfo, CrawlerInput, CrawlerResponse, CrawlerResult, CrawlersResult, CrawlTask
from ..number import is_uncensored, numbers_match, split_number
from ..utils.dataclass import update

if TYPE_CHECKING:
    from ..config.models import Config
    from ..crawler import CrawlerProviderProtocol


type SourceKey = tuple[Website, Language]
type Attempts = list[tuple[SourceKey, CrawlerResponse]]

# 单片并行补字段，批次内再按站点控制并发和启动频率。底层 HTTP 域名限速仍生效。
_MAX_SITES_PER_MOVIE = 4
_MAX_MOVIES_PER_SITE = 3
_SITE_INTERVAL = 0.25
_CACHE_SIZE = 256
# 这些来源会使用文件名、路径或文件哈希，单凭番号无法确定对应作品。
_FILE_DEPENDENT = {
    Website.CABLEAV,
    Website.CNMDB,
    Website.HDOUBAN,
    Website.HSCANGKU,
    Website.JAVDAY,
    Website.MADOUQU,
    Website.MDTV,
    Website.THEPORNDB,
}

MULTI_LANGUAGE_WEBSITES = [  # 支持多语言, language 参数有意义
    Website.AIRAV_CC,
    Website.AIRAV,
    Website.IQQTV,
    Website.JAVLIBRARY,
]


def sprint_source(website: Website, language: Language) -> str:
    if language == Language.UNDEFINED:
        return f"{website.value}"
    return f"{website.value} ({language.value})"


def _failure_reason(exc: Exception) -> str:
    if isinstance(exc, TimeoutError):
        return "请求超时"
    if isinstance(exc, PatchrightError) and "BrowserType.launch: Executable doesn't exist" in exc.message:
        return "找不到 Chrome 浏览器, 请安装或关闭对应网站的 use_browser 选项"
    return str(exc) or type(exc).__name__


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
    def __init__(self, config: "Config", crawler_provider: "CrawlerProviderProtocol"):
        self.config = config
        self.crawler_provider = crawler_provider
        self._slots = defaultdict(lambda: asyncio.Semaphore(_MAX_MOVIES_PER_SITE))
        self._rates = defaultdict(lambda: AsyncLimiter(1, _SITE_INTERVAL))
        self._cache: OrderedDict[tuple, CrawlersResult] = OrderedDict()
        self._locks: WeakValueDictionary[tuple, asyncio.Lock] = WeakValueDictionary()

    def clear_cache(self):
        self._cache.clear()

    async def _call_crawler(
        self, task_input: CrawlerInput, website: Website, timeout: float | None = 30
    ) -> CrawlerResponse:
        """
        调用指定网站的爬虫函数

        Args:
            task_input (CrawlerInput): 包含爬虫所需的输入数据
            website (str): 网站名称
            timeout (float | None): 请求超时时间，默认为30秒

        Raises:
            asyncio.TimeoutError: 如果请求超时
            Exception: 爬虫函数抛出的异常
        """

        # 259LUXU-1111， mgstage 和 avsex 之外使用 LUXU-1111（素人番号时，short_number有值，不带前缀数字；反之，short_number为空)

        # 排队时间不计入单站请求超时，且不会占用其他站点的配额。
        async with self._slots[website]:
            await self._rates[website].acquire()
            crawler = await self.crawler_provider.get(website)
            if os.getenv("DEBUG"):
                timeout = None
            request = task_input.for_site(website)
            expected = request.number
            response = await asyncio.wait_for(crawler.run(request), timeout=timeout)
            # 进入字段合并或缓存前拦截整条冲突数据，避免演员、简介和备用图片串片。
            # 手工指定详情网址时允许纠正原文件名。特殊格式由对应站点核对。
            if response.data is not None and expected and not task_input.appoint_url:
                actual = response.data.number
                base = re.sub(r"(?<=\d)[A-Za-z]$", "", expected)
                if actual and split_number(base) and not numbers_match(expected, actual):
                    error = ValueError(f"{website} 返回番号不符，预期 {expected}，实际 {actual}")
                    return CrawlerResponse(debug_info=replace(response.debug_info, error=error))
            return response

    async def _fetch_fields(
        self, task_input: CrawlerInput, plan: dict[CrawlerResultFields, tuple[list[Website], Language]]
    ) -> dict[CrawlerResultFields, Attempts]:
        """字段之间并行，字段内严格按顺序回退。相同站点和语言共享一次请求，包括失败结果。"""
        slots = asyncio.Semaphore(_MAX_SITES_PER_MOVIE)
        requests: dict[SourceKey, asyncio.Task[CrawlerResponse]] = {}
        fields: dict[CrawlerResultFields, asyncio.Task[Attempts]] = {}

        async def fetch(site: Website, language: Language) -> CrawlerResponse:
            request = replace(task_input, language=language, org_language=language)
            try:
                async with slots:
                    return await self._call_crawler(request, site)
            except Exception as exc:
                return CrawlerResponse(debug_info=CrawlerDebugInfo(error=exc))

        async def resolve(field: CrawlerResultFields) -> Attempts:
            sites, language = plan[field]
            attempts: Attempts = []
            for site in sites:
                effective = language
                if site not in MULTI_LANGUAGE_WEBSITES:
                    effective = Language.UNDEFINED
                elif language == Language.UNDEFINED:
                    # 沿用旧规则，按字段顺序复用首个成功的语言，避免受网络返回顺序影响。
                    effective = Language.JP
                    for earlier, job in fields.items():
                        if earlier == field:
                            break
                        if site not in plan[earlier][0]:
                            continue
                        previous = next((key for key, r in await job if key[0] == site and r.data is not None), None)
                        if previous:
                            effective = previous[1]
                            break

                key = (site, effective)
                if key not in requests:
                    requested = effective if site in MULTI_LANGUAGE_WEBSITES else language
                    requests[key] = group.create_task(fetch(site, requested))
                response = await requests[key]
                attempts.append((key, response))
                if response.data is not None and getattr(response.data, field.value, None):
                    break
            return attempts

        async with asyncio.TaskGroup() as group:
            for field in plan:
                fields[field] = group.create_task(resolve(field))
        return {field: job.result() for field, job in fields.items()}

    async def _call_crawlers(self, task_input: CrawlerInput, type_sites: set[Website]) -> CrawlersResult | None:
        """
        获取一组网站的数据：按照设置的网站组，请求各字段数据，并返回最终的数据
        采用按需请求策略：仅请求必要的网站，失败时才请求下一优先级网站
        """
        # 片商专站只查询本厂牌，手动指定单站仍可直接刮削。
        number = task_input.number.upper()
        if not number.startswith("DLD"):
            type_sites = type_sites - {Website.DAHLIA}
        if not number.startswith("FA"):
            type_sites = type_sites - {Website.FANTASTICA}

        if self.config.scrape_like == "speed":
            # 速度模式只取一个站点的整份结果。分类组是集合，按标题优先级稳定排序。
            order = self.config.get_field_config(CrawlerResultFields.TITLE).site_prority
            candidates = dict.fromkeys([*order, *sorted(type_sites)])
            sites = [
                s
                for s in candidates
                if s in type_sites and s not in (Website.VOICEAVI, Website.JAVCODEWIKI, Website.KOYOICHI)
            ]
            return await self._try_single_sources(task_input, sites, speed=True)

        plan = {}
        for field in ManualConfig.REDUCED_FIELDS:
            config = self.config.get_field_config(field)
            plan[field] = ([s for s in config.site_prority if s in type_sites], config.language)
        results = await self._fetch_fields(task_input, plan)
        all_res: dict[SourceKey, CrawlerResult] = {}
        failed: dict[SourceKey, str] = {}
        reduced = CrawlersResult.empty()
        req_info: list[str] = []

        # 合并和日志始终按配置顺序，避免较快的低优先级来源抢占字段或头像。
        for field, attempts in results.items():
            reduced.field_log += (
                f"\n\n    📌 {field} \n    ====================================\n"
                f"    🌐 优先级设置: {' -> '.join(s.value for s in plan[field][0])}"
            )
            for key, response in attempts:
                site = key[0]
                if key in failed:
                    reduced.field_log += f"\n    🔴 {site:<15} (已失败, 跳过)"
                    continue
                if key not in all_res:
                    req_info.append(f"{sprint_source(*key)} ({response.debug_info.execution_time:.2f}s)")
                site_data = response.data
                if site_data is None:
                    error = response.debug_info.error
                    failed[key] = _failure_reason(error) if error else "返回了空数据"
                    reduced.field_log += f"\n    🔴 {site:<15} (失败: {failed[key]})"
                    continue
                all_res[key] = site_data

                # 检查字段数据
                if not getattr(site_data, field.value, None):
                    reduced.field_log += f"\n    🔴 {site:<15} (未找到)"
                    continue

                # 添加来源信息
                reduced.field_sources[field] = site.value

                # 添加 external_id
                reduced.external_ids[site] = site_data.external_id

                if field == CrawlerResultFields.TITLE and site == Website.FC2:
                    # FC2 的分类来自详情页标签，无法仅凭番号判断。
                    reduced.mosaic = site_data.mosaic
                elif field == CrawlerResultFields.POSTER:
                    reduced.image_download = site_data.image_download
                elif field == CrawlerResultFields.ORIGINALTITLE and site_data.actor:
                    reduced.amazon_orginaltitle_actor = site_data.actor.split(",")[0]

                # 保存数据
                setattr(reduced, field.value, getattr(site_data, field.value))
                reduced.field_log += f"\n    🟢 {site}\n     ↳{getattr(reduced, field.value)}"
                # 找到有效数据，跳出循环继续处理下一个字段
                break
            else:  # 所有来源都无此字段
                reduced.field_log += "\n    🔴 所有来源均无数据"

        # 所有来源均失败
        if not any(reduced.field_sources.values()):
            reasons = [f"{sprint_source(*key)}: {reason}" for key, reason in failed.items()]
            for site in dict.fromkeys(site for site, _ in all_res):
                reasons.append(f"{site.value}: 未取得任何所需字段")
            summary = "\n".join(reasons) or "当前影片类别和字段优先级没有共同的可用网站"
            LogBuffer.error().write(f"{task_input.number} 所有来源均无数据\n{summary}")
            LogBuffer.log().write(reduced.field_log)
            return None

        # 只记录此分类下用户启用的缩略图来源，图片下载失败后再按优先级补查。
        queried = {site for site, _ in chain(all_res, failed)}
        has_thumb = {site for (site, _), data in all_res.items() if data.thumb}
        reduced.thumb_fallback_sites = [
            site for site in plan[CrawlerResultFields.THUMB][0] if site in has_thumb or site not in queried
        ]

        # 仅当本站属于本片已启用的演员来源且还未请求，才允许缺头像时补查。
        if Website.JAVDATABASE in plan[CrawlerResultFields.ACTORS][0] and not task_input.appoint_url:
            reduced.query_cast_photos = Website.JAVDATABASE not in queried

        # 需尽力收集的字段
        for data in all_res.values():
            if data.fanza_id and not reduced.fanza_id:
                reduced.fanza_id = data.fanza_id
                reduced.external_ids[Website(data.source)] = data.external_id
            for name, url in data.actor_thumbs.items():
                reduced.actor_thumbs.setdefault(name, url)
            # 记录所有来源的 thumb url 以便后续下载
            if data.thumb:
                reduced.thumb_list.append((data.source, data.thumb))
            # 记录所有来源的 actor 用于 Amazon 搜图
            if data.actor:
                reduced.actor_amazon.extend(data.actors)
        # 去重
        reduced.thumb_list = list(dict.fromkeys(reduced.thumb_list))  # 保序
        reduced.actor_amazon = list(set(reduced.actor_amazon))

        # 处理 year
        if not reduced.year and (r := re.search(r"\d{4}", reduced.release)):
            reduced.year = r.group()

        # 使用 actors 字段补全 all_actors, 理想情况下前者应该是后者的子集
        # 对 actors 的所有后处理都需要同样地应用到 all_actors
        reduced.all_actors = list(dict.fromkeys(chain(reduced.all_actors, reduced.actors)))

        reduced.site_log = f"\n 🌐 [website] {'-> '.join(req_info)}"

        return reduced

    async def cast_photos(self, data: CrawlersResult) -> dict[str, str]:
        """缺图时补查演职员表。已查询的站点直接复用作品页的头像候选。"""
        if data.query_cast_photos is None:
            return {}
        if not data.query_cast_photos:
            return data.actor_thumbs
        request = CrawlerInput.empty()
        request.number = data.number
        response = await self._call_crawler(request, Website.JAVDATABASE)
        if not response.data or not numbers_match(data.number, response.data.number):
            return {}
        return response.data.actor_thumbs

    async def thumb_candidates(self, task: CrawlTask, result: CrawlersResult) -> AsyncIterator[tuple[str, str]]:
        """主图失效时按原分类和优先级复用已取得的链接，缺少链接再查站点。"""
        known = dict(result.thumb_list)
        request = replace(task)
        self._route(request)
        language = self.config.get_field_config(CrawlerResultFields.THUMB).language
        for site in result.thumb_fallback_sites:
            if url := known.get(site.value):
                yield site.value, url
                continue
            if site.value == result.thumb_from:
                continue
            lang = Language.JP if language == Language.UNDEFINED and site in MULTI_LANGUAGE_WEBSITES else language
            try:
                response = await self._call_crawler(replace(request, language=lang, org_language=lang), site)
                data = response.data
                if not data or not data.thumb:
                    continue
                yield site.value, data.thumb
            except Exception as exc:
                LogBuffer.log().write(f"\n 主图备用来源 {site} 查询失败: {_failure_reason(exc)}")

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
                failures.append(f"{site.value}: {_failure_reason(exc)}")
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
        web_data = await self._call_crawler(request, website)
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

    def _route(self, task: CrawlTask) -> Website | set[Website]:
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
            return self.config.website_guochan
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
            return self.config.website_fc2
        if re.search(r"[^.]+\.\d{2}\.\d{2}\.\d{2}", number) or ("欧美" in path and "东欧美" not in path):
            return self.config.website_oumei
        if task.mosaic in ("无码", "無碼"):
            return self.config.website_wuma
        if task.short_number or "SIRO" in number.upper():
            return self.config.website_suren
        if match := re.fullmatch(r"([a-zA-Z]{2,})00(\d{3,})", number):
            if Website.DMM in self.config.website_youma:
                return {Website.DMM}
            task.number = f"{match[1].upper()}-{match[2]}"
        return self.config.website_youma

    async def _metadata(
        self, task: CrawlTask, source: Website | set[Website], *, use_cache: bool
    ) -> CrawlersResult | None:
        async def fetch():
            if isinstance(source, Website):
                return await self._try_single_sources(task, [source])
            return await self._call_crawlers(task, source)

        sites = {source} if isinstance(source, Website) else source
        if (
            not use_cache
            or not task.number
            or task.appoint_url
            or task.appoint_number
            or task.mosaic == "国产"
            or "." in task.number
            or sites.intersection(_FILE_DEPENDENT)
        ):
            return await fetch()

        # 缓存仅在当前批次内有效。语言、优先级、分类或专用路径分流不同，不能复用。
        order = tuple(
            (field, cfg.language, tuple(cfg.site_prority)) for field, cfg in self.config.field_configs.items()
        )
        route = source if isinstance(source, Website) else frozenset(source)
        mode = (self.config.scrape_like, self.config.main_mode, tuple(self.config.download_files))
        key = (task.number, task.short_number, task.mosaic, route, order, mode)
        async with self._locks.setdefault(key, asyncio.Lock()):
            if key in self._cache:
                self._cache.move_to_end(key)
                result = deepcopy(self._cache[key])
                result.site_log = f"\n 🌐 [website] {task.number} 命中本批次元数据缓存"
                return result
            result = await fetch()
            if result is not None and result.title:
                # 后续每份文件会独立更新演员、字幕、清晰度、图片路径等可变字段。
                self._cache[key] = deepcopy(result)
                if len(self._cache) > _CACHE_SIZE:
                    self._cache.popitem(last=False)
            return result

    async def _crawl(self, task_input: CrawlTask, website: Website | None, *, use_cache: bool) -> CrawlersResult | None:
        request = replace(task_input)
        source = website if website is not None else self._route(request)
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
            website_name = Flags.website_name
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
