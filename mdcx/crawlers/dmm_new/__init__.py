import json
import re
from collections import defaultdict
from collections.abc import Sequence
from typing import override
from urllib.parse import unquote, urlsplit

from parsel import Selector
from patchright._impl._api_structures import SetCookieParam
from patchright.async_api import Browser

from mdcx.base.web import check_url
from mdcx.config.models import Website
from mdcx.models.types import CrawlerInput
from mdcx.number import numbers_match, split_number
from mdcx.utils.dataclass import update_valid
from mdcx.utils.gather_group import GatherGroup
from mdcx.web_async import AsyncWebClient

from ..base import Context, CralwerException, CrawlerData, DetailPageParser, GenericBaseCrawler, is_valid
from .parsers import Category, DigitalParser, MonoParser, RentalParser, parse_category
from .tv import DmmTvResponse, FanzaResp, dmm_tv_com_payload, fanza_tv_payload


def _check_page(html: Selector) -> None:
    title = html.xpath("normalize-space(//title)").get("")
    if "お住まいの地域からご利用になれません" in title:
        raise CralwerException("DMM 当前地区不可用")
    if "年齢認証" in title or "年齢確認" in title:
        raise CralwerException("DMM 返回了年龄确认页")


def _matches_product(number: str, url: str) -> bool:
    # 只比较商品编号，忽略搜索词和跟踪参数。部分 CID 带有发行商前缀，如 h_086、1、n_709。
    parts = urlsplit(url)
    host = parts.hostname or ""
    if parts.scheme not in ("http", "https") or not host.endswith((".dmm.co.jp", ".dmm.com")):
        return False
    match = re.search(r"(?:^|[/?&])(?:cid|content|id)=([^/?&#]+)", parts.path + "?" + parts.query, re.I)
    product = unquote(match[1] if match else parts.path.rstrip("/").rsplit("/", 1)[-1])
    if numbers_match(number, product):
        return True
    code = re.sub(r"^(?:[a-z]_\d+|\d+)", "", product, flags=re.I)
    return numbers_match(number, code)


class DMMContext(Context):
    number_00: str | None = None
    number_no_00: str | None = None


