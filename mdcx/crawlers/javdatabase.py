import re
from urllib.parse import urlencode, urljoin, urlsplit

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


def profile_for_thumb(url: str) -> str | None:
    # 从已核对作品的演职员缩略图定位本站主页，不访问外部链接。
    match = re.fullmatch(r"https://www\.javdatabase\.com/idolimages/thumb/([a-z0-9-]+)\.(?:webp|jpg|png)", url)
    if match and match[1] not in {"default", "unknown", "placeholder", "noimage"}:
        return f"https://www.javdatabase.com/idols/{match[1]}/"
    return None


def profile_japanese_name(url: str, html: str) -> str:
    page = Selector(text=html)
    canonical = page.css('link[rel="canonical"]::attr(href)').get("")
    if canonical.rstrip("/") != url.rstrip("/"):
        return ""
    names = page.xpath('//b[normalize-space(.)="JP:"]/following-sibling::text()[1]').getall()
    return names[0].strip() if len(names) == 1 else ""


class JavDatabaseCrawler(BaseCrawler):
    @classmethod
    def site(cls) -> Website:
        return Website.JAVDATABASE

    @classmethod
    def base_url_(cls) -> str:
        return "https://www.javdatabase.com"

    def _direct_url(self, ctx: Context) -> str:
        return f"{self.base_url}/movies/{product_code(ctx.input.number, 3).lower()}/"

    async def _detail(self, ctx: Context, detail_urls: list[str]) -> CrawlerData | None:
        try:
            return await super()._detail(ctx, detail_urls)
        except CralwerException as exc:
            if (
                ctx.input.appoint_url
                or not ctx.input.number
                or not any(marker in str(exc) for marker in ("HTTP 403", "安全验证未完成"))
            ):
                raise
            # 详情页与站内搜索的可用性不同。搜索卡片没有演员、片长和简介。
            ctx.debug(f"{exc}，改查 JAVDatabase 公开搜索卡片")
            code = product_code(ctx.input.number, 3)
            url = f"{self.base_url}/?{urlencode({'s': code})}"
            ctx.debug_info.search_urls = [url]
            text, error = await self._fetch_search(ctx, url)
            if not text:
                raise CralwerException(f"{exc}；站内搜索失败 {error}") from exc
            data = self._search_card(Selector(text), code, detail_urls[0])
            if not data:
                raise CralwerException(f"{exc}；搜索页未找到匹配的作品卡片") from exc
            return data

    def _search_card(self, html: Selector, code: str, detail_url: str) -> CrawlerData | None:
        for card in html.css("main .card-body"):
            number = card.css(".pcard a::text").get("").strip()
            if not numbers_match(code, number):
                continue
            links = card.css(".pcard a::attr(href), .mt-auto a::attr(href)").getall()
            if len(links) != 2 or any(urljoin(self.base_url, href) != detail_url for href in links):
                continue
            title = card.css(".mt-auto a").xpath("normalize-space(.)").get("")
            if not title or numbers_match(code, title):
                continue
            release = release_date(" ".join(card.css(".mt-auto::text").getall()))
            studio = card.css('a[href*="/studios/"]::text').get("").strip()
            image = card.css(".movie-cover-thumb img")
            src = image.attrib.get("data-src") or image.attrib.get("src", "")
            poster = urlsplit(urljoin(self.base_url, src))
            fanza = re.fullmatch(r"/covers/thumb/[\w-]+/([\w-]+)ps\.(?:webp|jpg|png)", poster.path, re.I)
            trusted = fanza and poster.scheme == "https" and poster.netloc == urlsplit(self.base_url).netloc
            return CrawlerData(
                number=number,
                title=title,
                release=release,
                year=release[:4],
                studio=studio,
                fanza_id=fanza[1] if fanza and trusted else "",
                poster=poster.geturl() if trusted else "",
                external_id=detail_url,
            )
        return None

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
