import re
from urllib.parse import urljoin, urlsplit

from parsel import Selector

from mdcx.config.enums import Website
from mdcx.number import numbers_match

from .base import BaseCrawler, Context, CralwerException, CrawlerData
from .base.jsonld import product_code, release_date


def _credits(html: Selector, detail_url: str, credits: str) -> tuple[list[str], dict[str, str]]:
    names = []
    thumbs = {}
    for image in html.css("img[alt]"):
        name = image.attrib["alt"].strip()
        src = image.attrib.get("data-src") or image.attrib.get("src") or ""
        url = urljoin(detail_url, src)
        parsed = urlsplit(url)
        if not name or not re.fullmatch(r"/idolimages/thumb/[\w-]+\.(webp|jpg|png)", parsed.path, re.I):
            continue
        if not re.search(rf"(?<!\w){re.escape(name)}(?!\w)", credits):
            continue
        if name not in names:
            names.append(name)
        if parsed.scheme == "https" and parsed.netloc == urlsplit(detail_url).netloc:
            if not re.search(r"placeholder|noimage|default|unknown", parsed.path, re.I):
                thumbs.setdefault(name, url)
    return names, thumbs


class JavDatabaseCrawler(BaseCrawler):
    @classmethod
    def site(cls) -> Website:
        return Website.JAVDATABASE

    @classmethod
    def base_url_(cls) -> str:
        return "https://www.javdatabase.com"

    def _direct_url(self, ctx: Context) -> str:
        return f"{self.base_url}/movies/{product_code(ctx.input.number, 3).lower()}/"

    async def _parse_detail_page(self, ctx: Context, html: Selector, detail_url: str) -> CrawlerData:
        # 只在作品信息区读取标签，忽略下方推荐和自动拼接的英文介绍。
        text = " ".join(html.xpath("//body//text()[not(ancestor::script or ancestor::style)]").getall())
        text = " ".join(text.split()).partition("Favorite:")[0]
        dvd = re.search(r"\bDVD ID:\s*([A-Za-z0-9_-]+)\b", text)
        if not dvd or (ctx.input.number and not numbers_match(ctx.input.number, dvd[1])):
            raise CralwerException(f"JAVDatabase 详情页 DVD ID 缺失或不符，预期 {ctx.input.number}")
        info = text[dvd.end() :]
        title = re.search(r"\bTitle:\s*(.+?)(?: JAV Series:|$)", text[: dvd.start()].strip())
        content = re.search(r"\bContent ID:\s*([\w-]+)", info)
        release = release_date(info.partition("Release Date:")[2])
        runtime = re.search(r"\bRuntime:\s*(\d+)\s*min", info)
        studio = re.search(r"\bStudio:\s*(.*?)\s*(?:Director:|Genre\(s\):|Idol\(s\)/Actress\(es\):)", info)
        actors, photos = _credits(html, detail_url, info.partition("Idol(s)/Actress(es):")[2])
        if not (title or actors or runtime or studio or release):
            raise CralwerException("JAVDatabase 未提供可用的作品字段")
        return CrawlerData(
            number=dvd[1],
            title=title[1].strip() if title else "",
            fanza_id=content[1] if content else "",
            release=release,
            year=release[:4],
            studio=studio[1] if studio else "",
            runtime=runtime[1] if runtime else "",
            actors=actors,
            all_actors=actors.copy(),
            actor_thumbs=photos,
        )
