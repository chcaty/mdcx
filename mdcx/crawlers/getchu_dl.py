import contextlib
import re
import unicodedata
import urllib.parse

from lxml import etree

from ..config.enums import Website
from .base import BaseCrawler, Context, CralwerException, CrawlerData, split_values


def get_title(html):
    result = html.xpath('//meta[@property="og:title"]/@content')
    return result[0].strip() if result else ""


def get_studio(html):
    return html.xpath("string(//td[text()='サークル']/following-sibling::td)")


def get_release(html):
    result = html.xpath("//td[contains(text(),'配信開始日')]/following-sibling::td/text()")
    return result[0].replace("/", "-") if result and re.search(r"\d+", result[0]) else ""


def get_year(release):
    try:
        result = str(re.search(r"\d{4}", release).group())
        return result
    except Exception:
        return release


def get_director(html):
    return html.xpath('string(//td[text()="作者"]/following-sibling::td)').strip()


def get_runtime(html):
    result = html.xpath("//td[contains(text(),'画像数&ページ数')]/following-sibling::td/text()")
    if result:
        result = re.findall(r"\d*", result[0])
    return result[0] if result else ""


def get_tag(html):
    result = html.xpath('//td[text()="趣向"]/following-sibling::td/a/text()')
    return ",".join(result) if result else ""


def get_cover(html):
    result = html.xpath('//meta[@property="og:image"]/@content')
    return result[0] if result else ""


def get_outline(html):
    return html.xpath('string(//td[text()="作品内容"]/following-sibling::td)').strip()


def get_extrafanart(html):
    result_list = html.xpath("//a[contains(@href,'/data/item_img/') and @class='highslide']/@href")
    result = []
    for each in result_list:
        result.append(f"https://dl.getchu.com{each}")
    return result


class GetchuDlCrawler(BaseCrawler):
    @classmethod
    def site(cls) -> Website:
        return Website.GETCHU

    @classmethod
    def base_url_(cls) -> str:
        return "https://dl.getchu.com"

    async def _scrape(self, ctx: Context) -> CrawlerData:
        number = ctx.input.number
        appoint_url = ctx.input.appoint_url
        real_url = appoint_url
        cover_url = ""
        image_cut = ""
        image_download = True
        url_search = ""
        cookies = {"adult_check_flag": "1"}
        if not real_url and ("DLID" in number.upper() or "ITEM" in number.upper() or "GETCHU" in number.upper()):
            match = re.search(r"\d+", number)
            if not match:
                raise CralwerException("未识别到 Getchu 商品编号")
            real_url = f"{self.base_url}/i/item{match[0]}"

        if not real_url:
            keyword = unicodedata.normalize(
                "NFC", number.replace("●", " ")
            )  # Mac 把会拆成两个字符，即 NFD，而网页请求使用的是 NFC
            with contextlib.suppress(Exception):  # 转换为常见日文，比如～ 转换成 〜
                keyword = keyword.encode("cp932").decode("shift_jis")
            keyword2 = urllib.parse.quote_plus(
                keyword, encoding="EUC-JP"
            )  # quote() 不编码斜线，空格‘ ’编码为‘%20’；quote_plus() 会编码斜线为‘%2F’; 空格‘ ’编码为‘+’
            url_search = f"{self.base_url}/search/search_list.php?dojin=1&search_category_id=&search_keyword={keyword2}&btnWordSearch=%B8%A1%BA%F7&action=search&set_category_flag=1"
            ctx.debug(f"搜索地址: {url_search} ")
            html_search = await self._request_text(ctx, url_search, search=True, cookies=cookies, encoding="euc-jp")
            html = etree.fromstring(html_search, etree.HTMLParser())
            res_list = html.xpath("//table/tr/td[@valign='top' and not (@align)]/div/a")
            for each in res_list:
                temp_url = each.get("href")
                temp_title = each.xpath("string(.)")
                if temp_url and "/item" in temp_url and temp_title and temp_title.startswith(number):
                    real_url = urllib.parse.urljoin(self.base_url, temp_url)
                    break
            else:
                raise CralwerException("搜索结果: 未匹配到番号！")
        if real_url:
            ctx.debug(f"番号地址: {real_url} ")
            html_content = await self._request_text(ctx, real_url, cookies=cookies, encoding="euc-jp")
            html_info = etree.fromstring(html_content, etree.HTMLParser())
            number = "DLID-" + re.findall(r"\d+", real_url)[0]
            title = get_title(html_info)
            if not title:
                raise CralwerException("数据获取失败: 未获取到title！")
            outline = get_outline(html_info)
            actor = ""
            cover_url = get_cover(html_info)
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
            mosaic = "同人"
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
