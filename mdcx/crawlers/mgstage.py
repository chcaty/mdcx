import re

from lxml import etree

from ..config.enums import Website
from .base import BaseCrawler, Context, CralwerException, CrawlerData, split_values


def getTitle(html):
    try:
        result = str(html.xpath('//*[@id="center_column"]/div[1]/h1/text()')).strip(" ['']")
        return result.replace("/", ",")
    except Exception:
        return ""


def getActor(html):
    result = (
        str(html.xpath('//th[contains(text(),"出演")]/../td/a/text()'))
        .replace("\\n", "")
        .strip(" ['']")
        .replace("/", ",")
        .replace("'", "")
        .replace(" ", "")
    )
    if not result:
        result = (
            str(html.xpath('//th[contains(text(),"出演")]/../td/text()'))
            .replace("\\n", "")
            .strip(" ['']")
            .replace("/", ",")
            .replace("'", "")
            .replace(" ", "")
        )
    return result


def getStudio(html):
    result1 = str(html.xpath('//th[contains(text(),"メーカー：")]/../td/a/text()')).strip(" ['']")
    result2 = str(html.xpath('//th[contains(text(),"メーカー：")]/../td/text()')).strip(" ['']")
    return str(result1 + result2).replace("'", "").replace(" ", "").replace("\\n", "")


def getPublisher(html):
    result1 = str(html.xpath('//th[contains(text(),"レーベル：")]/../td/a/text()')).strip(" ['']")
    result2 = str(html.xpath('//th[contains(text(),"レーベル：")]/../td/text()')).strip(" ['']")
    return str(result1 + result2).replace("'", "").replace(" ", "").replace("\\n", "")


def getRuntime(html):
    result1 = str(html.xpath('//th[contains(text(),"収録時間：")]/../td/a/text()')).strip(" ['']")
    result2 = str(html.xpath('//th[contains(text(),"収録時間：")]/../td/text()')).strip(" ['']")
    return str(result1 + result2).rstrip("min").replace("'", "").replace(" ", "").replace("\\n", "")


def getSeries(html):
    result1 = str(html.xpath('//th[contains(text(),"シリーズ：")]/../td/a/text()')).strip(" ['']")
    result2 = str(html.xpath('//th[contains(text(),"シリーズ：")]/../td/text()')).strip(" ['']")
    return str(result1 + result2).replace("'", "").replace(" ", "").replace("\\n", "")


def getNum(html):
    result1 = str(html.xpath('//th[contains(text(),"品番：")]/../td/a/text()')).strip(" ['']")
    result2 = str(html.xpath('//th[contains(text(),"品番：")]/../td/text()')).strip(" ['']")
    return str(result1 + result2).replace("'", "").replace(" ", "").replace("\\n", "")


def getYear(getRelease):
    try:
        result = str(re.search(r"\d{4}", getRelease).group())
        return result
    except Exception:
        return getRelease


def getRelease(html):
    result1 = str(html.xpath('//th[contains(text(),"配信開始日：")]/../td/a/text()')).strip(" ['']")
    result2 = str(html.xpath('//th[contains(text(),"配信開始日：")]/../td/text()')).strip(" ['']")
    return str(result1 + result2).replace("'", "").replace(" ", "").replace("\\n", "")


def getTag(html):
    result1 = str(html.xpath('//th[contains(text(),"ジャンル：")]/../td/a/text()')).strip(" ['']")
    result2 = str(html.xpath('//th[contains(text(),"ジャンル：")]/../td/text()')).strip(" ['']")
    return str(result1 + result2).replace("'", "").replace(" ", "").replace("\\n", "")


def getCoverSmall(cover_url):
    result = cover_url.replace("/pb_", "/pf_")
    return result


def getCover(html):
    result = str(html.xpath('//a[@id="EnlargeImage"]/@href')).strip(" ['']")
    return result


