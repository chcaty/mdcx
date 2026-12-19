import json
import re
import urllib.parse

from lxml import etree

from ..config.enums import Website
from ..number import numbers_match
from .base import BaseCrawler, Context, CralwerException, CrawlerData, split_values


def get_web_number(html):
    result = html.xpath('//*[contains(text(), "番號") or contains(text(), "番号")]//span/text()')
    return result[0].strip() if result else ""


def get_number(html, number):
    result = html.xpath('//*[contains(text(), "番號") or contains(text(), "番号")]//span/text()')
    num = result[0].strip() if result else ""
    return number if number else num


def get_title(html):
    result = html.xpath('//div[@class="video-title my-3"]/h1/text()')
    result = str(result[0]).strip() if result else ""
    # 去掉无意义的简介(马赛克破坏版)，'克破'两字简繁同形
    if not result or "克破" in result:
        return ""
    return result


def get_actor(html):
    try:
        actor_list = html.xpath('//*[contains(text(), "女優") or contains(text(), "女优")]//a/text()')
        result = ",".join(actor_list)
    except Exception:
        result = ""
    return result


def get_studio(html):
    result = html.xpath('//*[contains(text(), "廠商") or contains(text(), "厂商")]//a/text()')
    return result[0] if result else ""


def get_release(html):
    result = html.xpath('//i[@class="fa fa-clock me-2"]/../text()')
    if result:
        s = re.search(r"\d{4}-\d{2}-\d{2}", result[0]).group()
        return s if s else ""
    return ""


def get_year(release):
    try:
        result = str(re.search(r"\d{4}", release).group())
        return result
    except Exception:
        return release


def get_tag(html):
    result = html.xpath('//*[contains(text(), "標籤") or contains(text(), "标籤")]//a/text()')
    return ",".join(result) if result else ""


def get_cover(html):
    result = html.xpath('//script[@type="application/ld+json"]/text()')[0]
    if result:
        data_dict = json.loads(result)
        result = data_dict.get("thumbnailUrl", "")[0]
    return result if result else ""


def get_outline(html):
    result = html.xpath('//div[@class="video-info"]/p/text()')
    result = str(result[0]).strip() if result else ""
    # 去掉无意义的简介(马赛克破坏版)，'克破'两字简繁同形
    if not result or "克破" in result:
        return ""
    else:
        # 去除简介中的无意义信息，中间和首尾的空白字符、*根据分发等
        result = re.sub(r"[\n\t]", "", result).split("*根据分发", 1)[0].strip()
    return result


def get_series(html):
    result = html.xpath('//*[contains(text(), "系列")]//a/text()')
    result = result[0] if result else ""
    return result


def get_real_url(html, number):
    item_list = html.xpath('//div[@class="col oneVideo"]')
    for each in item_list:
        # href="/video?hid=99-21-39624"
        detail_url = each.xpath("string(.//a/@href)")
        title = each.xpath("string(.//h5)")
        # 注意去除马赛克破坏版这种几乎没有有效字段的条目
        if number.upper() in title and all(keyword not in title for keyword in ["克破", "无码破解", "無碼破解"]):
            return detail_url
    return ""


class AiravCcCrawler(BaseCrawler):
    @classmethod
    def site(cls) -> Website:
        return Website.AIRAV_CC

    @classmethod
    def base_url_(cls) -> str:
        return "https://airav.io"

    async def retry_request(self, ctx: Context, real_url):
        html_content = await self._request_text(ctx, real_url)
        html_info = etree.fromstring(html_content, etree.HTMLParser())
        title = get_title(html_info)  # 获取标题
        if not title:
            raise CralwerException("数据获取失败: 未获取到title！")
        web_number = get_web_number(html_info)  # 获取番号，用来替换标题里的番号
        web_number1 = f"[{web_number}]"
        title = title.replace(web_number1, "").strip()
        outline = get_outline(html_info)
        actor = get_actor(html_info)  # 获取actor
        cover_url = get_cover(html_info)  # 获取cover
        tag = get_tag(html_info)
        studio = get_studio(html_info)
        return html_info, title, outline, actor, cover_url, tag, studio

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
        airav_url = self.base_url
        if language == "zh_cn":
            airav_url += "/cn"

        if not real_url:
            # 通过搜索获取real_url https://airav.io/search_result?kw=ssis-200
            url_search = airav_url + f"/search_result?kw={number}"
            debug_info = f"搜索地址: {url_search} "
            ctx.debug(debug_info)
            html_search = await self._request_text(ctx, url_search, search=True)
            html = etree.fromstring(html_search, etree.HTMLParser())
            candidates = html.xpath('//div[@class="col oneVideo"]//a[@href]/@href')
            real_url = candidates[0] if len(candidates) == 1 else get_real_url(html, number)
            if not real_url:
                raise CralwerException("搜索结果: 未匹配到番号！")
            real_url = urllib.parse.urljoin(airav_url, real_url)
        if real_url:
            debug_info = f"番号地址: {real_url} "
            ctx.debug(debug_info)
            html_info, title, outline, actor, cover_url, tag, studio = await self.retry_request(ctx, real_url)
            if cover_url.startswith("/"):  # coverurl 可能是相对路径
                cover_url = urllib.parse.urljoin(airav_url, cover_url)
            temp_str = title + outline + actor + tag + studio
            if "�" in temp_str:
                debug_info = f"{number} 请求 airav_cc 返回内容存在乱码 �"
                raise CralwerException(debug_info)
            web_number = get_web_number(html_info)
            if web_number and not appoint_url and not numbers_match(number, web_number):
                raise CralwerException(f"AirAV_CC 详情页番号不符，预期 {number}，实际 {web_number}")
            number = get_number(html_info, number)
            release = get_release(html_info)
            year = get_year(release)
            runtime = ""
            score = ""
            series = get_series(html_info)
            director = ""
            publisher = ""
            extrafanart = ""
            if "无码" in tag or "無修正" in tag or "無码" in tag or "uncensored" in tag.lower():
                mosaic = "无码"
            title_rep = ["第一集", "第二集", " - 上", " - 下", " 上集", " 下集", " -上", " -下"]
            for each in title_rep:
                title = title.replace(each, "").strip()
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
                poster=cover_url.replace("big_pic", "small_pic"),
                extrafanart=extrafanart,
                image_download=image_download,
                image_cut=image_cut,
                mosaic=mosaic,
                external_id=real_url,
            )
        raise CralwerException("未找到匹配的详情页")
