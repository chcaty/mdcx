import re
from urllib.parse import urljoin

from lxml import etree

from ..config.enums import Website
from ..number import numbers_match
from .base import BaseCrawler, Context, CralwerException, CrawlerData, split_values


def getWebNumber(html):
    result = html.xpath('//h5[@class=" d-none d-md-block text-primary mb-3"]/text()')
    result = result[0].strip() if result else ""
    return result


def getTitle(html):
    result = str(html.xpath('//h5[@class=" d-none d-md-block"]/text()')).strip(" ['']")
    return result


def getActor(html):
    try:
        result = str(html.xpath('//li[@class="videoAvstarListItem"]/a/text()')).strip("['']").replace("'", "")
    except Exception:
        result = ""
    return result


def getStudio(html):
    result = str(html.xpath('//a[contains(@href,"video_factory")]/text()')).strip(" ['']")
    return result


def getRelease(html):
    result = str(html.xpath('//ul[@class="list-unstyled pl-2 "]/li/text()')[-1]).strip(" ['']")
    return result


def getYear(getRelease):
    try:
        result = str(re.search(r"\d{4}", getRelease).group())
        return result
    except Exception:
        return getRelease


def getTag(html):
    result = str(html.xpath('//div[@class="tagBtnMargin"]/a/text()')).strip(" ['']").replace("'", "")
    return result


def getCover(html):
    try:
        result = str(html.xpath('//div[@class="videoPlayerMobile d-none "]/div/img/@src')[0]).strip(" ['']")
    except Exception:
        result = ""
    return result


class AiravCrawler(BaseCrawler):
    @classmethod
    def site(cls) -> Website:
        return Website.AIRAV

    @classmethod
    def base_url_(cls) -> str:
        return "https://jp.airav.wiki"

    async def getOutline(self, ctx: Context, html, language, real_url):
        if language == "zh_cn":
            real_url = real_url.replace("cn.airav.wiki", "www.airav.wiki").replace("zh_CN", "zh_TW")
            try:
                html_content = await self._request_text(ctx, real_url)
            except CralwerException as exc:
                ctx.debug(f"繁体简介不可用，保留原页面 {exc}")
            else:
                html = etree.fromstring(html_content, etree.HTMLParser())

        result = str(html.xpath('//div[@class="synopsis"]/p/text()')).strip(" ['']")
        return result

    async def _scrape(self, ctx: Context) -> CrawlerData:
        number = ctx.input.number
        appoint_url = ctx.input.appoint_url
        language = ctx.input.language.value
        number = number.upper()
        if re.match(r"N\d{4}", number):  # n1403
            number = number.lower()
        real_url = appoint_url
        image_cut = "right"
        image_download = False
        mosaic = "有码"
        if self.base_url != self.base_url_():
            airav_url = self.base_url
        elif language == "zh_cn":
            airav_url = "https://cn.airav.wiki"
        elif language == "zh_tw":
            airav_url = "https://www.airav.wiki"
        else:
            airav_url = self.base_url

        if not real_url:
            # 通过搜索获取real_url
            url_search = airav_url + "/?search=" + number
            ctx.debug(f"搜索地址: {url_search} ")
            html_search = await self._request_text(ctx, url_search, search=True)
            html = etree.fromstring(html_search, etree.HTMLParser())
            real_url = html.xpath(
                "//div[@class='coverImageBox']/img[@class='img-fluid video-item coverImage' and contains(@alt, $number1) and not(contains(@alt, '克破'))]/../../@href",
                number1=number,
            )
            if real_url:
                real_url = urljoin(airav_url, real_url[0])
            else:
                raise CralwerException("搜索结果: 未匹配到番号！")
        if real_url:
            ctx.debug(f"番号地址: {real_url} ")
            html_content = await self._request_text(ctx, real_url)
            html_info = etree.fromstring(html_content, etree.HTMLParser())
            title = getTitle(html_info)  # 获取标题
            if not title:
                raise CralwerException("数据获取失败: 未获取到title！")
            web_number = getWebNumber(html_info)  # 获取番号，用来替换标题里的番号
            if web_number and not appoint_url and not numbers_match(number, web_number):
                raise CralwerException(f"AirAV 详情页番号不符，预期 {number}，实际 {web_number}")
            title = title.replace(web_number, "").strip()
            actor = getActor(html_info)  # 获取actor
            cover_url = getCover(html_info)  # 获取cover
            outline = await self.getOutline(ctx, html_info, language, real_url)
            release = getRelease(html_info)
            year = getYear(release)
            tag = getTag(html_info)
            studio = getStudio(html_info)
            runtime = ""
            score = ""
            series = ""
            director = ""
            publisher = ""
            extrafanart = ""
            if "无码" in tag or "無修正" in tag or "無码" in tag or "uncensored" in tag.lower():
                mosaic = "无码"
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
                extrafanart=extrafanart,
                image_download=image_download,
                image_cut=image_cut,
                mosaic=mosaic,
                external_id=real_url,
            )
        raise CralwerException("未找到匹配的详情页")
