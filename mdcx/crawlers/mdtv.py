import re

from lxml import etree

from ..config.enums import Website
from .base import BaseCrawler, Context, CralwerException, CrawlerData, split_values
from .guochan import get_actor_list, get_lable_list, get_number_list


def get_title(html):
    result = html.xpath('//div[@class="blog-single"]/div/a/@title')
    return result[0].replace("\t", "").strip(" .") if result else ""


def get_some_info(html, title, file_path):
    series_list = html.xpath('(//div[@class="category"])[1]/text()')
    tag_list = html.xpath('(//div[@class="category"])[2]/a/text()')
    actor_list = html.xpath('(//div[@class="category"])[3]/a/text()')

    # 未找到演员时，看热门演员是否在标题和各种信息里
    series = series_list[0] if series_list else ""
    tag = ",".join(tag_list)
    actor_fake_name = any("未知" in item for item in actor_list)
    actor_list = [] if actor_fake_name else actor_list
    if not actor_list:
        all_info = title + series + tag + file_path
        all_actor = get_actor_list()
        for each in all_actor:
            if each in all_info:
                actor_list.append(each)
    new_actor_list = []
    [new_actor_list.append(i) for i in actor_list if i and i not in new_actor_list]

    # 去除标签里的演员
    for each in actor_list:
        if each in tag_list:
            tag_list.remove(each)
    new_tag_list = []
    [new_tag_list.append(i) for i in tag_list if i and i not in new_tag_list]

    return series, ",".join(new_tag_list), ",".join(new_actor_list)


def get_studio(series, tag, lable_list):
    word_list = [series]
    word_list.extend(tag.split(","))
    for word in word_list:
        if word in lable_list:
            return word
    return ""


def get_real_url(
    html,
    number,
    mdtv_url,
    file_path,
):
    real_url = ""
    a = re.search(r"(\d*[A-Z]{2,})\s*(\d{3,})", number)
    real_number = number
    if a:
        real_number = a[1] + "-" + a[2]
    result = html.xpath('//h4[@class="post-title"]')
    cd = re.findall(r"((AV|EP)\d{1})", file_path.upper())
    for each in result:
        title = each.xpath("a/@title")[0].upper()
        href = each.xpath("a/@href")[0]
        title_1 = title.replace(".", "").replace("-", "").replace(" ", "")
        number_1 = number.replace(".", "").replace("-", "").replace(" ", "")
        if number in title or real_number in title or number_1 in title_1:
            real_url = mdtv_url + href
            if cd:
                if cd[0][0] in title_1.upper():
                    break
            else:
                break
    return real_url


def get_cover(html, mdtv_url):
    result = html.xpath('//div[@class="blog-single"]/div/a/img/@src')
    if result:
        result = result[0]
        if "http" not in result:
            result = mdtv_url + result
    return result if result else ""


def get_year(release):
    result = re.search(r"\d{4}", release)
    return result[0] if result else release


def get_release(cover_url):
    a = re.search(r"\/(\d{4})(\d{2})(\d{2})-", cover_url)
    return f"{a[1]}-{a[2]}-{a[3]}" if a else ""


def get_tag(html):  # 获取演员
    result = html.xpath('//div[@class="category"]/a[contains(@href, "/class/")]/text()')
    return ",".join(result)


def get_real_number_title(
    number,
    title,
    number_list,
    appoint_number,
    appoint_url,
    lable_list,
    tag,
    actor,
    series,
):
    # 指定番号时，使用指定番号
    if appoint_number:
        number = appoint_number
        temp_title = title.replace(number, "")
        if len(temp_title) > 4:
            title = temp_title
    else:
        # 当从文件名没有获取番号时或者指定网址时，尝试从标题里获取番号
        if number not in number_list or appoint_url:
            title_number_list, filename_list = get_number_list(number, appoint_number, title)
            if title_number_list:
                number = title_number_list[0]
                number_list = title_number_list

        # 从文件名或标题中获取到番号时，对番号进行处理：番号里面没有横线时加横线
        if number in number_list:
            if number != title:
                title = title.replace(number, "").replace(number.lower(), "")
            if "-" not in number:
                if re.search(r"[A-Z]{4,}\d{2,}", number):
                    result = re.search(r"([A-Z]{4,})(\d{2,})", number)
                    number = result[1] + "-" + result[2]
                else:
                    result = re.search(r"\d{3,}", number)
                    if result:
                        number = number.replace(result[0], "-" + result[0])
            if number != title:
                title = title.replace(number, "")
        # 否则使用标题作为番号
        else:
            number = title
    temp_title = get_real_title(title, number_list, lable_list, tag, actor, series)
    if number == title:
        number = temp_title

    # 添加分集标识
    cd = re.findall(r"((AV|EP)\d{1})", title.upper())
    if cd and cd[0][0] not in number:
        number = number + " " + cd[0][0]

    return number, temp_title


