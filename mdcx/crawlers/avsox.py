import re

from lxml import etree

from ..base.web import get_avsox_domain
from ..config.enums import Website
from .base import BaseCrawler, Context, CralwerException, CrawlerData, split_values


def get_actor(html):
    result = ",".join(html.xpath("//div[@id='avatar-waterfall']/a/span/text()"))
    return result


def get_web_number(html):
    result = html.xpath('//div[@class="col-md-3 info"]/p/span[@style="color:#CC0000;"]/text()')
    return result[0] if result else ""


def get_title(html):
    result = html.xpath('//div[@class="container"]/h3/text()')
    return result[0] if result else ""


def get_cover(html):
    result = html.xpath('//a[@class="bigImage"]/@href')
    return result[0] if result else ""


def get_poster(html, count):
    poster_url = html.xpath("//div[@id='waterfall']/div[" + str(count) + "]/a/div[@class='photo-frame']/img/@src")[0]
    return poster_url


def get_tag(html):
    result = html.xpath('//span[@class="genre"]/a/text()')
    return ",".join(result)


def get_release(html):
    result = html.xpath(
        '//span[contains(text(),"发行时间:") or contains(text(),"發行日期:") or contains(text(),"発売日:")]/../text()'
    )
    return result[0].strip() if result else ""


def get_year(release):
    return release[:4] if release else release


def get_runtime(html):
    result = html.xpath(
        '//span[contains(text(),"长度:") or contains(text(),"長度:") or contains(text(),"収録時間:")]/../text()'
    )
    return re.findall(r"(\d+)", result[0])[0] if result else ""


def get_series(html):
    result = html.xpath('//p/a[contains(@href,"/series/")]/text()')
    return result[0].strip() if result else ""


def get_studio(html):
    result = html.xpath('//p/a[contains(@href,"/studio/")]/text()')
    return result[0].strip() if result else ""


def get_real_url(number, html):
    page_url = ""
    url_list = html.xpath('//*[@id="waterfall"]/div/a/@href')
    i = 0
    if url_list:
        for i in range(1, len(url_list) + 1):
            number_get = str(
                html.xpath('//*[@id="waterfall"]/div[' + str(i) + ']/a/div[@class="photo-info"]/span/date[1]/text()')
            ).strip(" ['']")
            if number.upper().replace("-PPV", "") == number_get.upper().replace("-PPV", ""):
                page_url = "https:" + url_list[i - 1]
                break
    return page_url, i


class AvsoxCrawler(BaseCrawler):
    @classmethod
    def site(cls) -> Website:
        return Website.AVSOX

    @classmethod
    def base_url_(cls) -> str:
        return "https://avsox.click"

    async def _scrape(self, ctx: Context) -> CrawlerData:
        number = ctx.input.number
        appoint_url = ctx.input.appoint_url
        real_url = appoint_url
        title = ""
        cover_url = ""
        poster_url = ""
        image_download = False
        image_cut = "center"

        if not real_url:
            avsox_url = (
                self.base_url if self.base_url != self.base_url_() else await get_avsox_domain(client=self.async_client)
            )
            url_search = f"{avsox_url}/cn/search/{number}"
            ctx.debug(f"搜索地址: {url_search} ")
            response = await self._request_text(ctx, url_search, search=True)
            html_search = etree.fromstring(response, etree.HTMLParser())
            real_url, count = get_real_url(number, html_search)
            if not real_url:
                raise CralwerException("搜索结果: 未匹配到番号！")
            poster_url = get_poster(html_search, count)
            if poster_url:
                image_download = True
        ctx.debug(f"番号地址: {real_url} ")
        htmlcode = await self._request_text(ctx, real_url)
        html = etree.fromstring(htmlcode, etree.HTMLParser())
        actor = get_actor(html)
        web_number = get_web_number(html)
        title = get_title(html).replace(web_number + " ", "").strip()
        if not title:
            raise CralwerException("数据获取失败: 未获取到title！")
        cover_url = get_cover(html)
        tag = get_tag(html)
        release = get_release(html)
        year = get_year(release)
        runtime = get_runtime(html)
        series = get_series(html)
        studio = get_studio(html)
        return CrawlerData(
            number=number,
            title=title,
            originaltitle=title,
            actors=split_values(actor),
            tags=split_values(tag),
            release=release,
            year=year,
            runtime=runtime,
            series=series,
            studio=studio,
            publisher=studio,
            external_id=real_url,
            thumb=cover_url,
            poster=poster_url,
            image_download=image_download,
            image_cut=image_cut,
            mosaic="无码",
        )
