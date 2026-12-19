import re

from lxml import etree

from ..config.enums import Website
from .base import BaseCrawler, Context, CralwerException, CrawlerData, split_values


def get_web_number(html, number):
    result = html.xpath("//dt[contains(text(),'作品番号')]/following-sibling::dd/text()")
    return result[0].strip() if result else number


def get_title(
    html,
    title,
    number,
    actors,
):
    if not title:
        result = html.xpath("//title/text()")
        if result and (number in result[0] or html.xpath('//div[@class="video_description"]')):
            title = result[0].replace(number, "")
            for key in actors:
                title = title.replace(key, "")
            number_123 = re.findall(r"\d+", number)
            for each in number_123:
                title = title.replace(each, "")
    return title.strip()


def get_actor(html):
    actor_list = html.xpath('//div[@class="video_description"]/a[contains(@href, "performer/")]/text()')
    actor_new_list = []
    for a in actor_list:
        if a.strip():
            actor_new_list.append(a.strip())
    return ",".join(actor_new_list)


def get_studio(html):
    result = html.xpath("string(//div[@class='tag_box d-flex flex-wrap p-1 col-12 mb-1']/a[@title='片商'])")
    return result.strip()


def get_extrafanart(html):
    result = html.xpath('//div[@id="stills"]/div/img/@src')
    for i in range(len(result)):
        result[i] = "https://lulubar.net" + result[i]
    return result


def get_release(html):
    result = html.xpath('//div[@class="video_description"]/span[contains(text(), "發行時間")]/text()')
    return result[0].replace("發行時間: ", "").strip() if result else ""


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
    result = html.xpath('//div[@class="kv_tag"]/a/text()')
    new_list = []
    for a in result:
        new_list.append(a.strip())
    return ",".join(new_list)


def get_cover(html_content):
    result = re.findall(r"background-image: url\('([^']+)", html_content)
    cover = result[0] if result else ""
    return cover


def get_outline(html):
    a = html.xpath('//div[@class="kv_description"]/text()')
    return a[0].strip() if a else ""


def get_real_url(html):
    title = ""
    real_url = ""
    poster_url = ""
    result = html.xpath('//div[@class="col-sm-2 search_item"]')
    for each in result:
        each_title = each.xpath('a/div[@class="album_text"]/text()')
        each_href = each.xpath("a/@href")
        each_poster = each.xpath('a/div[@class="search_img"]/img/@src')
        if each_title and each_href:
            title = each_title[0]
            real_url = "https://love6.tv" + each_href[0]
            poster_url = each_poster[0] if each_poster else ""
        break
    return title, real_url, poster_url


def get_webnumber(html, number):
    number_list = html.xpath('//div[@class="video_description"]/span[contains(text(), "番號")]/text()')
    return number_list[0].replace("番號 : ", "").strip() if number_list else number


class Love6Crawler(BaseCrawler):
    @classmethod
    def site(cls) -> Website:
        return Website.LOVE6

    @classmethod
    def base_url_(cls) -> str:
        return "https://love6.tv"

    async def _scrape(self, ctx: Context) -> CrawlerData:
        number = ctx.input.number
        appoint_url = ctx.input.appoint_url
        real_url = appoint_url
        image_cut = ""
        url_search = ""
        mosaic = ""
        title = ""
        poster = ""

        if not real_url:
            # 通过搜索获取real_url
            url_search = f"{self.base_url}/search/all/?search_text={number}"
            ctx.debug(f"搜索地址: {url_search} ")
            html_search = await self._request_text(ctx, url_search, search=True)
            html = etree.fromstring(html_search, etree.HTMLParser())
            title, real_url, poster = get_real_url(html)
            if not real_url:
                raise CralwerException("搜索结果: 未匹配到番号！")
        if real_url:
            ctx.debug(f"番号地址: {real_url} ")
            html_content = await self._request_text(ctx, real_url)
            html_info = etree.fromstring(html_content, etree.HTMLParser())
            number = get_webnumber(html_info, number)
            actor = get_actor(html_info)
            title = get_title(html_info, title, number, split_values(actor))
            if not title:
                raise CralwerException("数据获取失败: 未获取到标题")
            outline = get_outline(html_info)
            cover_url = get_cover(html_content)
            tag = get_tag(html_info)
            release = get_release(html_info)
            year = get_year(release)
            runtime = ""
            score = ""
            series = ""
            director = ""
            studio = ""
            publisher = ""
            extrafanart = ""
            trailer = ""
            mosaic = ""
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
                image_download=False,
                image_cut=image_cut,
                mosaic=mosaic,
                external_id=real_url,
            )
        raise CralwerException("未找到匹配的详情页")