def get_real_title(
    title,
    number_list,
    lable_list,
    tag,
    actor,
    series,
):
    # 去除标题里的番号
    for number in number_list:
        title = title.replace(number, "")

    # 去除标题后的发行商
    title_list = re.split("[. ]", title)
    if len(title_list) > 1:
        for key in lable_list:
            for each in title_list:
                if key in each:
                    title_list.remove(each)
        if title_list[-1].lower() == "x":
            title_list.pop()
        title = " ".join(title_list)
    for each in tag.split(","):
        if each:
            title = title.replace("" + each, "")
    for each in actor.split(","):
        if each:
            title = title.replace(" " + each, "")
    title = title.lstrip(series + " ").replace("..", ".").replace("  ", " ")

    return title.replace(" x ", "").replace(" X ", "").strip(" -.")


class MdtvCrawler(BaseCrawler):
    @classmethod
    def site(cls) -> Website:
        return Website.MDTV

    @classmethod
    def base_url_(cls) -> str:
        return "https://www.mdpjzip.xyz"

    async def _scrape(self, ctx: Context) -> CrawlerData:
        number = ctx.input.number
        appoint_url = ctx.input.appoint_url
        file_path = str(ctx.input.file_path or "")
        appoint_number = ctx.input.appoint_number
        lable_list = get_lable_list()
        title = ""
        cover_url = ""

        mdtv_url = self.base_url
        real_url = appoint_url
        search_url = f"{mdtv_url}/index.php/vodsearch/-------------.html"

        # 处理番号
        number_list, filename_list = get_number_list(number, appoint_number, file_path)
        if not real_url:
            total_number_list = number_list + filename_list
            number_list_new = list(set(total_number_list))
            number_list_new.sort(key=total_number_list.index)
            for number in number_list_new:
                debug_info = f'搜索地址: {search_url} {{"wd": {number}}}'
                ctx.debug(debug_info)
                response, error = await self.async_client.post_text(search_url, data={"wd": number})
                if response is None:
                    raise CralwerException(f"网络请求错误: {error}")
                if "没有找到匹配数据" in response:
                    debug_info = "搜索结果: 没有搜索内容"
                    ctx.debug(debug_info)
                else:
                    break
            else:
                raise CralwerException(debug_info)
            detail_page = etree.fromstring(response, etree.HTMLParser())
            real_url = get_real_url(detail_page, number, mdtv_url, file_path)
            if real_url:
                debug_info = f"番号地址: {real_url} "
                ctx.debug(debug_info)
            else:
                raise CralwerException("搜索结果: 未匹配到番号！")
        if real_url:
            html_content = await self._request_text(ctx, real_url)
            html_info = etree.fromstring(html_content, etree.HTMLParser())
            title = get_title(html_info)  # 获取标题
            if not title:
                raise CralwerException("数据获取失败: 未获取到title！")
            series, tag, actor = get_some_info(html_info, title, file_path)
            cover_url = get_cover(html_info, mdtv_url)  # 获取cover
            release = get_release(cover_url)
            year = get_year(release)
            studio = get_studio(series, tag, lable_list)
            number, title = get_real_number_title(
                number, title, number_list, appoint_number, appoint_url, lable_list, tag, actor, series
            )
            return CrawlerData(
                number=number,
                title=title,
                originaltitle=title,
                actors=split_values(actor),
                tags=split_values(tag),
                release=release,
                year=year,
                series=series,
                studio=studio,
                publisher=studio,
                external_id=real_url,
                thumb=cover_url,
                image_download=False,
                image_cut="no",
                mosaic="国产",
            )
        raise CralwerException("未找到匹配的详情页")
