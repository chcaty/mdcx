import re

from lxml import etree

from ..config.enums import Website
from .base import BaseCrawler, Context, CralwerException, CrawlerData, split_values


def get_web_number(html, number):
    result = html.xpath("//dt[contains(text(),'作品番号')]/following-sibling::dd/text()")
    return result[0].strip() if result else number


def get_title(html):
    result = html.xpath('//div[@id="works_pic"]/ul/li/h5/text()')
    return result[0].strip() if result else ""


def get_actor(html):
    try:
        actor_list = html.xpath('//span[@class="yaku"]/a/text()')
        result = ",".join(actor_list)
    except Exception:
        result = ""
    return result


def get_director(html):
    result = html.xpath("string(//dt[contains(text(),'監督')]/following-sibling::dd)")
    return result


def get_extrafanart(html):
    result = html.xpath('//div[@class="gasatsu_images_pc"]/div/div/a/@href')
    for i in range(len(result)):
        result[i] = "https://www.giga-web.jp" + result[i]
    return result


def get_release(html):
    result = html.xpath("//dt[contains(text(),'リリース')]/following-sibling::dd/text()")
    return result[0].replace("/", "-") if result else ""


def get_year(release):
    try:
        result = str(re.search(r"\d{4}", release).group())
        return result
    except Exception:
        return release


def get_runtime(html):
    result = html.xpath("//dt[contains(text(),'収録時間')]/following-sibling::dd/text()")
    if result:
        result = re.findall(r"\d+", result[0])
    return result[0] if result else ""


def get_score(html):
    result = re.findall(r"5点満点中 <b>(.+)<", html)
    return result[0] if result else ""


def get_tag(html):
    result = html.xpath('//div[@id="tag_main"]/a/text()')
    return ",".join(result) if result else ""


def get_cover(html):
    result = html.xpath('//div[@class="smh"]/li/ul/li/a/@href')
    cover = result[0].replace("http://", "https://") if result else ""
    result = html.xpath('//div[@class="smh"]/li/ul/li/a/img/@src')
    poster = result[0] if result else cover.replace("pac_l", "pac_s")
    if not poster:  # tre-82
        result = html.xpath('//div[@class="smh"]/li/img/@src')
        poster = result[0] if result else ""
        cover = poster.replace("pac_s", "pac_l")
    return poster, cover


def get_outline(html):
    a = html.xpath('//div[@id="story_list2"]/ul/li[@class="story_window"]/text()')
    a = a[0].replace("[BAD END]", "").strip() if a else ""
    b = html.xpath('//div[@id="eye_list2"]/ul/li[@class="story_window"]/text()')
    b = b[0].replace("[BAD END]", "").strip() if b else ""
    return (a + "\n" + b).strip()


def get_real_url(html, number):
    result = html.xpath('//div[@class="search_sam_box"]')
    for each in result:
        href = each.xpath("a/@href")
        title = each.xpath("string()")
        if f"（{number.upper()}）" in title and href:
            return "https://www.giga-web.jp" + href[0]
    return ""


class GigaCrawler(BaseCrawler):
    @classmethod
    def site(cls) -> Website:
        return Website.GIGA

    @classmethod
    def base_url_(cls) -> str:
        return "https://www.giga-web.jp"

    async def get_trailer(self, ctx: Context, real_url):
        # https://www.giga-web.jp/product/index.php?product_id=6841
        # https://www.giga-web.jp/product/player_sample.php?id=6841&q=h
        url = real_url.replace("index.php?product_id=", "player_sample.php?id=") + "&q=h"
        html, error = await self.async_client.get_text(url)
        if html is not None:
            # <source src="https://cdn-dl.webstream.ne.jp/gigadlcdn/dl/X4baSNNrcDfRdCiSN4we_s_sample/ghov28_6000.mp4" type='video/mp4'>
            result = re.findall(r'<source src="([^"]+)', html)
        return result[0] if result else ""

    async def _scrape(self, ctx: Context) -> CrawlerData:
        number = ctx.input.number
        appoint_url = ctx.input.appoint_url
        real_url = appoint_url
        image_cut = "right"
        image_download = True
        url_search = ""
        mosaic = "有码"

        if not real_url:
            # 通过搜索获取real_url https://www.giga-web.jp/search/?keyword=GHOV-22
            url_search = f"{self.base_url}/search/?keyword={number}"
            ctx.debug(f"搜索地址: {url_search} ")
            html_search = await self._request_text(ctx, url_search, search=True)
            if "/cookie_set.php" in html_search:
                url_cookies = self.base_url + "/cookie_set.php"
                await self._request_text(ctx, url_cookies)
                html_search = await self._request_text(ctx, url_search, search=True)
            html = etree.fromstring(html_search, etree.HTMLParser())
            real_url = get_real_url(html, number)
            if not real_url:
                raise CralwerException("搜索结果: 未匹配到番号！")
        if real_url:
            ctx.debug(f"番号地址: {real_url}")
            html_content = await self._request_text(ctx, real_url)
            html_info = etree.fromstring(html_content, etree.HTMLParser())
            title = get_title(html_info)
            if not title:
                raise CralwerException("数据获取失败: 未获取到title！")
            number = get_web_number(html_info, number)
            outline = get_outline(html_info)
            actor = get_actor(html_info)
            poster, cover_url = get_cover(html_info)
            release = get_release(html_info)
            year = get_year(release)
            runtime = get_runtime(html_info)
            score = get_score(html_content)
            tag = get_tag(html_info)
            series = ""
            director = get_director(html_info)
            studio = "GIGA"
            publisher = "GIGA"
            extrafanart = get_extrafanart(html_info)
            trailer = await self.get_trailer(ctx, real_url)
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
                image_cut=image_cut,
                mosaic=mosaic,
                external_id=real_url,
            )
        raise CralwerException("未找到匹配的详情页")
