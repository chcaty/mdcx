import re
from urllib.parse import urljoin

from lxml import etree

from ..config.enums import Website
from .base import BaseCrawler, Context, CralwerException, CrawlerData, split_values


def get_web_number(html, number):
    result = html.xpath('//h2[@class]//span[@class="truncate"]/text()')
    return result[0].strip() if result else number


def get_title(html):
    result = html.xpath('//span[@class="truncate p-2 text-primary font-bold dark:text-primary-200"]/text()')
    title = result[0] if result else ""
    rep_char_list = ["[VIP会员点播] ", "[VIP會員點播] ", "[VIP] ", "★ (请到免费赠片区观赏)", "(破解版獨家中文)"]
    for rep_char in rep_char_list:
        title = title.replace(rep_char, "")
    return title.strip()


def get_actor(html):
    actor_list = html.xpath('//dd[@class="flex gap-2 flex-wrap"]/a[contains(@href, "actor")]/text()')
    new_list = [each.strip() for each in actor_list]
    return ",".join(new_list)


def get_outline(html):
    result = html.xpath('string(//h2[contains(text(), "劇情簡介")]/following-sibling::p)')
    rep_list = [
        "(中文字幕1280x720)",
        "(日本同步最新‧中文字幕1280x720)",
        "(日本同步最新‧中文字幕)",
        "(日本同步最新‧完整激薄版‧中文字幕1280x720)",
        "＊日本女優＊ 劇情做愛影片 ＊完整日本版＊",
        "＊日本女優＊ 剧情做爱影片 ＊完整日本版＊",
        "&nbsp;",
        "<br/>",
        "<p>",
        "</p>",
        '<style type="text/css"><!--td {border: 1px solid #ccc;}br {mso-data-placement:same-cell;}-->\n</style>\n',
        '<table style="border-collapse:collapse; width:54pt; border:none" width="72">\n\t<colgroup>\n\t\t<col style="width:54pt" width="72" />\n\t</colgroup>\n\t<tbody>\n\t\t<tr height="22" style="height:16.5pt">\n\t\t\t<td height="22" style="border:none; height:16.5pt; width:54pt; padding-top:1px; padding-right:1px; padding-left:1px; vertical-align:middle; white-space:nowrap" width="72"><span style="font-size:12pt"><span style="color:black"><span style="font-weight:400"><span style="font-style:normal"><span style="text-decoration:none"><span style="font-family:新細明體,serif">',
        "</span></span></span></span></span></span></td>\n\t\t</tr>\n\t</tbody>\n</table>",
        "★ (请到免费赠片区观赏)",
    ]
    for each in rep_list:
        result = result.replace(each, "").strip()
    return result


def get_studio(html):
    result = html.xpath('string(//dt[contains(text(), "製作商")]/following-sibling::dd)')
    return result.strip()


def get_runtime(html):
    runtime = ""
    result = html.xpath('string(//dt[contains(text(), "片長")]/following-sibling::dd)').strip()
    result = re.findall(r"\d+", result)
    if len(result) == 3:
        runtime = int(result[0]) * 60 + int(result[1])
    return runtime


def get_series(html):
    result = html.xpath('//span[contains(text(), "系列：")]/following-sibling::span/text()')
    return result[0].strip() if result else ""


def get_director(html):
    result = html.xpath('//span[contains(text(), "导演：")]/following-sibling::span/a/text()')
    return result[0].strip() if result else ""


def get_release(html):
    result = html.xpath('//div/dt[contains(text(), "上架日")]/../dd/text()')
    return result[0].replace("/", "-").strip() if result else ""


def get_year(release):
    try:
        result = str(re.search(r"\d{4}", release).group())
        return result
    except Exception:
        return release


def get_tag(html):
    result = html.xpath('//dt[contains(text(), "類別")]/following-sibling::dd/a/@title')
    return ",".join(result)


def get_cover(html):
    result = html.xpath('//div[@class="relative overflow-hidden rounded-md"]/img/@src')
    return result[0] if result else ""


def get_extrafanart(html):
    ex_list = html.xpath(
        '//h2[contains(text(), "精彩劇照")]/following-sibling::ul/li/div[@class="relative overflow-hidden rounded-md"]/img/@src'
    )
    return ex_list


def get_mosaic(html, studio):
    result = html.xpath('string(//h1[@class="vv_title col-12"])')
    mosaic = "无码" if "無碼" in result and "破解版" not in result else "有码"
    return "国产" if "國產" in studio else mosaic


