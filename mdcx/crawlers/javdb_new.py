import re
from http.cookies import CookieError, SimpleCookie
from typing import override
from urllib.parse import urljoin

from parsel import Selector
from patchright._impl._api_structures import SetCookieParam

from ..config.manager import manager
from ..config.models import Website
from ..models.types import CrawlerResult
from ..number import numbers_match, split_number
from .base import BaseCrawler, CralwerException, CrawlerData, DetailPageParser, extract_all_texts, extract_text


class Parser(DetailPageParser):
    async def number(self, ctx, html: Selector) -> str:
        return html.css(".copy-to-clipboard::attr(data-clipboard-text)").get("").strip()

    async def title(self, ctx, html: Selector) -> str:
        return html.css("h2.title .current-title").xpath("normalize-space(.)").get("")

    async def originaltitle(self, ctx, html: Selector) -> str:
        return html.css("h2.title .origin-title").xpath("normalize-space(.)").get("")

    async def actors(self, ctx, html: Selector) -> list[str]:
        # 新页面直接标记演员链接，旧页面在链接后放置性别标记。
        links = html.css("a.actor-female, strong.female").xpath("self::a | self::strong/preceding-sibling::a[1]")
        return list(dict.fromkeys(links.xpath("normalize-space(.)").getall()))

    async def all_actors(self, ctx, html: Selector) -> list[str]:
        links = html.css('.panel-block span.value a[href*="/actors/"], a.actor-female, a.actor-male')
        if not links:
            links = html.css("strong.female, strong.male").xpath("../a")
        return list(dict.fromkeys(links.xpath("normalize-space(.)").getall()))

    async def studio(self, ctx, html: Selector) -> str:
        return extract_text(
            html,
            '//strong[contains(text(),"片商:")]/../span/a/text()',
            '//strong[contains(text(),"Maker:")]/../span/a/text()',
        )

    async def publisher(self, ctx, html: Selector) -> str:
        return extract_text(
            html,
            '//strong[contains(text(),"發行:")]/../span/a/text()',
            '//strong[contains(text(),"Publisher:")]/../span/a/text()',
        )

    async def runtime(self, ctx, html: Selector) -> str:
        result = extract_text(
            html,
            '//strong[contains(text(),"時長")]/../span/text()',
            '//strong[contains(text(),"Duration:")]/../span/text()',
        )
        return result.replace(" 分鍾", "").replace(" minute(s)", "")

    async def series(self, ctx, html: Selector) -> str:
        return extract_text(
            html,
            '//strong[contains(text(),"系列:")]/../span/a/text()',
            '//strong[contains(text(),"Series:")]/../span/a/text()',
        )

    async def release(self, ctx, html: Selector) -> str:
        return extract_text(
            html,
            '//strong[contains(text(),"日期:")]/../span/text()',
            '//strong[contains(text(),"Released Date:")]/../span/text()',
        )

    async def year(self, ctx, html: Selector) -> str:
        release_date = await self.release(ctx, html)
        try:
            result = re.search(r"\d{4}", release_date)
            return result.group() if result else release_date
        except Exception:
            return release_date

    async def tags(self, ctx, html: Selector) -> list[str]:
        tags = extract_all_texts(
            html,
            '//strong[contains(text(),"類別:")]/../span/a/text()',
            '//strong[contains(text(),"Tags:")]/../span/a/text()',
        )
        tags = [tag.replace("\\xa0", "").replace("'", "").replace(" ", "").strip() for tag in tags if tag.strip()]
        return list(dict.fromkeys(tags))

    async def thumb(self, ctx, html: Selector) -> str:
        return extract_text(html, "//img[@class='video-cover']/@src")

    async def extrafanart(self, ctx, html: Selector) -> list[str]:
        return extract_all_texts(html, "//div[@class='tile-images preview-images']/a[@class='tile-item']/@href")

    async def trailer(self, ctx, html: Selector) -> str:
        return extract_text(html, "//video[@id='preview-video']/source/@src")

    async def directors(self, ctx, html: Selector) -> list[str]:
        return extract_all_texts(
            html,
            '//strong[contains(text(),"導演:")]/../span/a/text()',
            '//strong[contains(text(),"Director:")]/../span/a/text()',
        )

    async def score(self, ctx, html: Selector) -> str:
        result = extract_text(html, "//span[@class='score-stars']/../text()")
        try:
            score_match = re.search(r"(\d{1}\.\d+)(分|,)", result)
            return score_match.group(1) if score_match else ""
        except Exception:
            return ""

    async def wanted(self, ctx, html: Selector) -> str:
        html_text = html.get()
        result = re.search(r"(\d+)(人想看| want to watch it)", html_text)
        return result.group(1) if result else ""

    async def image_cut(self, ctx, html: Selector) -> str:
        return "right"

    async def image_download(self, ctx, html: Selector) -> bool:
        return False


