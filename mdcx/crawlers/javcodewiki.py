import re

from parsel import Selector

from mdcx.config.enums import Website

from .base import BaseCrawler, Context, CralwerException, CrawlerData
from .base.jsonld import names, product_code, read_work, release_date


class JavCodeWikiCrawler(BaseCrawler):
    @classmethod
    def site(cls) -> Website:
        return Website.JAVCODEWIKI

    @classmethod
    def base_url_(cls) -> str:
        return "https://javcodewiki.com"

    def _direct_url(self, ctx: Context) -> str:
        code = product_code(ctx.input.number, 3)
        return f"{self.base_url}/work/{code.lower()}.html"

    async def _parse_detail_page(self, ctx: Context, html: Selector, detail_url: str) -> CrawlerData:
        work = read_work(html, "CreativeWork", ctx.input.number)
        actors = names(work.get("actor"))
        studio = ", ".join(names(work.get("productionCompany")))
        release = release_date(work.get("datePublished")) or release_date(
            html.xpath("string(//dt[.='发行日期' or .='发售日期']/following-sibling::dd[1])").get()
        )
        status = html.css(".status").xpath("normalize-space(.)").get("")
        minutes = re.search(r"(\d+)\s*分钟", status)
        if not (actors or studio or release or minutes):
            raise CralwerException("JAV CodeWiki 未提供可用的作品字段")
        # name 仅为番号，og:image 是网站图标。
        return CrawlerData(
            number=work["identifier"],
            actors=actors,
            all_actors=actors.copy(),
            studio=studio,
            release=release,
            year=release[:4],
            runtime=minutes[1] if minutes else "",
            external_id=detail_url,
        )