def get_poster(html):
    result = html.xpath('//div[@class="img_box col-4 col-sm-3 col-md-3 d-lg-none"]/img/@src')
    if result:
        return "https://9sex.tv/cn" + result[0] if "http" not in result[0] else result[0]


def get_real_url(html, number):
    res_list = html.xpath("//ul[@class]/li/a")
    for each in res_list:
        temp_title = each.xpath('div/h4[contains(@class,"truncate")]/text()')
        temp_url = each.get("href")
        temp_poster = each.xpath('div[@class="relative overflow-hidden rounded-t-md"]/img/@src')
        if temp_title and temp_url:
            temp_title = temp_title[0]
            if re.match(rf"{re.escape(number)}(?![A-Z0-9])", temp_title, re.I) or (
                f"{number.upper()}-" in temp_title.upper() and temp_title[:1].isdigit()
            ):
                # https://9sex.tv/web/video?id=317900
                # https://9sex.tv/#/home/video/340496
                real_url = temp_url
                poster_url = temp_poster[0] if temp_poster else ""
                return real_url, poster_url
    return "", ""


class AvsexCrawler(BaseCrawler):
    @classmethod
    def site(cls) -> Website:
        return Website.AVSEX

    @classmethod
    def base_url_(cls) -> str:
        return "https://gg5.co"

    async def _scrape(self, ctx: Context) -> CrawlerData:
        number = ctx.input.number
        appoint_url = ctx.input.appoint_url

        if not re.match(r"n\d{4}", number):
            number = number.upper()
        avsex_url = self.base_url
        if appoint_url:
            if "http" in appoint_url:
                avsex_url = re.findall(r"(.*//[^/]*)\/", appoint_url)[0]
            else:
                avsex_url = "https://" + re.findall(r"([^/]*)\/", appoint_url)[0]
        real_url = appoint_url
        image_cut = "right"
        mosaic = ""
        url_search = ""
        poster_url = ""

        if not real_url:
            # https://avsex.cc/web/search?page=1&keyWord=ssis
            # https://paycalling.com/tw/search?_type=films&query=CAWD-582
            # https://gg5.co/cn/search?type=films&query=CAWD-582
            # 获取结果后简繁之后会统一转换，这里优先繁体可能是更稳定些？
            url_search = f"{avsex_url}/tw/search?query={number.lower()}"
            ctx.debug(f"搜索地址: {url_search} ")
            html_search = await self._request_text(ctx, url_search, search=True)
            html = etree.fromstring(html_search, etree.HTMLParser())
            real_url, poster_url = get_real_url(html, number)
            if real_url:
                real_url = urljoin(url_search, real_url)
            if poster_url:
                poster_url = urljoin(url_search, poster_url)
            if not real_url:
                raise CralwerException("搜索结果: 未匹配到番号！")
        if real_url:
            ctx.debug(f"番号地址: {real_url} ")
            # https://9sex.tv/#/home/video/332642
            # https://paycalling.com/web/video?id=340715
            html_content = await self._request_text(ctx, real_url)
            html_info = etree.fromstring(html_content, etree.HTMLParser())
            title = get_title(html_info)
            if not title:
                raise CralwerException("数据获取失败: 未获取到title！")
            number = get_web_number(html_info, number)
            release = get_release(html_info)
            cover_url = get_cover(html_info)
            # poster_url = get_poster(html_info)
            studio = get_studio(html_info)
            publisher = ""
            runtime = get_runtime(html_info)
            score = ""
            series = ""
            director = ""
            trailer = ""
            outline = get_outline(html_info)
            actor = get_actor(html_info)
            tag = get_tag(html_info)
            year = get_year(release)
            extrafanart = get_extrafanart(html_info)
            mosaic = get_mosaic(html_info, studio)
            return CrawlerData(
                number=number,
                title=title,
                originaltitle=title,
                actors=split_values(actor),
                outline=outline,
                originalplot=outline,
                tags=split_values(tag),
                release=release.replace("N/A", ""),
                year=year,
                runtime=str(runtime).replace("N/A", ""),
                score=str(score).replace("N/A", ""),
                series=series.replace("N/A", ""),
                directors=split_values(director.replace("N/A", "")),
                studio=studio.replace("N/A", ""),
                publisher=publisher.replace("N/A", ""),
                thumb=cover_url,
                poster=poster_url,
                extrafanart=extrafanart,
                trailer=trailer,
                image_download=False,
                image_cut=image_cut,
                mosaic=mosaic,
                external_id=re.sub("http[s]?://[^/]+", avsex_url, real_url),
            )
        raise CralwerException("未找到匹配的详情页")
