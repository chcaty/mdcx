import re
from urllib.parse import urljoin, urlsplit

from parsel import Selector

from mdcx.config.enums import Website
from mdcx.number import numbers_match

from .base import BaseCrawler, Context, CralwerException, CrawlerData
from .base.jsonld import product_code


def _heading_code(heading: str) -> str:
    return re.split(r"[｜|]", heading, maxsplit=1)[0].strip()


class VoiceAviCrawler(BaseCrawler):
    @classmethod
    def site(cls) -> Website:
        return Website.VOICEAVI

    @classmethod
    def base_url_(cls) -> str:
        return "https://voice-avi.com"

    async def _generate_search_url(self, ctx: Context) -> str:
        return f"{self.base_url}/?s={product_code(ctx.input.number, 3)}"

    async def _parse_search_page(self, ctx: Context, html: Selector, search_url: str) -> str | None:
        # 搜索结果还会包含演员日程，不能直接拿第一条。
        for card in html.css("h2.entry-card-title"):
            if not numbers_match(ctx.input.number, _heading_code(card.xpath("string(.)").get(""))):
                continue
            href = card.xpath("ancestor::a[1]/@href | .//a/@href").get()
            if href:
                url = urljoin(search_url, href)
                if urlsplit(url).netloc == urlsplit(search_url).netloc and urlsplit(url).scheme in ("http", "https"):
                    return url
        return None

    async def _parse_detail_page(self, ctx: Context, html: Selector, detail_url: str) -> CrawlerData:
        code = _heading_code(html.css("h1.entry-title").xpath("string(.)").get(""))
        if not code or (ctx.input.number and not numbers_match(ctx.input.number, code)):
            raise CralwerException(f"Voice AVI 详情页番号不符，预期 {ctx.input.number}，实际 {code}")
        # 只读取该小节紧邻的正文，避免把样片推广、演员信息或相关文章作为剧情。
        outline = html.xpath('normalize-space(//h2[contains(., "作品概要")]/following-sibling::*[1][self::p])').get("")
        if not outline:
            raise CralwerException("Voice AVI 详情页缺少作品概要")
        return CrawlerData(number=code, outline=outline, originalplot=outline)