class DmmCrawler(GenericBaseCrawler[DMMContext]):
    mono = MonoParser()
    digital = DigitalParser()
    rental = RentalParser()

    def __init__(self, client: AsyncWebClient, base_url: str = "", browser: Browser | None = None):
        super().__init__(client, base_url, browser)

    @classmethod
    @override
    def site(cls) -> Website:
        return Website.DMM

    @classmethod
    @override
    def base_url_(cls) -> str:
        # DMM 不支持自定义 URL
        return ""

    @override
    def new_context(self, input: CrawlerInput) -> DMMContext:
        return DMMContext(input=input)

    @override
    def _get_cookies(self, ctx) -> dict[str, str] | None:
        return {"age_check_done": "1"}

    @override
    def _get_cookies_browser(self, ctx: DMMContext) -> Sequence[SetCookieParam] | None:
        return [
            SetCookieParam(name="age_check_done", value="1", domain=".dmm.co.jp", path="/"),
            SetCookieParam(name="age_check_done", value="1", domain=".dmm.com", path="/"),
        ]

    @override
    async def _generate_search_url(self, ctx) -> list[str] | None:
        number = ctx.input.number.lower()

        if parts := split_number(number):
            prefix, digits = parts
            if len(digits) == 5 and digits.startswith("00"):
                digits = digits[2:]
            number_00 = prefix.lower() + digits.zfill(5)
            number_no_00 = prefix.lower() + digits
        else:
            number_00 = number.replace("-", "00")
            number_no_00 = number.replace("-", "")
        ctx.number_00 = number_00
        ctx.number_no_00 = number_no_00

        return [
            f"https://www.dmm.co.jp/search/=/searchstr={number_00}/sort=ranking/",
            f"https://www.dmm.co.jp/search/=/searchstr={number_no_00}/sort=ranking/",
            f"https://www.dmm.com/search/=/searchstr={number_no_00}/sort=ranking/",  # 写真
        ]

    @override
    async def _parse_search_page(self, ctx, html, search_url) -> list[str] | None:
        _check_page(html)
        if "404 Not Found" in html.css("span.d-txten::text").get(""):
            raise CralwerException("404! 页面地址错误！")

        # 页面脚本可能直接嵌入 JSON，也可能将 JSON 转义为字符串。
        urls = []
        for raw in html.re(r'"detailUrl\\?"\s*:\s*\\?"([^"]*?)\\?"'):
            try:
                url = json.loads(f'"{raw}"')
                if "\\" in url:
                    url = json.loads(f'"{url}"')
                if parse_category(url) != Category.OTHER and _matches_product(ctx.input.number, url):
                    urls.append(url)
            except ValueError:
                continue
        if not urls:
            ctx.debug(f"没有找到匹配的搜索结果: {ctx.input.number} {search_url=}")
            return None
        return list(dict.fromkeys(urls))

    @classmethod
    def _get_parser(cls, category: Category):
        match category:
            case Category.PRIME | Category.MONTHLY | Category.MONO:
                return cls.mono
            case Category.DIGITAL:
                return cls.digital
            case Category.RENTAL:
                return cls.rental

    @override
    async def _detail(self, ctx: DMMContext, detail_urls: list[str]) -> CrawlerData | None:
        d = defaultdict(list)
        for url in detail_urls:
            category = parse_category(url)
            if category != Category.OTHER:
                d[category].append(url)
        if not d:
            raise CralwerException("未找到支持的 DMM 详情页类型")

        async with GatherGroup[CrawlerData]() as group:
            for url in d[Category.FANZA_TV]:
                group.add(self.fetch_fanza_tv(ctx, url))
            for url in d[Category.DMM_TV]:
                group.add(self.fetch_dmm_tv(ctx, url))

            for category in (
                Category.DIGITAL,
                Category.MONO,
                Category.RENTAL,
                Category.PRIME,
                Category.MONTHLY,
            ):  # 优先级
                parser = self._get_parser(category)
                if parser is None:
                    continue
                for u in sorted(d[category]):
                    group.add(self.fetch_and_parse(ctx, u, parser))

        res = None
        failures = []
        for r in group.results[::-1]:
            if isinstance(r, Exception):
                failures.append(str(r) or type(r).__name__)
                ctx.debug(f"DMM 详情页失败: {r}")
                continue
            if res is None:
                res = r
            else:
                res = update_valid(res, r, is_valid)

        if res is None:
            raise CralwerException("；".join(dict.fromkeys(failures)) or "未获取到 DMM 详情")
        return res

    async def fetch_fanza_tv(self, ctx: Context, detail_url: str) -> CrawlerData:
        cid = re.search(r"content=([^&/]+)", detail_url)
        if not cid:
            raise CralwerException("无法从 FANZA TV 链接提取 cid")
        cid = cid.group(1)

        response, error = await self.async_client.post_json(
            "https://api.tv.dmm.co.jp/graphql", json_data=fanza_tv_payload(cid)
        )
        if response is None:
            raise CralwerException(f"FANZA TV API 请求失败: {error}")
        try:
            resp = FanzaResp.model_validate(response)
            data = resp.data.fanzaTvPlus.content
        except Exception as e:
            raise CralwerException("FANZA TV API 响应解析失败") from e

        extrafanart = []
        for sample_pic in data.samplePictures:
            if sample_pic.imageLarge:
                extrafanart.append(sample_pic.imageLarge)

        # https://cc3001.dmm.co.jp/hlsvideo/freepv/s/ssi/ssis00497/playlist.m3u8
        trailer_url = data.sampleMovie.url.replace("hlsvideo", "litevideo")
        cid_match = re.search(r"/([^/]+)/playlist.m3u8", trailer_url)
        if cid_match:
            cid = cid_match.group(1)
            trailer = trailer_url.replace("playlist.m3u8", cid + "_sm_w.mp4")
        else:
            trailer = ""

        return CrawlerData(
            title=data.title,
            outline=data.description,
            release=data.startDeliveryAt,  # 2025-05-17T20:00:00Z
            tags=[genre.name for genre in data.genres],
            runtime=str(int(data.playInfo.duration / 60)),
            actors=[a.name for a in data.actresses],
            poster=data.packageImage,
            thumb=data.packageLargeImage,
            score=str(data.reviewSummary.averagePoint),
            series=data.series.name,
            directors=[d.name for d in data.directors],
            studio=data.maker.name,
            publisher=data.label.name,
            extrafanart=extrafanart,
            trailer=trailer,
            external_id=detail_url,
        )

    async def fetch_dmm_tv(self, ctx: Context, detail_url: str) -> CrawlerData:
        season_id = re.search(r"seasonId=(\d+)", detail_url)
        if not season_id:
            raise CralwerException("无法从 DMM TV 链接提取 seasonId")
        season_id = season_id.group(1)
        response, error = await self.async_client.post_json(
            "https://api.tv.dmm.com/graphql", json_data=dmm_tv_com_payload(season_id)
        )
        if response is None:
            raise CralwerException(f"DMM TV API 请求失败: {error}")
        try:
            resp = DmmTvResponse.model_validate(response)
            data = resp.data.video
        except Exception as e:
            raise CralwerException("DMM TV API 响应解析失败") from e

        studio = ""
        if r := [item.staffName for item in data.staffs if item.roleName in ["制作プロダクション", "制作", "制作著作"]]:
            studio = r[0]

        return CrawlerData(
            title=data.titleName,
            outline=data.description,
            actors=[item.actorName for item in data.casts],
            poster=data.packageImage,
            thumb=data.keyVisualImage,
            tags=[item.name for item in data.genres],
            release=data.startPublicAt,  # 2025-05-17T20:00:00Z
            year=str(data.productionYear),
            score=str(data.reviewSummary.averagePoint),
            directors=[item.staffName for item in data.staffs if item.roleName == "監督"],
            studio=studio,
            publisher=studio,
            external_id=detail_url,
        )

    async def fetch_and_parse(self, ctx: DMMContext, detail_url: str, parser: DetailPageParser) -> CrawlerData:
        html, error = await self._fetch_detail(ctx, detail_url)
        if html is None:
            raise CralwerException(f"详情页请求失败: {error}")
        ctx.debug(f"详情页请求成功: {detail_url=}")
        page = Selector(text=html)
        _check_page(page)
        data = await parser.parse(ctx, page, external_id=detail_url)
        if not is_valid(data.title) and not is_valid(data.thumb) and not is_valid(data.outline):
            raise CralwerException("DMM 详情页缺少影片信息")
        return data

    @override
    async def _fetch_detail(self, ctx: DMMContext, url: str, use_browser=None) -> tuple[str | None, str]:
        if parse_category(url) != Category.DIGITAL:
            return await super()._fetch_detail(ctx, url, False)  # 对于确定不需要浏览器的, 强制不使用
        return await super()._fetch_detail(ctx, url, None)

    @override
    async def post_process(self, ctx, res):
        if not res.number:
            res.number = ctx.input.number
        res.image_download = "VR" in res.title
        res.originaltitle = res.title
        res.originalplot = res.outline
        # check aws image
        if res.thumb and "pics.dmm.co.jp" in res.thumb:
            aws_urls = [
                res.thumb.replace("pics.dmm.co.jp", "awsimgsrc.dmm.co.jp/pics_dig").replace("/adult/", "/"),
                f"https://awsimgsrc.dmm.co.jp/pics_dig/digital/video/{ctx.number_00}/{ctx.number_00}pl.jpg",
                f"https://awsimgsrc.dmm.co.jp/pics_dig/digital/video/{ctx.number_no_00}/{ctx.number_no_00}pl.jpg",
            ]
            for aws_url in aws_urls:
                if await check_url(aws_url):
                    ctx.debug(f"use aws image: {aws_url}")
                    res.thumb = aws_url
                    break
        res.poster = res.thumb.replace("pl.jpg", "ps.jpg")
        if not res.publisher:
            res.publisher = res.studio
        if len(res.release) >= 4:
            res.year = res.release[:4]
        return res

    @override
    async def _parse_detail_page(self, ctx, html: Selector, detail_url: str) -> CrawlerData | None:
        raise NotImplementedError
