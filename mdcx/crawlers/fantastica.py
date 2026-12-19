import re

from lxml import etree

from ..base.web import get_imgsize
from ..config.enums import Website
from .base import BaseCrawler, Context, CralwerException, CrawlerData, split_values


def get_web_number(html, number):
    result = html.xpath("//dt[contains(text(),'作品番号')]/following-sibling::dd/text()")
    return result[0].strip() if result else number


def get_title(html):
    result = html.xpath('//div[@class="title-area"]/h2/text()')
    return result[0] if result else ""


def get_actor(html):
    result = html.xpath("//th[contains(text(),'出演者')]/following-sibling::td//text()")
    actor_new_list = []
    for a in result:
        if a.strip():
            actor_new_list.append(a.strip())
    return ",".join(actor_new_list) if actor_new_list else ""


def get_extrafanart(html):
    return html.xpath('//div[@class="vr_images clearfix"]/div[@class="vr_image"]/a/@href')


def get_release(html):
    result = html.xpath("//th[contains(text(),'発売日')]/following-sibling::td//text()")
    return result[0].replace("年", "-").replace("月", "-").replace("日", "").strip() if result else ""


def get_year(release):
    try:
        result = str(re.search(r"\d{4}", release).group())
        return result
    except Exception:
        return release


def get_runtime(html):
    result = html.xpath("//th[contains(text(),'収録時間')]/following-sibling::td//text()")
    return result[0].replace("分", "").strip() if result else ""


def get_tag(html):
    result = html.xpath("//th[contains(text(),'ジャンル')]/following-sibling::td/a/text()")
    new_list = []
    for a in result:
        new_list.append(a.strip())
    return ",".join(new_list)


def get_series(html):
    result = html.xpath("//th[contains(text(),'シリーズ')]/following-sibling::td//text()")
    return result[0].strip() if result else ""


def get_cover(html):
    result = html.xpath('//div[@class="vr_wrapper clearfix"]/div[@class="img"]/img/@src')
    cover = result[0] if result else ""
    if cover == "https://assets.fantastica-vr.com/assets/common/img/dummy_large_white.jpg":
        cover = ""
    return cover


def get_outline(html):
    return html.xpath('string(//p[@class="explain"])')


def get_real_url(html, number):
    result = html.xpath('//section[@class="item_search item_list clearfix"]/div/ul/li/a')
    for each in result:
        href = each.get("href")
        poster = each.xpath("img/@src")
        if number.lower().replace("-", "") in href.lower().replace("-", ""):
            poster = poster[0] if poster else ""
            if poster == "https://assets.fantastica-vr.com/assets/common/img/dummy_white.jpg":
                poster = ""
            real_url = "http://fantastica-vr.com" + href if "http" not in href else href
            return real_url, poster
    return "", ""


class FantasticaCrawler(BaseCrawler):
    @classmethod
    def site(cls) -> Website:
        return Website.FANTASTICA

    @classmethod
    def base_url_(cls) -> str:
        return "http://fantastica-vr.com"

    async def _scrape(self, ctx: Context) -> CrawlerData:
        number = ctx.input.number
        appoint_url = ctx.input.appoint_url
        real_url = appoint_url
        image_cut = "right"
        image_download = False
        search_url = ""
        mosaic = ""
        poster = ""

        # search_url = 'http://fantastica-vr.com/items/search?q=FAKWM001'

        if not real_url:
            # 通过搜索获取real_url
            search_url = f"{self.base_url}/items/search?q={number}"
            ctx.debug(f"搜索地址: {search_url} ")
            html_search = await self._request_text(ctx, search_url, search=True)
            html = etree.fromstring(html_search, etree.HTMLParser())
            real_url, poster = get_real_url(html, number)
            image_download = True
            if not real_url:
                raise CralwerException("搜索结果: 未匹配到番号！")
        if real_url:
            ctx.debug(f"番号地址: {real_url} ")
            html_content = await self._request_text(ctx, real_url)
            html_info = etree.fromstring(html_content, etree.HTMLParser())
            title = get_title(html_info)
            if not title:
                raise CralwerException("数据获取失败: 未获取到 title！")
            outline = get_outline(html_info)
            actor = get_actor(html_info)
            cover_url = get_cover(html_info)
            release = get_release(html_info)
            year = get_year(release)
            runtime = get_runtime(html_info)
            score = ""
            series = get_series(html_info)
            tag = get_tag(html_info)
            director = ""
            studio = "ファンタスティカ"
            publisher = "ファンタスティカ"
            extrafanart = get_extrafanart(html_info)
            trailer = ""
            mosaic = "有码"
            if not poster and extrafanart:
                w, h = await get_imgsize(extrafanart[0], client=self.async_client)
                if w > h:
                    poster = extrafanart[0]
                    image_download = True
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
                poster=poster,
                extrafanart=extrafanart,
                trailer=trailer,
                image_download=image_download,
                image_cut=image_cut,
                mosaic=mosaic,
                external_id=real_url,
            )
        raise CralwerException("未找到匹配的详情页")
