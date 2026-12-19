import contextlib
import re
import unicodedata
import urllib.parse

from lxml import etree

from ..config.enums import Website
from ..crawlers import getchu_dl
from .base import BaseCrawler, Context, CralwerException, CrawlerData, split_values


def get_web_number(html, number):
    result = html.xpath('//td[contains(text(), "品番：")]/following-sibling::td/text()')
    return result[0].strip().upper() if result else number


def get_title(html):
    result = html.xpath('//h1[@id="soft-title"]/text()')
    return result[0].strip() if result else ""


def get_studio(html):
    result = html.xpath('//a[@class="glance"]/text()')
    return result[0] if result else ""


def get_release(html):
    result = html.xpath("//td[contains(text(),'発売日：')]/following-sibling::td/a/text()")
    return result[0].replace("/", "-") if result and re.search(r"\d+", result[0]) else ""


def get_year(release):
    try:
        result = str(re.search(r"\d{4}", release).group())
        return result
    except Exception:
        return release


def get_director(html):
    result = html.xpath("//td[contains(text(),'監督：')]/following-sibling::td/text()")
    if not result:
        result = html.xpath("//a[contains(@href,'person=')]/text()")
    if not result:
        result = html.xpath("//td[contains(text(),'キャラデザイン：')]/following-sibling::td/text()")
    return result[0] if result else ""


def get_runtime(html):
    result = html.xpath("//td[contains(text(),'時間：')]/following-sibling::td/text()")
    if result:
        result = re.findall(r"\d*", result[0])
    return result[0] if result else ""


def get_tag(html):
    result = html.xpath(
        "//td[contains(text(), 'サブジャンル：') or contains(text(), 'カテゴリ：')]/following-sibling::td/a/text()"
    )
    return ",".join(result).replace(",[一覧]", "") if result else ""


def get_cover(html):
    result = html.xpath('//meta[@property="og:image"]/@content')
    if result:
        return "http://www.getchu.com" + result[0] if "http" not in result[0] else result[0]
    return ""


def get_outline(html):
    all_info = html.xpath('//div[@class="tablebody"]')
    result = ""
    for each in all_info:
        info = each.xpath("normalize-space(string())")
        result += "\n" + info
    return result.strip()


def get_mosaic(html, mosaic):
    result = html.xpath('//li[@class="genretab current"]/text()')
    if result:
        r = result[0]
        if r == "アダルトアニメ":
            mosaic = "里番"
        elif r == "書籍・雑誌":
            mosaic = "书籍"
        elif r == "アニメ":
            mosaic = "动漫"

    return mosaic


def get_extrafanart(html):
    result_list = html.xpath("//div[contains(text(),'サンプル画像')]/following-sibling::div[1]/a/@href")
    result = []
    for each in result_list:
        each = each.replace("./", "http://www.getchu.com/")
        result.append(each)
    return result


class GetchuCrawler(BaseCrawler):
    @classmethod
    def site(cls) -> Website:
        return Website.GETCHU

    @classmethod
    def base_url_(cls) -> str:
        return "http://www.getchu.com"

    async def _scrape(self, ctx: Context) -> CrawlerData:
        number = ctx.input.number
        appoint_url = ctx.input.appoint_url
        if (
            "DLID" in number.upper()
            or "ITEM" in number.upper()
            or "GETCHU" in number.upper()
            or "dl.getchu" in appoint_url
        ):
            return await getchu_dl.GetchuDlCrawler(self.async_client)._scrape(ctx)
        getchu_url = self.base_url
        real_url = appoint_url.replace("&gc=gc", "") + "&gc=gc" if appoint_url else ""
        cover_url = ""
        image_cut = ""
        image_download = True
        url_search = ""

        if not real_url:
            number = number.replace("10bit", "").replace("裕未", "祐未").replace("“", "”").replace("·", "・")
            keyword = unicodedata.normalize("NFC", number)  # Mac 会拆成两个字符，即 NFD，而网页请求使用的是 NFC
            with contextlib.suppress(Exception):  # 转换为常见日文，比如～ 转换成 〜
                keyword = keyword.encode("cp932").decode("shift_jis")
            keyword2 = urllib.parse.quote_plus(
                keyword, encoding="EUC-JP"
            )  # quote() 不编码斜线，空格‘ ’编码为‘%20’；quote_plus() 会编码斜线为‘%2F’; 空格‘ ’编码为‘+’
            url_search = f"{self.base_url}/php/search.phtml?genre=all&search_keyword={keyword2}&gc=gc"
            # http://www.getchu.com/php/search.phtml?genre=anime_dvd&search_keyword=_WORD_&check_key_dtl=1&submit=&genre=anime_dvd&gc=gc
            ctx.debug(f"搜索地址: {url_search} ")
            html_search = await self._request_text(ctx, url_search, search=True, encoding="euc-jp")
            html = etree.fromstring(html_search, etree.HTMLParser())
            url_list = html.xpath("//a[@class='blueb']/@href")
            title_list = html.xpath("//a[@class='blueb']/text()")
            if url_list:
                real_url = getchu_url + url_list[0].replace("../", "/") + "&gc=gc"
                keyword_temp = re.sub(r"[ \[\]\［\］]+", "", keyword)
                for i in range(len(url_list)):
                    title_temp = re.sub(r"[ \[\]\［\］]+", "", title_list[i])
                    if keyword_temp in title_temp:  # 有多个分集时，用标题符合的
                        real_url = getchu_url + url_list[i].replace("../", "/") + "&gc=gc"
                        break
            else:
                ctx.debug("搜索结果: 未匹配到番号！")
                return await getchu_dl.GetchuDlCrawler(self.async_client)._scrape(ctx)
        if real_url:
            ctx.debug(f"番号地址: {real_url} ")
            html_content = await self._request_text(ctx, real_url, encoding="euc-jp")
            html_info = etree.fromstring(html_content, etree.HTMLParser())
            title = get_title(html_info)
            if not title:
                raise CralwerException("数据获取失败: 未获取到title！")
            outline = get_outline(html_info)
            actor = ""
            cover_url = get_cover(html_info)
            number = get_web_number(html_info, number)
            tag = get_tag(html_info)
            studio = get_studio(html_info)
            release = get_release(html_info)
            year = get_year(release)
            runtime = get_runtime(html_info)
            score = ""
            series = ""
            director = get_director(html_info)
            publisher = ""
            extrafanart = get_extrafanart(html_info)
            mosaic = "动漫"
            if "18禁" in html_content:
                mosaic = "里番"
            mosaic = get_mosaic(html_info, mosaic)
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
                poster=cover_url,
                extrafanart=extrafanart,
                image_download=image_download,
                image_cut=image_cut,
                mosaic=mosaic,
                external_id=real_url,
            )
        raise CralwerException("未找到匹配的详情页")
