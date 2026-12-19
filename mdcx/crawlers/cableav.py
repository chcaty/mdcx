import re

import zhconv
from lxml import etree

from ..config.enums import Website
from .base import BaseCrawler, Context, CralwerException, CrawlerData, split_values
from .guochan import get_extra_info, get_number_list


def get_detail_info(html, number, file_path):
    title_h1 = html.xpath('//div[@class="entry-content "]/p/text()')
    title = title_h1[0].replace(number + " ", "").strip() if title_h1 else number
    actor = get_extra_info(title, file_path, info_type="actor")
    tmp_tag = html.xpath('//header//div[@class="categories-wrap"]/a/text()')
    # 标签转简体
    tag = zhconv.convert(tmp_tag[0], "zh-cn") if tmp_tag else ""
    cover_url = html.xpath('//meta[@property="og:image"]/@content')
    cover_url = cover_url[0] if cover_url else ""

    return number, title, actor, cover_url, tag


def get_real_url(html, number_list):
    item_list = html.xpath('//h3[contains(@class,"title")]//a[@href and @title]')
    for each in item_list:
        # href="https://cableav.tv/Xq1Sg3SvZPk/"
        detail_url = each.get("href")
        title = each.xpath("text()")[0]
        if title and detail_url:
            for n in number_list:
                temp_n = re.sub(r"[\W_]", "", n).upper()
                temp_title = re.sub(r"[\W_]", "", title).upper()
                if temp_n in temp_title:
                    return True, n, title, detail_url
    return False, "", "", ""


class CableavCrawler(BaseCrawler):
    @classmethod
    def site(cls) -> Website:
        return Website.CABLEAV

    @classmethod
    def base_url_(cls) -> str:
        return "https://cableav.tv"

    async def _scrape(self, ctx: Context) -> CrawlerData:
        number = ctx.input.number
        appoint_url = ctx.input.appoint_url
        file_path = str(ctx.input.file_path or "")
        appoint_number = ctx.input.appoint_number
        title = ""
        cover_url = ""
        real_url = appoint_url
        cableav_url = self.base_url

        if not real_url:
            # 处理番号
            number_list, filename_list = get_number_list(number, appoint_number, file_path)
            n_list = number_list[:1] + filename_list
            for each in n_list:
                real_url = f"{cableav_url}/?s={each}"
                # real_url = 'https://cableav.tv/s?s=%E6%9F%9A%E5%AD%90%E7%8C%AB'
                ctx.debug(f"请求地址: {real_url} ")
                response = await self._request_text(ctx, real_url)
                search_page = etree.fromstring(response, etree.HTMLParser())
                result, number, title, real_url = get_real_url(search_page, n_list)
                # real_url = 'https://cableav.tv/hyfaqwfjhio'
                if result:
                    break
            else:
                raise CralwerException("没有匹配的搜索结果")
        ctx.debug(f"番号地址: {real_url} ")
        response, error = await self.async_client.get_text(real_url)
        if response is None:
            raise CralwerException(f"没有找到数据 {error} ")
        detail_page = etree.fromstring(response, etree.HTMLParser())
        number, title, actor, cover_url, tag = get_detail_info(detail_page, number, file_path)
        return CrawlerData(
            number=number,
            title=title,
            originaltitle=title,
            actors=split_values(actor),
            tags=split_values(tag),
            external_id=real_url,
            thumb=cover_url,
            image_download=False,
            image_cut="no",
            mosaic="国产",
        )
