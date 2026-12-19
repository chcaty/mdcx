import asyncio
import os
import re
from collections import defaultdict
from dataclasses import replace
from itertools import chain
from typing import TYPE_CHECKING

from aiolimiter import AsyncLimiter
from patchright.async_api import Error as PatchrightError

from ..config.models import Language, Website
from ..gen.field_enums import CrawlerResultFields
from ..manual import ManualConfig
from ..models.enums import FileMode
from ..models.flags import Flags
from ..models.log_buffer import LogBuffer
from ..models.types import CrawlerDebugInfo, CrawlerInput, CrawlerResponse, CrawlerResult, CrawlersResult, CrawlTask
from ..number import is_uncensored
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
            return await asyncio.wait_for(crawler.run(task_input.for_site(website)), timeout=timeout)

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

    async def _call_specific_crawler(self, task_input: CrawlerInput, website: Website) -> CrawlersResult | None:
        file_number = task_input.number
        short_number = task_input.short_number

        title_language = self.config.get_field_config(CrawlerResultFields.TITLE).language
        org_language = title_language

        if website not in ["airav_cc", "iqqtv", "airav", "avsex", "javlibrary", "mdtv", "madouqu", "lulubar"]:
            title_language = Language.JP

        elif website == "mdtv":
            title_language = Language.ZH_CN

        task_input.language = title_language
        task_input.org_language = org_language
        try:
            web_data = await self._call_crawler(task_input, website)
        except Exception as exc:
            LogBuffer.error().write(f"{website.value}: {_failure_reason(exc)}")
            return None
        web_data_json = web_data.data
        if web_data_json is None:
            error = web_data.debug_info.error
            LogBuffer.error().write(f"{website.value}: {_failure_reason(error) if error else '返回了空数据'}")
            return None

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

    async def _crawl(self, task_input: CrawlTask, website: Website | None) -> CrawlersResult | None:  # 从JSON返回元数据
        appoint_number = task_input.appoint_number
        destroyed = task_input.destroyed
        file_number = task_input.number
        file_path = task_input.file_path
        file_path_str = str(file_path).lower() if file_path else ""
        leak = task_input.leak
        mosaic = task_input.mosaic
        short_number = task_input.short_number
        wuma = task_input.wuma
        youma = task_input.youma

        # ================================================网站规则添加开始================================================

        if website is None:  # 从全部网站刮削
            # =======================================================================先判断是不是国产，避免浪费时间
            if (
                mosaic == "国产"
                or mosaic == "國產"
                or (re.search(r"([^A-Z]|^)MD[A-Z-]*\d{4,}", file_number) and "MDVR" not in file_number)
                or re.search(r"MKY-[A-Z]+-\d{3,}", file_number)
                or re.fullmatch(r"IDG[-_ ]?\d{3,}", file_number, re.I)
            ):
                mosaic = task_input.mosaic = "国产"
                res = await self._call_crawlers(task_input, self.config.website_guochan)

            # =======================================================================kin8
            elif file_number.upper().startswith("KIN8"):
                website = Website.KIN8
                res = await self._call_specific_crawler(task_input, website)

            # =======================================================================同人
            elif file_number.upper().startswith("DLID"):
                website = Website.GETCHU
                res = await self._call_specific_crawler(task_input, website)

            # =======================================================================里番
            elif "getchu" in file_path_str or "里番" in file_path_str or "裏番" in file_path_str:
                website = Website.GETCHU_DMM
                res = await self._call_specific_crawler(task_input, website)

            # =======================================================================Mywife No.1111
            elif "mywife" in file_path_str:
                website = Website.MYWIFE
                res = await self._call_specific_crawler(task_input, website)

            # =======================================================================FC2-111111
            elif "FC2" in file_number.upper():
                if not re.search(r"\d{5,}", file_number):
                    raise ValueError(f"未识别的 FC2 番号: {file_number}")
                res = await self._call_crawlers(task_input, self.config.website_fc2)

            # =======================================================================sexart.15.06.14
            elif re.search(r"[^.]+\.\d{2}\.\d{2}\.\d{2}", file_number) or (
                "欧美" in file_path_str and "东欧美" not in file_path_str
            ):
                res = await self._call_crawlers(task_input, self.config.website_oumei)

            # =======================================================================无码抓取:111111-111,n1111,HEYZO-1111,SMD-115
            elif mosaic == "无码" or mosaic == "無碼":
                res = await self._call_crawlers(task_input, self.config.website_wuma)

            # =======================================================================259LUXU-1111
            elif short_number or "SIRO" in file_number.upper():
                res = await self._call_crawlers(task_input, self.config.website_suren)

            # =======================================================================ssni00321
            elif match := re.fullmatch(r"([a-zA-Z]{2,})00(\d{3,})", file_number):
                if Website.DMM in self.config.website_youma:
                    res = await self._call_crawlers(task_input, {Website.DMM})
                else:
                    normalized = f"{match[1].upper()}-{match[2]}"
                    res = await self._call_crawlers(replace(task_input, number=normalized), self.config.website_youma)

            # =======================================================================剩下的（含匹配不了）的按有码来刮削
            else:
                res = await self._call_crawlers(task_input, self.config.website_youma)
        else:
            res = await self._call_specific_crawler(task_input, website)

        # ================================================网站请求结束================================================
        # ======================================超时或未找到返回

        if res is None:
            return None

        number = file_number  # res.number 实际上并未设置, 此处取 file_number
        if appoint_number:
            number = appoint_number
        res.number = number  # 此处设置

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
        res = await self._crawl(task_input, site)
        if res is None:
            return None
        return _deal_res(res)
