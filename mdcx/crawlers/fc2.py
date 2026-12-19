import re

from lxml import etree

from ..config.enums import FieldRule, Website
from ..config.manager import manager
from .base import BaseCrawler, Context, CralwerException, CrawlerData, split_values


def getTitle(html):  # 获取标题
    result = html.xpath('//div[@data-section="userInfo"]//h3/span/../text()')
    result = " ".join(result) if result else ""
    return result


def getCover(html):  # 获取封面
    extrafanart = html.xpath('//ul[@class="items_article_SampleImagesArea"]/li/a/@href')
    if extrafanart:
        extrafanart = [f"https:{x}" for x in extrafanart]
        result = extrafanart[0]
    else:
        result = ""
    return result, extrafanart


def getCoverSmall(html):  # 获取小图
    result = html.xpath('//div[@class="items_article_MainitemThumb"]/span/img/@src')
    result = "https:" + result[0] if result else ""
    return result


def getRelease(html):
    result = html.xpath('//div[@class="items_article_Releasedate"]/p/text()')
    result = re.findall(r"\d+/\d+/\d+", str(result))
    result = result[0].replace("/", "-") if result else ""
    return result


def getStudio(html):  # 使用卖家作为厂家
    result = html.xpath('//div[@class="items_article_headerInfo"]/ul/li[last()]/a/text()')
    result = result[0].strip() if result else ""
    return result


def getTag(html):  # 获取标签
    result = html.xpath('//a[@class="tag tagTag"]/text()')
    result = str(result).strip(" ['']").replace("', '", ",")
    return result


def getOutline(html):  # 获取简介
    result = html.xpath('//meta[@name="description"]/@content')
    result = result[0] if result else ""
    return result


def getMosaic(tag, title):  # 获取马赛克
    result = "无码" if "無修正" in tag or "無修正" in title else "有码"
    return result


class Fc2Crawler(BaseCrawler):
    @classmethod
    def site(cls) -> Website:
        return Website.FC2

    @classmethod
    def base_url_(cls) -> str:
        return "https://adult.contents.fc2.com"

    async def _scrape(self, ctx: Context) -> CrawlerData:
        number = ctx.input.number
        appoint_url = ctx.input.appoint_url
        real_url = appoint_url
        title = ""
        cover_url = ""
        poster_url = ""
        image_download = False
        image_cut = "center"
        number = (
            number.upper().replace("FC2PPV", "").replace("FC2-PPV-", "").replace("FC2-", "").replace("-", "").strip()
        )

        if not real_url:
            real_url = f"{self.base_url}/article/{number}/"
        ctx.debug(f"番号地址: {real_url}")
        html_content = await self._request_text(ctx, real_url)
        html_info = etree.fromstring(html_content, etree.HTMLParser())
        title = getTitle(html_info)  # 获取标题
        if not title or "お探しの商品が見つかりません" in title:
            raise CralwerException("搜索结果: 未匹配到番号！")
        cover_url, extrafanart = getCover(html_info)  # 获取cover,extrafanart
        if "http" not in cover_url:
            raise CralwerException("数据获取失败: 未获取到cover！")
        poster_url = getCoverSmall(html_info)
        outline = getOutline(html_info)
        tag = getTag(html_info)
        release = getRelease(html_info)
        studio = getStudio(html_info)  # 使用卖家作为厂商
        mosaic = getMosaic(tag, title)
        tag = tag.replace("無修正,", "").replace("無修正", "").strip(",")
        actor = studio if FieldRule.FC2_SELLER in manager.config.fields_rule else ""
        return CrawlerData(
            number="FC2-" + str(number),
            title=title,
            originaltitle=title,
            actors=split_values(actor),
            outline=outline,
            originalplot=outline,
            tags=split_values(tag),
            release=release,
            year=release[:4],
            series="FC2系列",
            studio=studio,
            publisher=studio,
            external_id=real_url,
            thumb=cover_url,
            poster=poster_url,
            extrafanart=extrafanart,
            image_download=image_download,
            image_cut=image_cut,
            mosaic=mosaic,
        )
