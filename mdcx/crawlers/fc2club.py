import re

from lxml import etree

from ..config.enums import Website
from ..config.manager import manager
from .base import BaseCrawler, Context, CralwerException, CrawlerData, split_values


def getTitle(html, number):  # 获取标题
    result = html.xpath("//h3/text()")
    result = result[0].replace(f"FC2-{number} ", "") if result else ""
    return result


def getNum(html):  # 获取番号
    result = html.xpath("//h1/text()")
    result = result[0] if result else ""
    return result


def getCover(html):  # 获取封面
    extrafanart = []
    result = html.xpath('//img[@class="responsive"]/@src')
    if result:
        for res in result:
            extrafanart.append(res.replace("../uploadfile", "https://fc2club.top/uploadfile"))
        result = result[0].replace("../uploadfile", "https://fc2club.top/uploadfile")
    else:
        result = ""
    return result, extrafanart


def getStudio(html):  # 使用卖家作为厂家
    result = html.xpath('//strong[contains(text(), "卖家信息")]/../a/text()')
    result = result[0].strip() if result else ""
    return result.replace("本资源官网地址", "")


def getScore(html):  # 获取评分
    try:
        result = html.xpath('//strong[contains(text(), "影片评分")]/../text()')
        result = re.findall(r"\d+", result[0])[0]
    except Exception:
        result = ""
    return result


def getActor(html, studio):  # 获取演员
    result = html.xpath('//strong[contains(text(), "女优名字")]/../a/text()')
    if result:
        result = str(result).strip(" []").replace('"', "").replace("'", "").replace(", ", ",")
    else:
        result = studio if "fc2_seller" in manager.config.fields_rule else ""
    return result


def getTag(html):  # 获取标签
    result = html.xpath('//strong[contains(text(), "影片标签")]/../a/text()')
    result = str(result).strip(" []").replace('"', "").replace("'", "").replace(", ", ",")
    return result


def getOutline(html):  # 获取简介
    result = (
        str(html.xpath('//div[@class="col des"]/text()'))
        .strip("[]")
        .replace("',", "")
        .replace("\\n", "")
        .replace("'", "")
        .replace("・", "")
        .strip()
    )
    return result


def getMosaic(html):  # 获取马赛克
    result = str(html.xpath('//h5/strong[contains(text(), "资源参数")]/../text()'))
    mosaic = "无码" if "无码" in result else "有码"
    return mosaic


class Fc2clubCrawler(BaseCrawler):
    @classmethod
    def site(cls) -> Website:
        return Website.FC2CLUB

    @classmethod
    def base_url_(cls) -> str:
        return "https://fc2club.top"

    async def _scrape(self, ctx: Context) -> CrawlerData:
        number = ctx.input.number
        appoint_url = ctx.input.appoint_url
        real_url = appoint_url
        title = ""
        cover_url = ""
        number = (
            number.upper().replace("FC2PPV", "").replace("FC2-PPV-", "").replace("FC2-", "").replace("-", "").strip()
        )

        if not real_url:
            real_url = f"{self.base_url}/html/FC2-{number}.html"
        ctx.debug(f"番号地址: {real_url} ")
        html_content = await self._request_text(ctx, real_url)
        html_info = etree.fromstring(html_content, etree.HTMLParser())
        title = getTitle(html_info, number)  # 获取标题
        if not title:
            raise CralwerException("数据获取失败: 未获取到title！")
        cover_url, extrafanart = getCover(html_info)  # 获取cover
        # outline = getOutline(html_info)
        tag = getTag(html_info)
        studio = getStudio(html_info)  # 获取厂商
        score = getScore(html_info)  # 获取厂商
        actor = getActor(html_info, studio)  # 获取演员
        mosaic = getMosaic(html_info)
        return CrawlerData(
            number="FC2-" + str(number),
            title=title,
            originaltitle=title,
            actors=split_values(actor),
            tags=split_values(tag),
            score=score,
            series="FC2系列",
            studio=studio,
            publisher=studio,
            external_id=str(real_url).strip("[]"),
            thumb=cover_url,
            extrafanart=extrafanart,
            image_download=False,
            image_cut="center",
            mosaic=mosaic,
        )
