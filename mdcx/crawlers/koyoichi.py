"""作品介绍备用来源。商品页的价格说明和推荐作品不作为简介。"""

import re
from urllib.parse import urlsplit

from parsel import Selector

from mdcx.config.enums import Website
from mdcx.number import numbers_match

from .base import BaseCrawler, Context, CralwerException, CrawlerData
from .base.jsonld import product_code


def _article_path(number: str) -> str:
    key = product_code(number, 5).replace("-", "").lower()
    return f"/articles/{key}-new-release"


class KoyoichiCrawler(BaseCrawler):
    @classmethod
    def site(cls) -> Website:
        return Website.KOYOICHI

    @classmethod
    def base_url_(cls) -> str:
        return "https://koyoichi.com"

    def _direct_url(self, ctx: Context) -> str:
        return self.base_url + _article_path(ctx.input.number)

    async def _parse_detail_page(self, ctx: Context, html: Selector, detail_url: str) -> CrawlerData:
        heading = html.xpath("normalize-space(//h1[1])").get("")
        match = re.match(r"^【([A-Za-z0-9_-]+)】", heading)
        if not match or (ctx.input.number and not numbers_match(ctx.input.number, match[1])):
            raise CralwerException("Koyoichi 文章标题番号缺失或不符")
        canonical = html.css('link[rel="canonical"]::attr(href)').get("")
        path = _article_path(match[1])
        if urlsplit(canonical).path.rstrip("/") != path or urlsplit(detail_url).path.rstrip("/") != path:
            raise CralwerException("Koyoichi 文章商品编号不符")
        # 只接受明确的作品说明段落，不读取价格、评分、预约建议或整篇文章。
        outline = html.xpath(
            'normalize-space(//h2[normalize-space(.)="公式説明から分かること" or normalize-space(.)="作品概要"]'
            "/following-sibling::*[1][self::p])"
        ).get("")
        if not outline:
            raise CralwerException("Koyoichi 未找到作品介绍")
        return CrawlerData(number=match[1], outline=outline, originalplot=outline)
