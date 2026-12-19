import re

from lxml import etree

from ..config.enums import Website
from .base import Context, CralwerException, CrawlerData, LocalizedCrawler, split_values


def get_title(html):
    result = html.xpath('//h1[@class="h4 b"]/text()')
    result = str(result[0]).strip() if result else ""
    # 去掉无意义的简介(马赛克破坏版)，'克破'两字简繁同形
    if not result or "克破" in result:
        return ""
    return result


def get_real_title(title):
    temp_t = title.strip(" ").split(" ")
    if len(temp_t) > 1 and len(temp_t[-1]) < 5:
        temp_t.pop()
    return " ".join(temp_t).strip()


def getWebNumber(title, number):
    result = title.split(" ")
    result = result[-1] if len(result) > 1 else number.upper()
    return (
        result.replace("_1pondo_", "")
        .replace("1pondo_", "")
        .replace("caribbeancom-", "")
        .replace("caribbeancom", "")
        .replace("-PPV", "")
        .strip(" _-")
    )


def getActor(html):
    actor_list = html.xpath('//a[contains(@href, "actor")]/span/text()')
    result = ",".join(actor_list) if actor_list else ""
    return result


def getCover(html):
    result = html.xpath('//meta[@property="og:image"]/@content')
    result = result[0] if result else ""
    return result


def getOutline(html):
    result = html.xpath('//p[contains(., "简介") or contains(., "簡介")]/text()')
    result = str(result[0]).strip() if result else ""
    # 去掉无意义的简介(马赛克破坏版)，'克破'两字简繁同形
    if not result or "克破" in result:
        return ""
    else:
        # 去除简介中的无意义信息，中间和首尾的空白字符、简介两字、*根据分发等
        result = re.sub(r"[\n\t]|(简|簡)介：", "", result).split("*根据分发", 1)[0].strip()
    return result


def getRelease(html):
    result = html.xpath('//div[@class="date"]/text()')
    result = result[0].replace("/", "-").strip() if result else ""
    return result


def getYear(release):
    try:
        result = str(re.search(r"\d{4}", release).group())
        return result
    except Exception:
        return release[:4]


def getTag(html):
    tag_list = html.xpath('//div[contains(@class,"tag-info")]//a[contains(@href, "tag")]/text()')
    result = (",".join(tag_list) if tag_list else "") if tag_list else ""
    return result


def getMosaic(tag):
    mosaic = "无码" if "无码" in tag or "無碼" in tag or "無修正" in tag else "有码"
    return mosaic


def getStudio(html):
    result = html.xpath('//a[contains(@href, "fac")]/div[@itemprop]/text()')
    result = result[0].strip() if result else ""
    return result


def getRuntime(html):
    result = html.xpath('//meta[@itemprop="duration"]/@content')
    if result:
        result = result[0].strip().split(":")
        if len(result) == 3:
            result = int(int(result[0]) * 60 + int(result[1]) + int(result[2]) / 60)
    else:
        result = ""
    return str(result)


def get_series(html):
    result = html.xpath('//a[contains(@href, "series")]/text()')
    result = result[0] if result else ""
    return result


def get_extrafanart(html):
    extrafanart_list = html.xpath('//div[@class="cover"]//img[@src]/@data-src')
    return extrafanart_list


def get_real_url(html, number):
    number = number.replace("FC2", "").replace("-PPV", "")
    # 非 fc2 影片前面加入空格，可能会导致识别率降低
    # if not re.search(r'\d+[-_]\d+', number):
    #     number1 = ' ' + number.replace('FC2', '').replace('-PPV', '')
    item_list = html.xpath('//span[@class="title"]')
    for each in item_list:
        detail_url = each.xpath("string(./a/@href)")
        title = each.xpath("string(./a/@title)")
        if not detail_url:
            continue
        # 注意去除马赛克破坏版等几乎没有有效字段的条目
        if re.search(rf"(?<![A-Z0-9]){re.escape(number.upper())}(?![A-Z0-9])", title.upper()) and all(
            keyword not in title for keyword in ["克破", "无码破解", "無碼破解", "无码流出", "無碼流出"]
        ):
            return detail_url
    return ""


class IqqtvCrawler(LocalizedCrawler):
    @classmethod
    def site(cls) -> Website:
        return Website.IQQTV

    @classmethod
    def base_url_(cls) -> str:
        return "https://iqqk4.quest"

    japanese_path = "/jp/"
    traditional_path = "/"

    async def _language(self, ctx: Context, language: str, appoint_url: str) -> CrawlerData:
        number = ctx.input.number

        if not re.match(r"n\d{4}", number):
            number = number.upper()
        real_url = appoint_url or ""
        iqqtv_url = self.base_url
        cover_url = ""
        image_cut = "right"
        image_download = False
        mosaic = ""
        url_search = ""
        if language == "zh_cn":
            iqqtv_url = iqqtv_url + "/cn/"
        elif language == "zh_tw":
            iqqtv_url = iqqtv_url + "/"
        else:
            iqqtv_url = iqqtv_url + "/jp/"

        if not real_url:
            # 通过搜索获取real_url
            url_search = iqqtv_url + "search.php?kw=" + number
            ctx.debug(f"搜索地址: {url_search} ")
            html_search = await self._request_text(ctx, url_search, search=True)
            html = etree.fromstring(html_search, etree.HTMLParser())
            link = get_real_url(html, number)
            if not link:
                raise CralwerException("搜索结果: 未匹配到番号！")
            real_url = iqqtv_url + link.replace("/cn/", "").replace("/jp/", "").replace("&cat=19", "").lstrip("/")
        elif "/player" in real_url and "/jp/" not in real_url and language == "jp":
            real_url = real_url.replace("/player", "/jp/player", 1)
        ctx.debug(f"番号地址: {real_url} ")
        html_content = await self._request_text(ctx, real_url)
        html_info = etree.fromstring(html_content, etree.HTMLParser())
        title = get_title(html_info)  # 获取标题
        if not title:
            raise CralwerException("数据获取失败: 未获取到title！")
        web_number = getWebNumber(title, number)  # 获取番号，用来替换标题里的番号
        title = title.replace(f" {web_number}", "").strip()
        actor = getActor(html_info)  # 获取actor
        title = get_real_title(title)
        cover_url = getCover(html_info)  # 获取cover
        outline = getOutline(html_info)
        release = getRelease(html_info)
        year = getYear(release)
        tag = getTag(html_info)
        mosaic = getMosaic(tag)
        if mosaic == "无码":
            image_cut = "center"
        studio = getStudio(html_info)
        runtime = ""
        score = ""
        series = get_series(html_info)
        director = ""
        publisher = studio
        extrafanart = get_extrafanart(html_info)
        tag = tag.replace("无码片", "").replace("無碼片", "").replace("無修正", "")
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
            extrafanart=extrafanart,
            image_download=image_download,
            image_cut=image_cut,
            mosaic=mosaic,
        )
