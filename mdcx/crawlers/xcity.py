#!/usr/bin/python
import re

from lxml import etree

from ..config.enums import Website
from ..number import resolve_scraped_number
from .base import BaseCrawler, Context, CralwerException, CrawlerData, split_values


def getTitle(html):
    result = html.xpath('//span[@id="program_detail_title"]/text()')
    result = result[0] if result else ""
    return result


def getWebNumber(html, number):
    result = html.xpath('//span[@id="hinban"]/text()')
    return result[0] if result else ""


def getActor(html):
    try:
        result = str(html.xpath('//li[@class="credit-links"]/a/text()')).strip("['']").replace("'", "")
    except Exception:
        result = ""
    return result


def getCover(html):
    result = html.xpath('//div[@class="photo"]/p/a/@href')
    result = "https:" + result[0] if result else ""
    return result


def getOutline(html):
    result = html.xpath('//p[@class="lead"]/text()')
    result = result[0].strip().replace('"', "") if result else ""
    return result


def getRelease(html):
    result = html.xpath('//li/span[@class="koumoku" and (contains(text(), "発売日"))]/../text()')
    result = re.findall(r"[\d]+/[\d]+/[\d]+", str(result))
    result = result[0].replace("/", "-") if result else ""
    return result


def getYear(release):
    try:
        result = str(re.search(r"\d{4}", release).group())
        return result
    except Exception:
        return release[:4]


def getTag(html):
    result = html.xpath('//a[@class="genre"]/text()')
    if result:
        result = str(result).strip(" ['']").replace("'", "").replace(", ", ",").replace("\\n", "").replace("\\t", "")
    else:
        result = ""
    return result


def getStudio(html):
    result = html.xpath('//span[@id="program_detail_maker_name"]/text()')
    result = result[0].strip() if result else ""
    return result


def getPublisher(html):
    result = html.xpath('//span[@id="program_detail_label_name"]/text()')
    result = result[0].strip() if result else ""
    return result


def getRuntime(html):
    result = str(html.xpath('//span[@class="koumoku"][contains(text(), "収録時間")]/../text()'))
    result = re.findall(r"[\d]+", result)
    result = result[0].strip() if result else ""
    return result


def getDirector(html):
    result = html.xpath('//span[@id="program_detail_director"]/text()')
    result = result[0].replace("\\n", "").replace("\\t", "").strip() if result else ""
    return result


def getExtrafanart(html):
    result = html.xpath('//a[contains(@class, "thumb")]/@href')
    if result:
        result = (
            str(result)
            .replace("//faws.xcity.jp/scene/small/", "https://faws.xcity.jp/")
            .strip(" []")
            .replace("'", "")
            .replace(", ", ",")
        )
        result = result.split(",")
    else:
        result = ""
    return result


def getCoverSmall(html):
    result = html.xpath('//img[@class="packageThumb"]/@src')
    result = "https:" + result[0] if result else ""
    return result.replace("package/medium/", "")


def getSeries(html):
    result = html.xpath('//a[contains(@href, "series")]/span/text()')
    result = result[0] if result else ""
    return result


class XcityCrawler(BaseCrawler):
    @classmethod
    def site(cls) -> Website:
        return Website.XCITY

    @classmethod
    def base_url_(cls) -> str:
        return "https://xcity.jp"

    async def _scrape(self, ctx: Context) -> CrawlerData:
        number = ctx.input.number
        appoint_url = ctx.input.appoint_url

        real_url = appoint_url
        cover_url = ""
        poster_url = ""
        image_download = False
        image_cut = "right"

        if not real_url:
            url_search = self.base_url + "/result_published/?q=" + number.replace("-", "")
            ctx.debug(f"搜索地址: {url_search} ")
            html_search = await self._request_text(ctx, url_search, search=True)
            if "該当する作品はみつかりませんでした" in html_search:
                raise CralwerException("搜索结果: 未匹配到番号！")
            html = etree.fromstring(html_search, etree.HTMLParser())
            real_url = html.xpath("//table[@class='resultList']/tr/td/a/@href")
            if not real_url:
                raise CralwerException("搜索结果: 未匹配到番号！")
            else:
                real_url = self.base_url + real_url[0]
        if real_url:
            ctx.debug(f"番号地址: {real_url} ")
            html_content = await self._request_text(ctx, real_url)
            html_info = etree.fromstring(html_content, etree.HTMLParser())
            title = getTitle(html_info)  # 获取标题
            if not title:
                raise CralwerException("数据获取失败: 未获取到title！")
            web_number = getWebNumber(html_info, number)  # 获取番号，用来替换标题里的番号
            web_number = resolve_scraped_number(number, web_number)
            title = title.replace(f" {web_number}", "").strip()
            actor = getActor(html_info)  # 获取actor
            cover_url = getCover(html_info)  # 获取cover
            outline = getOutline(html_info)
            release = getRelease(html_info)
            year = getYear(release)
            tag = getTag(html_info)
            studio = getStudio(html_info)
            publisher = getPublisher(html_info)
            runtime = getRuntime(html_info)
            director = getDirector(html_info)
            extrafanart = getExtrafanart(html_info)
            poster_url = getCoverSmall(html_info)
            score = ""
            series = getSeries(html_info)
            return CrawlerData(
                number=web_number,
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
                external_id=real_url,
                thumb=cover_url,
                poster=poster_url,
                extrafanart=extrafanart,
                image_download=image_download,
                image_cut=image_cut,
                mosaic="有码",
            )
        raise CralwerException("未找到匹配的详情页")
