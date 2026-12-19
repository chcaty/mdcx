import re
from urllib.parse import urljoin, urlsplit

from parsel import Selector

from mdcx.config.enums import Website
from mdcx.number import numbers_match

from .base import BaseCrawler, Context, CralwerException, CrawlerData
from .base.jsonld import names, product_code, read_work, release_date


def _minutes(duration: object) -> str:
    if not isinstance(duration, str) or not (m := re.fullmatch(r"PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", duration)):
        return ""
    hours, minutes, seconds = (int(n or 0) for n in m.groups())
    total = hours * 60 + minutes + seconds // 60
    return str(total) if total else ""


def _cover(image: object, url: str) -> str:
    for value in image if isinstance(image, list) else [image]:
        if isinstance(value, dict):
            value = value.get("url") or value.get("contentUrl")
        if isinstance(value, str) and value.strip():
            cover = urljoin(url, value.strip())
            if urlsplit(cover).scheme in ("http", "https"):
                return cover
    return ""


class AvWhoCrawler(BaseCrawler):
    @classmethod
    def site(cls) -> Website:
        return Website.AVWHO

    @classmethod
    def base_url_(cls) -> str:
        return "https://avwho.com"

    def _direct_url(self, ctx: Context) -> str:
        return f"{self.base_url}/product/{product_code(ctx.input.number, 5)}"

    async def _parse_detail_page(self, ctx: Context, html: Selector, detail_url: str) -> CrawlerData:
        work = read_work(html, "Movie", ctx.input.number)
        title = work.get("name")
        if not isinstance(title, str) or not title.strip() or numbers_match(work["identifier"], title):
            raise CralwerException("AVWho 详情页缺少影片标题")
        outline = work.get("description")
        if not isinstance(outline, str) or "出演女優特定データ" in outline or outline.strip() == title.strip():
            outline = ""
        actors = names(work.get("actor"))
        release = release_date(work.get("datePublished"))
        thumb = _cover(work.get("image"), detail_url)
        # DMM 的 pl.jpg 是横版封面，ps.jpg 为同一商品的竖版图。
        poster = ""
        if urlsplit(thumb).hostname == "pics.dmm.co.jp" and thumb.endswith("pl.jpg"):
            poster = thumb.removesuffix("pl.jpg") + "ps.jpg"
        return CrawlerData(
            number=work["identifier"],
            title=title.strip(),
            originaltitle=title.strip(),
            outline=outline.strip(),
            originalplot=outline.strip(),
            actors=actors,
            all_actors=actors.copy(),
            directors=names(work.get("director")),
            studio=", ".join(names(work.get("productionCompany"))),
            release=release,
            year=release[:4],
            runtime=_minutes(work.get("duration")),
            thumb=thumb,
            poster=poster,
            image_download=False,
            external_id=detail_url,
        )
