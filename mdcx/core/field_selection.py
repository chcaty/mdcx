"""字段并发调度和按配置顺序归并结果，网络请求由调用者提供。"""

import asyncio
import re
from dataclasses import replace
from itertools import chain

from patchright.async_api import Error as PatchrightError

from ..config.enums import Language, Website
from ..gen.field_enums import CrawlerResultFields
from ..models.log_buffer import LogBuffer
from ..models.types import CrawlerDebugInfo, CrawlerInput, CrawlerResponse, CrawlerResult, CrawlersResult
from .site_requests import SiteRequest
from .source_policy import FieldPlan

type SourceKey = tuple[Website, Language]
type Attempts = list[tuple[SourceKey, CrawlerResponse]]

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


def failure_reason(exc: Exception) -> str:
    if isinstance(exc, TimeoutError):
        return "请求超时"
    if isinstance(exc, PatchrightError) and "BrowserType.launch: Executable doesn't exist" in exc.message:
        return "找不到 Chrome 浏览器, 请安装或关闭对应网站的 use_browser 选项"
    return str(exc) or type(exc).__name__


async def fetch_fields(
    request_site: SiteRequest, task_input: CrawlerInput, plan: FieldPlan, *, concurrency: int
) -> dict[CrawlerResultFields, Attempts]:
    """字段之间并行，字段内严格按顺序回退。相同站点和语言共享一次请求，包括失败结果。"""
    slots = asyncio.Semaphore(concurrency)
    requests: dict[SourceKey, asyncio.Task[CrawlerResponse]] = {}
    fields: dict[CrawlerResultFields, asyncio.Task[Attempts]] = {}

    async def fetch(site: Website, language: Language) -> CrawlerResponse:
        request = replace(task_input, language=language, org_language=language)
        try:
            async with slots:
                return await request_site(request, site)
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


def merge_fields(
    task_input: CrawlerInput, plan: FieldPlan, results: dict[CrawlerResultFields, Attempts]
) -> CrawlersResult | None:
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
                failed[key] = failure_reason(error) if error else "返回了空数据"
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
