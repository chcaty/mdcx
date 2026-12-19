import re
from urllib.parse import urljoin

from parsel import Selector

from ..config.enums import Website
from .base import BaseCrawler, Context, CralwerException, CrawlerData


class Kin8Crawler(BaseCrawler):
    @classmethod
    def site(cls) -> Website:
        return Website.KIN8

    @classmethod
    def base_url_(cls) -> str:
        return "https://www.kin8tengoku.com"

    def _direct_url(self, ctx: Context) -> str:
        match = re.search(r"KIN8(?:TENGOKU)?-?(\d{3,})", ctx.input.number, re.I)
        if not match:
            raise CralwerException(f"未识别到 KIN8 番号 {ctx.input.number}")
        return f"{self.base_url}/movie/{match[1]}"

    async def _parse_detail_page(self, ctx: Context, html: Selector, detail_url: str) -> CrawlerData:
        match = re.search(r"/(?:movie|moviepages)/(\d+)", detail_url)
        if not match:
            raise CralwerException("未识别到 KIN8 详情页编号")
        key = match[1]
        info = html.css('[class*="Movie_Detail_info__"]')
        title = html.css("p.sub_title::text").get(default="").strip()
        if info:
            title = html.css("title::text").get(default="").partition("|")[0].strip()
        if not title:
            raise CralwerException("KIN8 未找到影片标题")
        cover = html.css('video::attr(poster), meta[property="og:image"]::attr(content)').get()
        if cover and (poster_id := re.search(r"/(\d+)/pht/", cover)) and poster_id[1] != key:
            raise CralwerException("KIN8 详情页编号不符")
        cover = urljoin(detail_url, cover or f"/{key}/pht/1.jpg")
        outline = html.css('[class*="Movie_Detail_memo__"]::text, #comment::text').get(default="").strip()
        actors = html.css('[class*="Movie_Detail_actor__"] a::text, .icon a[href*="listpages/actor"]::text').getall()
        tags = info.css('a[href*="/listpages/"]:not([href*="actor"]):not([href*="vip"])::text').getall()
        if not tags:
            tags = html.xpath('//td[contains(., "カテゴリー")]/following-sibling::td//a/text()').getall()
        release = html.xpath('normalize-space(//td[contains(., "更新日")]/following-sibling::td)').get(default="")
        duration = html.xpath('normalize-space(//td[contains(., "再生時間")]/following-sibling::td)').get(default="")
        parts = duration.split(":")
        minutes = ""
        if len(parts) in (2, 3) and all(x.isdecimal() for x in parts):
            minutes = str(int(parts[-2]) + (60 * int(parts[0]) if len(parts) == 3 else 0))
        return CrawlerData(
            number=f"KIN8-{key}",
            title=title,
            originaltitle=title,
            actors=actors,
            outline=outline,
            originalplot=outline,
            tags=tags,
            release=release,
            year=release[:4],
            runtime=minutes,
            studio="kin8tengoku",
            publisher="kin8tengoku",
            thumb=cover,
            poster=cover,
            extrafanart=[urljoin(detail_url, src) for src in html.css("img.white_gallery::attr(src)").getall()],
            trailer=f"https://smovie.kin8tengoku.com/sample_mobile_template/{key}/hls-1800k.mp4",
            image_download=False,
            mosaic="无码",
        )