def getExtraFanart(html):
    extrafanart_list = html.xpath("//dl[@id='sample-photo']/dd/ul/li/a[@class='sample_image']/@href")
    return extrafanart_list


def getOutline(html):
    result = str(html.xpath('//*[@id="introduction"]/dd/p[1]/text()')).strip(" ['']")
    if not result:
        temp = html.xpath('//*[@id="introduction"]/dd')
        result = temp[0].xpath("string(.)").replace(" ", "").strip() if temp else ""
    return result


def getScore(html):
    result = html.xpath('//td[@class="review"]/span/@class')
    if result:
        result = f"{int(result[0].replace('star_', '')[:2]) / 10:.1f}"
    return str(result)


class MgstageCrawler(BaseCrawler):
    @classmethod
    def site(cls) -> Website:
        return Website.MGSTAGE

    @classmethod
    def base_url_(cls) -> str:
        return "https://www.mgstage.com"

    async def get_trailer(self, ctx: Context, html):
        trailer = ""
        play_url = html.xpath("//a[@class='review-btn']/@href")
        if play_url:
            play_url = play_url[0].replace("/mypage/review.php", "/sampleplayer/sampleRespons.php")
            htmlcode, error = await self.async_client.get_json(play_url, cookies={"adc": "1"})
            if htmlcode is not None:
                url_str = htmlcode.get("url")
                if url_str:
                    url_temp = re.search(r"(https.+)ism/request", str(url_str))
                    if url_temp:
                        trailer = url_temp.group(1) + "mp4"
        return trailer

    async def _scrape(self, ctx: Context) -> CrawlerData:
        number = ctx.input.number
        appoint_url = ctx.input.appoint_url
        short_number = ctx.input.short_number
        real_url = appoint_url
        title = ""
        cover_url = ""
        poster_url = ""
        image_download = True
        image_cut = "right"

        if not real_url:
            number = number.upper()
            short_number = short_number.upper()
            real_url_list = [f"{self.base_url}/product/product_detail/{number}/"]
            if short_number and short_number != number:
                real_url_list.append(f"{self.base_url}/product/product_detail/{short_number}/")
        else:
            real_url_list = [real_url]
        for real_url in real_url_list:
            debug_info = f"番号地址: {real_url} "
            ctx.debug(debug_info)
            htmlcode = await self._request_text(ctx, real_url, cookies={"adc": "1"})
            if not htmlcode.strip():
                raise CralwerException("返回为空，请更换代理")
            htmlcode = etree.fromstring(htmlcode, etree.HTMLParser())
            actor = getActor(htmlcode).replace(" ", "").strip(",")
            title = getTitle(htmlcode).replace("\\n", "").replace("        ", "").strip(",").strip()  # 获取标题
            if title:
                break
            else:
                debug_info = "数据获取失败: 未获取到title！"
                ctx.debug(debug_info)
        else:
            raise CralwerException(debug_info)
        cover_url = getCover(htmlcode)  # 获取cover
        poster_url = getCoverSmall(cover_url)  # 获取cover
        outline = getOutline(htmlcode).replace("\n", "").strip(",")
        release = getRelease(htmlcode).strip(",").replace("/", "-")
        tag = getTag(htmlcode).strip(",")
        year = getYear(release).strip(",")
        runtime = getRuntime(htmlcode).strip(",")
        score = getScore(htmlcode).strip(",")
        series = getSeries(htmlcode).strip(",")
        studio = getStudio(htmlcode).strip(",")
        publisher = getPublisher(htmlcode).strip(",")
        extrafanart = getExtraFanart(htmlcode)
        trailer = await self.get_trailer(ctx, htmlcode)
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
            studio=studio,
            publisher=publisher,
            external_id=real_url,
            thumb=cover_url,
            poster=poster_url,
            extrafanart=extrafanart,
            trailer=trailer,
            image_download=image_download,
            image_cut=image_cut,
            mosaic="有码",
        )
