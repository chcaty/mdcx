import re
from urllib.parse import urljoin, urlsplit

from lxml import etree

from ..config.crawler_options import OFFICIAL_SITES
from ..config.enums import Website
from ..crawlers import prestige
from ..number import get_number_letters, numbers_match
from .base import BaseCrawler, Context, CralwerException, CrawlerData, split_values


def get_title(html):
    result = html.xpath('//h2[@class="p-workPage__title"]/text()')
    return result[0].strip() if result else ""


def get_actor(html):
    actor_list = html.xpath(
        '//a[@class="c-tag c-main-bg-hover c-main-font c-main-bd" and contains(@href, "/actress/")]/text()'
    )
    new_list = [each.strip() for each in actor_list]
    return ",".join(new_list)


def get_outline(html):
    return html.xpath('string(//p[@class="p-workPage__text"])')


def get_studio(html):
    result = html.xpath('string(//div[contains(text(), "製作商")]/following-sibling::div)')
    return result.strip()


def get_runtime(html):
    result = html.xpath('//div[@class="th" and text()="収録時間"]/following-sibling::div/div/p/text()')
    return result[0].replace("分", "").strip() if result else ""


def get_series(html):
    result = html.xpath('//div[@class="th" and contains(text(), "シリーズ")]/following-sibling::div/a/text()')
    return result[0].strip() if result else ""


def get_publisher(html):
    publisher = ""
    studio = ""
    result_1 = html.xpath('//meta[@name="description"]/@content')
    if result_1:
        result_2 = re.findall(r"【公式】([^(]+)\(([^\)]+)", result_1[0])
        publisher, studio = result_2[0] if result_2 else ("", "")
    result = html.xpath('//div[@class="th" and contains(text(), "レーベル")]/following-sibling::div/a/text()')
    publisher = result[0].strip() if result else publisher
    return publisher.replace("　", " "), studio


def get_director(html):
    result = html.xpath('//div[@class="th" and contains(text(), "監督")]/following-sibling::div/div/p/text()')
    return result[0].strip() if result else ""


def get_trailer(html):
    result = html.xpath('//div[@class="video"]/video/@src')
    return result[0] if result else ""


def get_release(html):
    result = html.xpath('//div[contains(text(), "発売日")]/following-sibling::div/div/a/text()')
    return result[0].replace("年", "-").replace("月", "-").replace("日", "") if result else ""


def get_year(release):
    if r := re.search(r"\d{4}", release):
        result = r.group()
        return result
    return release


def get_tag(html):
    result = html.xpath('//div[contains(text(), "ジャンル")]/following-sibling::div/div/a/text()')
    return ",".join(result).replace(",Blu-ray（ブルーレイ）", "")


def get_real_url(html, number):
    result = html.xpath('//a[@class="img hover"]')
    for each in result:
        href = each.get("href", "")
        code = urlsplit(href).path.rstrip("/").rsplit("/", 1)[-1]
        if numbers_match(number, code):
            return href, each.xpath("string(img/@data-src)")
    return "", ""


def get_cover(html):
    result = html.xpath('//img[@class="swiper-lazy"]/@data-src')
    return (result.pop(0), result) if result else ("", [])


class OfficialCrawler(BaseCrawler):
    @classmethod
    def site(cls) -> Website:
        return Website.OFFICIAL

    @classmethod
    def base_url_(cls) -> str:
        return ""

    async def _scrape(self, ctx: Context) -> CrawlerData:
        number = ctx.input.number
        appoint_url = ctx.input.appoint_url

        official_url = self.base_url or OFFICIAL_SITES.get(get_number_letters(number))
        if official_url == "https://www.prestige-av.com":
            return await prestige.PrestigeCrawler(self.async_client, options=self.options)._scrape(ctx)
        real_url = appoint_url
        poster = ""
        if not real_url:
            if not official_url:
                raise CralwerException("不在官网番号前缀列表中")
            url_search = official_url + "/search/list?keyword=" + number.replace("-", "")
            html_search = await self._request_text(ctx, url_search, search=True)
            html = etree.fromstring(html_search, etree.HTMLParser())
            real_url, poster = get_real_url(html, number)
            if not real_url:
                raise CralwerException("搜索结果: 未匹配到番号！")
            real_url = urljoin(official_url, real_url)
        html_content = await self._request_text(ctx, real_url)
        html_info = etree.fromstring(html_content, etree.HTMLParser())
        title = get_title(html_info)
        if not title:
            raise CralwerException("数据获取失败: 未获取到title！")
        cover_url, extrafanart = get_cover(html_info)
        outline = get_outline(html_info)
        actor = get_actor(html_info)
        release = get_release(html_info)
        year = get_year(release)
        series = get_series(html_info)
        publisher, studio = get_publisher(html_info)
        tag = get_tag(html_info)
        director = get_director(html_info)
        runtime = get_runtime(html_info)
        trailer = get_trailer(html_info)
        score = ""
        image_download = False
        if "VR" in number.upper():
            image_download = True
        return CrawlerData(
            number=number,
            title=title,
            originaltitle=title,
            actors=split_values(actor),
            outline=outline,
            originalplot=outline,
            tags=split_values(tag),
            release=release,
            year=year,
            runtime=runtime,
            score=score,
            series=series,
            directors=split_values(director),
            studio=studio,
            publisher=publisher,
            thumb=cover_url,
            poster=poster,
            extrafanart=extrafanart,
            trailer=trailer,
            image_download=image_download,
            mosaic="有码",
            external_id=real_url,
        )
