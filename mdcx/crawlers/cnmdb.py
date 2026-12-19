import re
from urllib.parse import unquote, urlsplit

from lxml import etree

from ..config.enums import Website
from .base import BaseCrawler, Context, CralwerException, CrawlerData, split_values
from .guochan import get_number_list


def get_detail_info(html, real_url):
    number = unquote(real_url.split("/")[-1])
    item_list = html.xpath('//ol[@class="breadcrumb"]//text()')
    new_item_list = []
    [new_item_list.append(i) for i in item_list if i.strip()]
    if new_item_list:
        title = new_item_list[-1].strip()
        studio = "麻豆" if "麻豆" in new_item_list[1] else new_item_list[-2].strip()
        title, number, actor, series = get_actor_title(title, number, studio)
        if "系列" in new_item_list[-2]:
            series = new_item_list[-2].strip()
        cover = html.xpath('//div[@class="post-image-inner"]/img/@src')
        cover = cover[0] if cover else ""
        return True, number, title, actor, real_url, cover, studio, series
    return False, "", "", "", "", "", "", ""


def get_search_info(html, number_list):
    item_list = html.xpath('//div[@class="post-item"]')
    for each in item_list:
        title = each.xpath("h3/a/text()")
        if title:
            for n in number_list:
                if n.upper() in title[0].upper():
                    number = n
                    real_url = each.xpath("h3/a/@href")
                    real_url = real_url[0] if real_url else ""
                    cover = each.xpath('div[@class="post-item-image"]/a/div/img/@src')
                    cover = cover[0] if cover else ""
                    studio_url = each.xpath("a/@href")
                    studio_url = studio_url[0] if studio_url else ""
                    studio = each.xpath("a/span/text()")
                    studio = studio[0] if studio else ""
                    if "麻豆" in studio_url:
                        studio = "麻豆"
                    title, number, actor, series = get_actor_title(title[0], number, studio)
                    return True, number, title, actor, real_url, cover, studio, series
    return False, "", "", "", "", "", "", ""


def get_actor_title(title, number, studio):
    temp_list = re.split(r"[\., ]", title.replace("/", "."))
    actor_list = []
    new_title = ""
    series = ""
    for i in range(len(temp_list)):
        if number.upper() in temp_list[i].upper():
            number = temp_list[i]
            continue
        if "系列" in temp_list[i]:
            series = temp_list[i]
            continue
        if i < 2 and ("传媒" in temp_list[i] or studio in temp_list[i]):
            continue
        if i > 2 and (
            studio == temp_list[i] or "麻豆" in temp_list[i] or "出品" in temp_list[i] or "传媒" in temp_list[i]
        ):
            break
        if i < 3 and len(temp_list[i]) <= 4 and len(actor_list) < 1:
            actor_list.append(temp_list[i])
            continue
        if len(temp_list[i]) <= 3 and len(temp_list[i]) > 1:
            actor_list.append(temp_list[i])
            continue
        new_title += "." + temp_list[i]
    title = new_title if new_title else title
    return title.strip("."), number, ",".join(actor_list), series


class CnmdbCrawler(BaseCrawler):
    @classmethod
    def site(cls) -> Website:
        return Website.CNMDB

    @classmethod
    def base_url_(cls) -> str:
        return "https://cnmdb.net"

    async def _scrape(self, ctx: Context) -> CrawlerData:
        if urlsplit(ctx.input.appoint_url or self.base_url).hostname in {"cnmdb.net", "www.cnmdb.net"}:
            raise CralwerException("CNMDB 默认域名已停放，请配置有效的站点地址")
        number = ctx.input.number
        appoint_url = ctx.input.appoint_url
        file_path = str(ctx.input.file_path or "")
        appoint_number = ctx.input.appoint_number
        title = ""
        cover_url = ""
        real_url = appoint_url
        series = ""

        if real_url:
            ctx.debug(f"番号地址: {real_url} ")
            response, error = await self.async_client.get_text(real_url)
            if response is not None:
                detail_page = etree.fromstring(response, etree.HTMLParser())
                result, number, title, actor, real_url, cover_url, studio, series = get_detail_info(
                    detail_page, real_url
                )
            else:
                raise CralwerException("没有找到数据")
        else:
            # 处理番号
            number_list, filename_list = get_number_list(number, appoint_number, file_path)
            for each in number_list:
                real_url = self.base_url + "/" + each
                ctx.debug(f"请求地址: {real_url} ")
                response, error = await self.async_client.get_text(real_url)
                if response is not None:
                    detail_page = etree.fromstring(response, etree.HTMLParser())
                    result, number, title, actor, real_url, cover_url, studio, series = get_detail_info(
                        detail_page, real_url
                    )
                    break
            else:
                filename_list = re.split(r"[\.,，]", file_path)
                for each in filename_list:
                    if len(each) < 5 or "传媒" in each or "麻豆" in each:
                        continue
                    search_url = f"{self.base_url}/s0?q={each}"
                    ctx.debug(f"请求地址: {search_url} ")
                    response = await self._request_text(ctx, search_url, search=True)
                    search_page = etree.fromstring(response, etree.HTMLParser())
                    result, number, title, actor, real_url, cover_url, studio, series = get_search_info(
                        search_page, number_list
                    )
                    if result:
                        break
                else:
                    raise CralwerException("没有匹配的搜索结果")
        if not result or not title:
            raise CralwerException("未找到匹配的作品")
        return CrawlerData(
            number=number,
            title=title,
            originaltitle=title,
            actors=split_values(actor),
            series=series,
            studio=studio,
            publisher=studio,
            external_id=real_url,
            thumb=cover_url,
            image_download=False,
            image_cut="no",
            mosaic="国产",
        )
