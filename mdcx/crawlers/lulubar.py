import re

from lxml import etree

from ..config.enums import Website
from .base import BaseCrawler, Context, CralwerException, CrawlerData, split_values


def get_web_number(html, number):
    result = html.xpath("//dt[contains(text(),'作品番号')]/following-sibling::dd/text()")
    return result[0].strip() if result else number


def get_title(html):
    try:
        result = html.xpath("//title/text()")[0].split("|")
        number = result[0].strip()
        title = result[1].replace(number, "").strip()
        if not title or "撸撸吧" in title:
            title = number
        return title, number
    except Exception:
        return "", ""


def get_actor(html):
    actor_list = html.xpath('//a[@title="女优"]/text()')
    actor_new_list = []
    for a in actor_list:
        if a.strip():
            actor_new_list.append(a.strip())
    return ",".join(actor_new_list) if actor_new_list else ""


def get_studio(html):
    result = html.xpath("string(//div[@class='tag_box d-flex flex-wrap p-1 col-12 mb-1']/a[@title='片商'])")
    return result.strip()


def get_extrafanart(html):
    result = html.xpath('//div[@id="stills"]/div/img/@src')
    for i in range(len(result)):
        result[i] = "https://lulubar.co" + result[i]
    return result


def get_release(html):
    result = html.xpath("//a[contains(@title,'上架日')]/@title")
    return result[0].replace("上架日", "").strip() if result else ""


def get_year(release):
    try:
        result = str(re.search(r"\d{4}", release).group())
        return result
    except Exception:
        return release


def get_mosaic(html):
    result = html.xpath('//div[@class="tag_box d-flex flex-wrap p-1 col-12 mb-1"]/a[@class="tag"]/text()')
    total = ",".join(result)
    mosaic = ""
    if "有码" in total:
        mosaic = "有码"
    elif "国产" in total:
        mosaic = "国产"
    elif "无码" in total:
        mosaic = "无码"
    return mosaic


def get_tag(html):
    result = html.xpath(
        '//div[@class="tag_box d-flex flex-wrap p-1 col-12 mb-1"]/a[@class="tag" and contains(@href,"bytagdetail")]/text()'
    )
    new_list = []
    for a in result:
        new_list.append(a.strip())
    return ",".join(new_list)


def get_cover(html):
    result = html.xpath('//a[@class="notVipAd imgBoxW position-relative d-block"]/img/@src')
    cover = result[0] if result else ""
    return f"https://lulubar.co{cover}" if cover and "http" not in cover else cover


def get_outline(html):
    a = html.xpath('//p[@class="video_container_info"]/text()')
    return a[0] if a else ""


def get_real_url(html, number):
    result = html.xpath('//a[@class="imgBoxW"]')
    for each in result:
        href = each.get("href")
        title = each.xpath("img/@alt")
        poster = each.xpath("img/@src")
        if title and title[0].startswith(number.lower()) and href:
            poster = f"https://lulubar.co{poster[0]}" if poster else ""
            return (
                "https://lulubar.co" + href,
                f"https://lulubar.co{poster}" if poster and "http" not in poster else poster,
            )
    return "", ""


class LulubarCrawler(BaseCrawler):
    @classmethod
    def site(cls) -> Website:
        return Website.LULUBAR

    @classmethod
    def base_url_(cls) -> str:
        return "https://lulubar.co"

    async def _scrape(self, ctx: Context) -> CrawlerData:
        number = ctx.input.number
        appoint_url = ctx.input.appoint_url
        real_url = appoint_url
        image_cut = "right"
        image_download = False
        url_search = ""
        mosaic = ""
        poster = ""

        # real_url = 'https://lulubar.co/video/detail?id=340460'

        if not real_url:
            # 通过搜索获取real_url
            url_search = f"{self.base_url}/video/bysearch?search={number}&page=1"
            ctx.debug(f"搜索地址: {url_search} ")
            html_search = await self._request_text(ctx, url_search, search=True)
            html = etree.fromstring(html_search, etree.HTMLParser())
            real_url, poster = get_real_url(html, number)
            if not real_url:
                raise CralwerException("搜索结果: 未匹配到番号！")
        if real_url:
            ctx.debug(f"番号地址: {real_url} ")
            html_content = await self._request_text(ctx, real_url)
            html_info = etree.fromstring(html_content, etree.HTMLParser())
            title, number = get_title(html_info)
            if not title:
                raise CralwerException("数据获取失败: 未获取到 title！")
            outline = get_outline(html_info)
            actor = get_actor(html_info)
            cover_url = get_cover(html_info)
            release = get_release(html_info)
            year = get_year(release)
            runtime = ""
            score = ""
            tag = get_tag(html_info)
            series = ""
            director = ""
            studio = get_studio(html_info)
            publisher = ""
            extrafanart = get_extrafanart(html_info)
            trailer = ""
            mosaic = get_mosaic(html_info)
            return CrawlerData(
                number=number,
                title=title,
                originaltitle=title,
                actors=split_values(actor),
                outline=outline,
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
