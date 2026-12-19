import re

from lxml import etree

from ..config.enums import Website
from .base import BaseCrawler, Context, CralwerException, CrawlerData, split_values
from .guochan import get_extra_info, get_number_list


def get_detail_info(
    html,
    real_url,
    number,
    file_path,
):
    href = re.split(r"[/.]", real_url)[-2]
    title_h1 = html.xpath(
        '//h3[@class="title" and not(contains(normalize-space(.), "目录")) and not(contains(normalize-space(.), "为你推荐"))]/text()'
    )
    title = title_h1[0].replace(number + " ", "").strip() if title_h1 else ""
    actor = get_extra_info(title, file_path, info_type="actor")
    tag = get_extra_info(title, file_path, info_type="tag")
    cover_url = html.xpath(f'//a[@data-original and contains(@href,"{href}")]/@data-original')
    cover_url = cover_url[0] if cover_url else ""

    return number, title, actor, cover_url, tag


def get_real_url(html, number_list, hscangku_url):
    item_list = html.xpath('//a[@class="stui-vodlist__thumb lazyload"]')
    for each in item_list:
        # href="/vodplay/41998-1-1.html"
        detail_url = hscangku_url + each.get("href")
        title = each.xpath("@title")[0]
        if title and detail_url:
            for n in number_list:
                temp_n = re.sub(r"[\W_]", "", n).upper()
                temp_title = re.sub(r"[\W_]", "", title).upper()
                if temp_n in temp_title:
                    return True, n, title, detail_url
    return False, "", "", ""


class HSCangKuCrawler(BaseCrawler):
    @classmethod
    def site(cls) -> Website:
        return Website.HSCANGKU

    @classmethod
    def base_url_(cls) -> str:
        return "http://hsck.net"

    async def get_redirected_url(self, ctx: Context, url):
        response = await self._request_text(ctx, url, search=True)
        if (redirected_url := re.search(r'"(https?://.*?)"', response)) is None:
            return
        redirected_url = redirected_url.group(1)
        response, err = await self.async_client.request("GET", f"{redirected_url}{url}&p=", allow_redirects=False)
        if response and response.redirect_url:
            return response.redirect_url

    async def _scrape(self, ctx: Context) -> CrawlerData:
        number = ctx.input.number
        appoint_url = ctx.input.appoint_url
        file_path = str(ctx.input.file_path or "")
        appoint_number = ctx.input.appoint_number
        title = ""
        cover_url = ""
        real_url = appoint_url
        hscangku_url = self.base_url

        if not real_url:
            # 处理番号
            number_list, filename_list = get_number_list(number, appoint_number, file_path)
            n_list = number_list[:1] + filename_list
            # 处理重定向
            hscangku_url = await self.get_redirected_url(ctx, hscangku_url)
            if not hscangku_url:
                raise CralwerException("没有正确的 hscangku_url，无法刮削")
            for each in n_list:
                real_url = f"{hscangku_url}/vodsearch/-------------.html?wd={each}&submit="
                ctx.debug(f"请求地址: {real_url} ")
                response = await self._request_text(ctx, real_url, search=True)
                search_page = etree.fromstring(response, etree.HTMLParser())
                result, number, title, real_url = get_real_url(search_page, n_list, hscangku_url)
                if result:
                    break
            else:
                raise CralwerException("没有匹配的搜索结果")
        ctx.debug(f"番号地址: {real_url} ")
        response = await self._request_text(ctx, real_url)
        detail_page = etree.fromstring(response, etree.HTMLParser())
        number, title, actor, cover_url, tag = get_detail_info(detail_page, real_url, number, file_path)
        if not title:
            raise CralwerException("未找到作品标题")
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
