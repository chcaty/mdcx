import re
from datetime import datetime

from lxml import etree

from ..config.enums import Website
from .base import BaseCrawler, Context, CralwerException, CrawlerData, split_values
from .guochan import get_extra_info, get_number_list


def get_detail_info(html, number, file_path):
    detail_info = html.xpath('//div[@class="entry-content u-text-format u-clearfix"]//p//text()')
    # detail_info = html.xpath('//div[@class="entry-content u-text-format u-clearfix"]//text()')
    title_h1 = html.xpath('//div[@class="cao_entry_header"]/header/h1/text()')
    title = title_h1[0].replace(number, "").strip() if title_h1 else number
    actor = ""
    number = ""
    for i, t in enumerate(detail_info):
        if re.search(r"番号|番號", t):
            temp_number = re.findall(r"(?:番号|番號)\s*：\s*(.+)\s*", t)
            number = temp_number[0] if temp_number else ""
        if "片名" in t:
            temp_title = re.findall(r"片名\s*：\s*(.+)\s*", t)
            title = temp_title[0] if temp_title else title.replace(number, "").strip()
        if t.endswith("女郎") and i + 1 < len(detail_info) and detail_info[i + 1].startswith("："):
            temp_actor = re.findall(r"：\s*(.+)\s*", detail_info[i + 1])
            actor = temp_actor[0].replace("、", ",") if temp_actor else ""
    number = number if number else title

    studio = html.xpath('string(//span[@class="meta-category"])').strip()
    cover_url = html.xpath('//div[@class="entry-content u-text-format u-clearfix"]/p/img/@src')
    cover_url = cover_url[0] if cover_url else ""
    actor = get_extra_info(title, file_path, info_type="actor") if actor == "" else actor
    # 处理发行时间，年份
    try:
        date_list = html.xpath("//time[@datetime]/@datetime")
        date_obj = datetime.strptime(date_list[0], "%Y-%m-%dT%H:%M:%S%z")
        release = date_obj.strftime("%Y-%m-%d")
        # 该字段应为字符串，nfo_title 替换该字段时 replace 函数第二个参数仅接受字符串参数
        year = str(date_obj.year)
    except Exception:
        release = ""
        year = ""
    return number, title, actor, cover_url, studio, release, year


def get_real_url(html, number_list):
    item_list = html.xpath('//div[@class="entry-media"]/div/a')
    for each in item_list:
        detail_url = each.get("href")
        # lazyload属性容易改变，去掉也能拿到结果
        title = each.xpath("img[@class]/@alt")[0]
        if title and detail_url:
            for n in number_list:
                temp_n = re.sub(r"[\W_]", "", n).upper()
                temp_title = re.sub(r"[\W_]", "", title).upper()
                if temp_n in temp_title:
                    return True, n, title, detail_url
    return False, "", "", ""


class MadouquCrawler(BaseCrawler):
    @classmethod
    def site(cls) -> Website:
        return Website.MADOUQU

    @classmethod
    def base_url_(cls) -> str:
        return "https://madouqu.com"

    async def _scrape(self, ctx: Context) -> CrawlerData:
        number = ctx.input.number
        appoint_url = ctx.input.appoint_url
        file_path = str(ctx.input.file_path or "")
        appoint_number = ctx.input.appoint_number
        title = ""
        cover_url = ""
        real_url = appoint_url
        madouqu_url = self.base_url

        if not real_url:
            # 处理番号
            number_list, filename_list = get_number_list(number, appoint_number, file_path)
            n_list = number_list[:1] + filename_list
            for each in n_list:
                real_url = f"{madouqu_url}/?s={each}"
                # real_url = 'https://madouqu.com/?s=XSJ-138.%E5%85%BB%E5%AD%90%E7%9A%84%E7%A7%98%E5%AF%86%E6%95%99%E5%AD%A6EP6'
                ctx.debug(f"请求地址: {real_url} ")
                response = await self._request_text(ctx, real_url)
                search_page = etree.fromstring(response, etree.HTMLParser())
                result, number, title, real_url = get_real_url(search_page, n_list)
                if result:
                    break
            else:
                raise CralwerException("没有匹配的搜索结果")
        ctx.debug(f"番号地址: {real_url} ")
        response, error = await self.async_client.get_text(real_url)
        if response is None:
            raise CralwerException(f"没有找到数据 {error} ")
        detail_page = etree.fromstring(response, etree.HTMLParser())
        number, title, actor, cover_url, studio, release, year = get_detail_info(detail_page, number, file_path)
        return CrawlerData(
            number=number,
            title=title,
            originaltitle=title,
            actors=split_values(actor),
            release=release,
            year=year,
            studio=studio,
            publisher=studio,
            external_id=real_url,
            thumb=cover_url,
            image_download=False,
            image_cut="no",
            mosaic="国产",
        )
