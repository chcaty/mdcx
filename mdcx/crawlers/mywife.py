import re

from lxml import etree

from ..base.web import check_url
from ..config.enums import Website
from .base import BaseCrawler, Context, CralwerException, CrawlerData, split_values


def get_title(html):
    text = html.xpath("string(//head/title)")
    match = re.search(r"(No\.\s*\d+)\s*([^|｜]+)", text, re.I)
    if not match:
        return "", ""
    return match[1].replace(" ", ""), match[2].strip()


def get_first_url(html, key):
    result = html.xpath('//h2[@class="heading heading-secondary"]/a/@href')
    temp_key = f"no{key}"
    for each in result:
        if temp_key in each:
            return each
    return ""


def get_second_url(html):
    result = html.xpath(
        '//a[@class="wp-block-button__link has-luminous-vivid-amber-to-luminous-vivid-orange-gradient-background has-background"]/@href'
    )
    return result[0] if result else ""


def get_cover(html):
    result = html.xpath('//video[@id="video"]')
    if result:
        cover_url = result[0].get("poster") or ""
        if cover_url.startswith("//"):
            cover_url = "https:" + cover_url
        trailer = result[0].get("src")
        return cover_url, trailer
    return "", ""


def get_outline(html):
    result = html.xpath('normalize-space(string(//div[@class="modelsamplephototop"]))')
    return result.strip()


def get_actor(html):
    result = html.xpath('//div[@class="modelwaku0"]/img/@alt')
    return result[0] if result else ""


def get_extrafanart(html):
    result = html.xpath("//div[@class='modelsample_photowaku']/img/@src")
    return result


class MywifeCrawler(BaseCrawler):
    @classmethod
    def site(cls) -> Website:
        return Website.MYWIFE

    @classmethod
    def base_url_(cls) -> str:
        return "https://mywife.cc"

    async def get_wiki_data(
        self,
        ctx: Context,
    ):
        url = "https://seesaawiki.jp/av_neme/d/%C9%F1%A5%EF%A5%A4%A5%D5"
        html_search, error = await self.async_client.get_text(url, encoding="euc-jp")
        if html_search is None:
            return False
        try:
            html = etree.fromstring(html_search, etree.HTMLParser())
            mywife_data = html.xpath("//div[@class='wiki-section-3']")
            mywife_dic = {}
            for each in mywife_data:
                number_id = each.xpath("div/h5/text()")
                if not number_id or "No." not in number_id[0]:
                    continue
                number_id = number_id[0].replace("No.", "").strip()
                href = each.xpath("div[@class='wiki-section-body-3']/a/@href")
                if not href or len(href) < 2:
                    continue
                poster, website = href[0], href[1]
                actor = each.xpath("div[@class='wiki-section-body-3']/span/a/text()")
                if not actor:
                    actor = each.xpath("div[@class='wiki-section-body-3']/a[@rel='nofollow']/text()")
                if actor:
                    actor = actor[0]
                mywife_dic[number_id] = {
                    "number": number_id,
                    "actor": actor,
                    "poster": poster,
                    "website": website,
                }
            return mywife_dic
        except Exception:
            return False

    _wiki: dict | None = None

    async def get_number_data(self, ctx: Context, number):
        async with self.lock:
            if self._wiki is None:
                self._wiki = await self.get_wiki_data(ctx) or {}
        return self._wiki.get(str(number))

    async def _scrape(self, ctx: Context) -> CrawlerData:
        number = ctx.input.number
        appoint_url = ctx.input.appoint_url

        real_url = appoint_url
        cover_url = ""
        image_cut = ""
        image_download = True
        key = re.findall(r"NO\.(\d*)", number.upper())
        key = key[0] if key else ""
        if not key:
            key = re.findall(r"\d{3,}", number)
            if key:
                key = key[0]
                if not real_url and int(key) >= 1450:
                    real_url = f"{self.base_url}/teigaku/model/no/{key}"
        if not key:
            raise CralwerException(f"番号中未识别到三位及以上数字: {number} ")
        actor = ""
        poster = ""
        req_wiki_data = False
        if not real_url:
            req_wiki_data = True
            debug_info = "请求 seesaawiki.jp 数据... "
            ctx.debug(debug_info)
            number_data = await self.get_number_data(ctx, key)
            if number_data:
                number = number_data["number"]
                actor = number_data["actor"]
                poster = number_data["poster"]
                real_url = number_data["website"]
                if "mywife.cc" not in real_url:
                    web_url = await check_url(real_url, real_url=True, client=self.async_client)
                    real_url = re.sub(r"\?.*$", "", web_url) if web_url else ""
        if not real_url:
            if not number_data:
                debug_info = "seesaawiki.jp 暂未收录该番号！当前尝试使用官网搜索查询..."
                if not self._wiki:
                    debug_info = (
                        "seesaawiki.jp 获取数据失败！无法获取真实演员名字！建议更换代理！当前尝试使用官网搜索查询..."
                    )
            else:
                debug_info = "track.bannerbridge.net 无法访问！无法快速获取官网详情页地址！建议更换代理！当前尝试使用官网搜索查询..."
            ctx.debug(debug_info)
            url_search = f"https://mywife.jp/?s={key}"
            debug_info = f"搜索页地址: {url_search} "
            ctx.debug(debug_info)
            html_content = await self._request_text(ctx, url_search, search=True)
            html_info = etree.fromstring(html_content, etree.HTMLParser())
            first_url = get_first_url(html_info, key)
            if first_url:
                debug_info = f"中间页地址: {first_url} "
                ctx.debug(debug_info)
                html_content = await self._request_text(ctx, first_url)
                html_info = etree.fromstring(html_content, etree.HTMLParser())
                real_url = get_second_url(html_info)
                if not real_url:
                    raise CralwerException(f"中间页未获取到详情页地址！ {first_url} ")
            else:
                debug_info = f"搜索页未获取到匹配数据！ {url_search} "
                ctx.debug(debug_info)
                debug_info = "尝试拼接番号地址"
                ctx.debug(debug_info)
                real_url = f"{self.base_url}/teigaku/model/no/{key}"
        if real_url:
            debug_info = f"番号地址: {real_url} "
            ctx.debug(debug_info)
            html_content = await self._request_text(ctx, real_url)
            html_info = etree.fromstring(html_content, etree.HTMLParser())
            number, title = get_title(html_info)
            if not title:
                raise CralwerException("Mywife 详情页未提供作品编号和标题")
            outline = get_outline(html_info)
            if not actor:
                actor = get_actor(html_info)
            cover_url, trailer = get_cover(html_info)
            if not poster:
                poster = cover_url.replace("topview.jpg", "thumb.jpg")
            extrafanart = get_extrafanart(html_info)
            studio = "舞ワイフ"
            release = ""
            year = ""
            runtime = ""
            score = ""
            series = ""
            director = ""
            publisher = "舞ワイフ"
            mosaic = "有码"
            if not req_wiki_data:
                debug_info = "请求 seesaawiki.jp 获取真实演员... "
                ctx.debug(debug_info)
                key = number.replace("No.", "")
                number_data = await self.get_number_data(ctx, key)
                if number_data:
                    actor = number_data["actor"]
                    poster = number_data["poster"]
            return CrawlerData(
                number=f"Mywife {number}",
                title=title,
                originaltitle=title,
                actors=split_values(actor),
                outline=outline,
                originalplot=outline,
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