class JavdbCrawler(BaseCrawler):
    parser = Parser()

    @classmethod
    @override
    def site(cls) -> Website:
        return Website.JAVDB

    @classmethod
    @override
    def base_url_(cls) -> str:
        return "https://javdb.com"

    @override
    def _get_headers(self, ctx) -> dict[str, str] | None:
        if manager.config.javdb:
            return {"cookie": manager.config.javdb}

    @override
    def _get_cookies_browser(self, ctx) -> list[SetCookieParam] | None:
        if not manager.config.javdb:
            return None
        cookies = SimpleCookie()
        try:
            cookies.load(manager.config.javdb)
        except CookieError:
            ctx.debug("JavDB 的 Cookie 格式无效")
            return None
        return [SetCookieParam(name=k, value=v.value, url=self.base_url + "/") for k, v in cookies.items()]

    @override
    async def _generate_search_url(self, ctx) -> list[str]:
        number = ctx.input.number.strip()

        # 处理日期格式的番号
        if "." in number:
            old_date = re.findall(r"\D+(\d{2}\.\d{2}\.\d{2})$", number)
            if old_date:
                old_date = old_date[0]
                new_date = "20" + old_date
                number = number.replace(old_date, new_date)

        search_url = f"{self.base_url}/search?q={number}&locale=zh"
        ctx.debug(f"搜索地址: {search_url}")
        return [search_url]

    @override
    async def _parse_search_page(self, ctx, html: Selector, search_url: str) -> list[str] | None:
        html_text = html._text or ""
        if "The owner of this website has banned your access based on your browser's behaving" in html_text:
            raise CralwerException(f"由于请求过多，javdb网站暂时禁止了你当前IP的访问！！点击 {search_url} 查看详情！")
        if "Due to copyright restrictions" in html_text:
            raise CralwerException(
                f"由于版权限制，javdb网站禁止了日本IP的访问！！请更换日本以外代理！点击 {search_url} 查看详情！"
            )

        # 获取搜索结果
        res_list = html.css("a.box[href]")
        if not res_list:
            return None

        info_list = []
        for each in res_list:
            href = extract_text(each, "@href")
            title = each.css(".video-title strong").xpath("normalize-space(.)").get("")
            meta = each.css(".meta::text").get("").strip()

            if href:
                info_list.append([href, title, meta])

        number = ctx.input.number.strip()
        if not number:
            return None
        for href, title, meta in info_list:
            if numbers_match(number, title or meta):
                return [urljoin(self.base_url, href)]

        # 常规番号不能用子串匹配，避免 OAE-320 命中 OAE-3200。
        if split_number(number):
            return None

        # 日期类等非标准番号可能分散在标题和日期两栏。
        for href, title, meta in info_list:
            if numbers_match(number, title + meta) or re.search(
                rf"(?<![A-Z0-9]){re.escape(number)}(?![A-Z0-9])", title, re.IGNORECASE
            ):
                return [urljoin(self.base_url, href)]

        return None

    @override
    async def _parse_detail_page(self, ctx, html: Selector, detail_url: str) -> CrawlerData | None:
        # 提取 javdbid
        javdbid = ""
        if r := re.search(r"/v/([a-zA-Z0-9]+)", detail_url):
            javdbid = r.group(1)
        result = await self.parser.parse(ctx, html, external_id=javdbid)
        if not result.title:
            raise CralwerException("JavDB 详情页缺少影片标题")
        expected = ctx.input.number
        if not ctx.input.appoint_url and split_number(expected):
            if not isinstance(result.number, str) or not numbers_match(expected, result.number):
                raise CralwerException(f"JavDB 详情页番号不符，预期 {expected}，实际 {result.number or '缺失'}")
        if not result.number:
            result.number = expected
        return result

    @override
    async def post_process(self, ctx, res: CrawlerResult) -> CrawlerResult:
        if not res.originaltitle:
            res.originaltitle = res.title
        res.poster = res.thumb.replace("/covers/", "/thumbs/")
        res.mosaic = "无码" if any(keyword in res.title for keyword in ["無碼", "無修正", "Uncensored"]) else "有码"
        if res.trailer.startswith("//"):
            res.trailer = "https:" + res.trailer
        return res
