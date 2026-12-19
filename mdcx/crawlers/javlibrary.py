import re

from lxml import etree

from ..config.enums import Website
from .base import Context, CralwerException, CrawlerData, LocalizedCrawler, split_values


def get_real_url(html, number, domain_2):
    real_url = ""
    new_number = number.strip().replace("-", "").upper() + " "
    result = html.xpath('//div[@id="video_title"]/h3/a/text()')

    for each in result:
        if new_number in each.replace("-", "").upper():
            real_url = html.xpath('//div[@id="video_title"]/h3/a[contains(text(), $title)]/@href', title=each)[0]
            real_url = domain_2[:-3] + real_url
            return real_url
    result = html.xpath('//a[contains(@href, "/?v=jav")]/@title')

    for each in result:
        if new_number in each.replace("-", "").upper():
            real_url = html.xpath("//a[@title=$title]/@href", title=each)[0]
            real_url = domain_2 + real_url[1:]
            if "ブルーレイディスク" not in each:
                return real_url
    if real_url:
        return real_url


def get_title(html):
    result = html.xpath('//div[@id="video_title"]/h3/a/text()')
    result = result[0].strip() if result else ""
    return result


def get_number(html, number):
    result = html.xpath('//div[@id="video_id"]/table/tr/td[@class="text"]/text()')
    return result[0] if result else number


def get_actor(html):
    result = html.xpath('//div[@id="video_cast"]/table/tr/td[@class="text"]/span/span[@class="star"]/a/text()')
    result = str(result).strip(" []").replace("'", "").replace(", ", ",") if result else ""
    return result


def get_cover(html):
    result = html.xpath("//img[@id='video_jacket_img']/@src")
    result = ("https:" + result[0] if "http" not in result[0] else result[0]) if result else ""
    return result


def get_tag(html):
    result = html.xpath('//div[@id="video_genres"]/table/tr/td[@class="text"]/span/a/text()')
    result = str(result).strip(" []").replace("'", "").replace(", ", ",") if result else ""
    return result


def get_release(html):
    result = html.xpath('//div[@id="video_date"]/table/tr/td[@class="text"]/text()')
    result = str(result).strip(" []").replace("'", "").replace(", ", ",") if result else ""
    return result


def get_year(release):
    try:
        result = str(re.search(r"\d{4}", release).group())
        return result
    except Exception:
        return release[:4]


def get_studio(html):
    result = html.xpath('//div[@id="video_maker"]/table/tr/td[@class="text"]/span/a/text()')
    result = result[0] if result else ""
    return result


def get_publisher(html):
    result = html.xpath('//div[@id="video_label"]/table/tr/td[@class="text"]/span/a/text()')
    result = result[0] if result else ""
    return result


def get_runtime(html):
    result = html.xpath('//div[@id="video_length"]/table/tr/td/span[@class="text"]/text()')
    result = result[0] if result else ""
    return result


def get_score(html):
    result = html.xpath('//div[@id="video_review"]/table/tr/td/span[@class="score"]/text()')
    result = result[0].strip("()") if result else ""
    return result


def get_director(html):
    result = html.xpath('//div[@id="video_director"]/table/tr/td[@class="text"]/span/a/text()')
    result = result[0] if result else ""
    return result


def get_wanted(html):
    result = html.xpath('//a[contains(@href, "userswanted.php?")]/text()')
    return str(result[0]) if result else ""


class JavLibraryCrawler(LocalizedCrawler):
    @classmethod
    def site(cls) -> Website:
        return Website.JAVLIBRARY

    @classmethod
    def base_url_(cls) -> str:
        return "https://www.javlibrary.com"

    japanese_path = "/ja/"
    traditional_path = "/tw/"

    async def _language(self, ctx: Context, language: str, appoint_url: str) -> CrawlerData:
        number = ctx.input.number

        use_proxy = self.base_url == self.base_url_()
        domain = self.base_url
        real_url = appoint_url
        title = ""
        cover_url = ""
        url_search = ""
        if language == "zh_cn":
            javlibrary_url = domain + "/cn/vl_searchbyid.php?keyword="
            domain_2 = f"{domain}/cn"
        elif language == "zh_tw":
            javlibrary_url = domain + "/tw/vl_searchbyid.php?keyword="
            domain_2 = f"{domain}/tw"
        else:
            javlibrary_url = domain + "/ja/vl_searchbyid.php?keyword="
            domain_2 = f"{domain}/ja"

        if not real_url:
            # 生成搜索地址
            url_search = javlibrary_url + number
            ctx.debug(f"搜索地址: {url_search} ")
            html_search = await self._request_text(ctx, url_search, search=True, use_proxy=use_proxy)
            # 判断返回内容是否有问题
            if "Cloudflare" in html_search:
                real_url = ""
                raise CralwerException("搜索结果: 被 Cloudflare 5 秒盾拦截！")
            # 获取链接
            html = etree.fromstring(html_search, etree.HTMLParser())
            real_url = get_real_url(html, number, domain_2)
            if not real_url:
                raise CralwerException("搜索结果: 未匹配到番号！")
        if real_url:
            ctx.debug(f"番号地址: {real_url} ")
            html_info = await self._request_text(ctx, real_url, use_proxy=use_proxy)
            # 判断返回内容是否有问题
            if "Cloudflare" in html_info:
                real_url = ""
                raise CralwerException("搜索结果: 被 Cloudflare 5 秒盾拦截！")
            html_detail = etree.fromstring(html_info, etree.HTMLParser())
            title = get_title(html_detail)
            if not title:
                raise CralwerException("数据获取失败: 未获取到标题！")
            web_number = get_number(html_detail, number)
            title = title.replace(web_number + " ", "")  # 去掉标题里的番号
            actor = get_actor(html_detail)  # 获取actor
            cover_url = get_cover(html_detail)  # 获取cover
            tag = get_tag(html_detail)
            release = get_release(html_detail)
            year = get_year(release)
            studio = get_studio(html_detail)
            publisher = get_publisher(html_detail)
            runtime = get_runtime(html_detail)
            score = get_score(html_detail)
            director = get_director(html_detail)
            wanted = get_wanted(html_detail)
            return CrawlerData(
                number=web_number,
                title=title,
                originaltitle=title,
                actors=split_values(actor),
                tags=split_values(tag),
                release=release,
                year=year,
                runtime=runtime,
                score=score,
                directors=split_values(director),
                studio=studio,
                publisher=publisher,
                external_id=real_url,
                thumb=cover_url,
                image_download=False,
                image_cut="right",
                mosaic="有码",
                wanted=wanted,
            )
        raise CralwerException("未找到匹配的详情页")
