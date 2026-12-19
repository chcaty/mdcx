from urllib.parse import urljoin

from lxml import etree

from ..config.enums import FieldRule, Website
from ..config.manager import manager
from .base import BaseCrawler, Context, CralwerException, CrawlerData, split_values


def getTitle(html):  # 获取标题
    parts = [text.strip() for text in html.xpath("//h1/text()") if text.strip()]
    return parts[-1] if parts and (len(parts) > 1 or html.xpath("//h1/*")) else ""


def getNum(html):  # 获取番号
    result = html.xpath("//h1/text()")
    result = result[0] if result else ""
    return result


def getCover(html):  # 获取封面
    result = html.xpath('//a[@data-fancybox="gallery"]/@href')
    result = result[0] if result else ""
    result = "https:" + result if result.startswith("//") else result
    return result


def getExtraFanart(html):  # 获取剧照
    result = html.xpath('//div[@style="padding: 0"]/a/@href')
    result = ["https:" + u if u.startswith("//") else u for u in result]
    return result


def getStudio(html):  # 使用卖家作为厂家
    result = html.xpath('//div[@class="col-8"]/text()')
    return result[0].strip() if result else ""


def getTag(html):  # 获取标签
    result = html.xpath('//p[@class="card-text"]/a[contains(@href, "/tag/")]/text()')
    result = str(result).strip(" []").replace(", ", ",").replace("'", "").strip() if result else ""
    return result


def getOutline(html):  # 获取简介
    result = (
        "".join(html.xpath('//div[@class="col des"]//text()'))
        .strip("[]")
        .replace("',", "")
        .replace("\\n", "")
        .replace("'", "")
        .replace("・", "")
        .strip()
    )
    return result


def getMosaic(tag, title):  # 获取马赛克
    result = "无码" if "無修正" in tag or "無修正" in title else "有码"
    return result


class Fc2hubCrawler(BaseCrawler):
    @classmethod
    def site(cls) -> Website:
        return Website.FC2HUB

    @classmethod
    def base_url_(cls) -> str:
        return "https://javten.com"

    async def _scrape(self, ctx: Context) -> CrawlerData:
        number = ctx.input.number
        appoint_url = ctx.input.appoint_url
        real_url = appoint_url
        root_url = self.base_url

        number = (
            number.upper().replace("FC2PPV", "").replace("FC2-PPV-", "").replace("FC2-", "").replace("-", "").strip()
        )

        if not real_url:
            # 通过搜索获取real_url
            url_search = root_url + "/search?kw=" + number
            ctx.debug(f"搜索地址: {url_search} ")
            html_search = await self._request_text(ctx, url_search, search=True)
            html = etree.fromstring(html_search, etree.HTMLParser())
            real_urls = html.xpath("//link[contains(@href, $number)]/@href", number="id" + number)
            if not real_urls:
                raise CralwerException("搜索结果: 未匹配到番号！")
            else:
                language_not_jp = ["/tw/", "/ko/", "/en/"]
                for url in real_urls:
                    if all(la not in url for la in language_not_jp):
                        real_url = urljoin(url_search, url)
                        break
        if real_url:
            ctx.debug(f"番号地址: {real_url} ")
            html_content = await self._request_text(ctx, real_url)
            html_info = etree.fromstring(html_content, etree.HTMLParser())
            title = getTitle(html_info)  # 获取标题
            if not title:
                raise CralwerException("数据获取失败: 未获取到title！")
            cover_url = getCover(html_info)  # 获取cover
            outline = getOutline(html_info)
            tag = getTag(html_info)
            studio = getStudio(html_info)  # 获取厂商
            extrafanart = getExtraFanart(html_info)
            mosaic = getMosaic(tag, title)
            actor = studio if FieldRule.FC2_SELLER in manager.config.fields_rule else ""
            return CrawlerData(
                number="FC2-" + str(number),
                title=title,
                originaltitle=title,
                actors=split_values(actor),
                outline=outline,
                originalplot=outline,
                tags=split_values(tag),
                series="FC2系列",
                studio=studio,
                publisher=studio,
                external_id=str(real_url).strip("[]"),
                thumb=str(cover_url),
                extrafanart=extrafanart,
                image_download=False,
                image_cut="center",
                mosaic=mosaic,
            )
        raise CralwerException("未找到匹配的详情页")
