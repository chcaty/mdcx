import re
from urllib.parse import urljoin

from lxml import etree

from ..config.enums import Website
from .base import BaseCrawler, Context, CralwerException, CrawlerData, split_values


def getTitle(response):
    return str(re.findall(r"<h3>(.+) <small>", response)).strip(" ['']")


def getActor(response):
    if re.search(r'<a href="/star/\S+">(\S+)</a> &nbsp;', response):
        return str(re.findall(r'<a href="/star/\S+">(\S+)</a> &nbsp;', response)).strip(" [',']").replace("'", "")
    elif re.search(r'<a href="/heyzo_star/\S+">(\S+)</a> &nbsp;', response):
        return str(re.findall(r'<a href="/heyzo_star/\S+">(\S+)</a> &nbsp;', response)).strip(" [',']").replace("'", "")
    else:
        return str(re.findall(r"<b>出演者</b>: ([^<]+) &nbsp; <br>", response)).strip(" [',']").replace("'", "")


def getStudio(html):
    result = str(html.xpath('//div[@class="col-md-9"]/a[contains(@href,"/company/")]/text()')).strip(" ['']")
    return result


def getRuntime(response):
    return str(re.findall(r"<b>収録時間</b>: (\d+) \S+<br>", response)).strip(" ['']")


def getSeries(html):
    result = str(html.xpath('//div[@class="col-md-9"]/a[contains(@href,"/series/")]/text()')).strip(" ['']")
    return result


def getNum(response, number):
    result = re.findall(r"<b>品番</b>: (\S+)<br>", response)
    return result[0].strip().upper() if result else number


def getScore(response):
    if re.search(r'<b>平均評価</b>: <img data-original="/img/(\d+).gif" />', response):
        score = re.findall(r'<b>平均評価</b>: <img data-original="/img/(\d+).gif" />', response)[0]
        return str(float(score) / 10.0)
    else:
        return str(re.findall(r"<b>平均評価</b>: ([^<]+)<br>", response)).strip(" [',']").replace("'", "")


def getYear(release):
    try:
        result = str(re.search(r"\d{4}", release).group())
        return result
    except Exception:
        return release


def getRelease(response):
    return str(re.findall(r"<b>配信開始日</b>: (\d+-\d+-\d+)<br>", response)).strip(" ['']").replace("0000-00-00", "")


def getCover(detail_page):
    cover_url = str(
        detail_page.xpath(
            "/html/body/div[@class='row'][2]/div[@class='col-md-3']/div[@class='col-xs-12 col-md-12'][1]/p/a/img[@class='img-responsive']/@src"
        )
    ).strip(" ['']")
    if cover_url == "":
        cover_url = str(detail_page.xpath("//*[@id='vjs_sample_player']/@poster")).strip(" ['']")
    return cover_url


def getExtraFanart(htmlcode):
    extrafanart_list = htmlcode.xpath(
        "/html/body/div[@class='row'][2]/div[@class='col-md-3']/div[@class='col-xs-12 col-md-12']/p/a/img[@class='img-responsive']/@src"
    )
    return extrafanart_list


def getCoverSmall(detail_page):
    return detail_page.xpath('string(//img[@class="img-responsive"]/@src)')


def getTag(response):  # 获取演员
    return re.findall(r'<a href="/genre/\S+">(\S+)</a>', response)


def getOutline(detail_page):
    # 修复路径，避免简介含有垃圾信息 "*根据分发方式，内容可能会有所不同"
    return detail_page.xpath("string(/html/body/div[2]/div[1]/div[1]/div[2]/div[3]/div/text())")


class Jav321Crawler(BaseCrawler):
    @classmethod
    def site(cls) -> Website:
        return Website.JAV321

    @classmethod
    def base_url_(cls) -> str:
        return "https://www.jav321.com"

    async def _scrape(self, ctx: Context) -> CrawlerData:
        number = ctx.input.number
        appoint_url = ctx.input.appoint_url
        title = ""
        cover_url = ""
        poster_url = ""
        image_download = False
        image_cut = "right"
        mosaic = "有码"

        if appoint_url:
            response = await self._request_text(ctx, appoint_url)
        else:
            result_url = self.base_url + "/search"
            ctx.debug_info.search_urls = [result_url]
            response, error = await self.async_client.post_text(result_url, data={"sn": number})
            if response is None:
                raise CralwerException(f"网络请求错误: {error}")
        if "AVが見つかりませんでした" in response:
            raise CralwerException("搜索结果: 未匹配到番号！")
        detail_page = etree.fromstring(response, etree.HTMLParser())
        href = detail_page.xpath('string(//a[contains(text(),"简体中文")]/@href)')
        website = appoint_url or (urljoin(self.base_url, href) if href else "")
        if website:
            ctx.debug(f"番号地址: {website} ")
        actor = getActor(response)
        title = getTitle(response).strip()  # 获取标题
        if not title:
            raise CralwerException("数据获取失败: 未获取到标题！")
        cover_url = getCover(detail_page)  # 获取cover
        poster_url = getCoverSmall(detail_page)
        if not cover_url:
            cover_url = poster_url
        release = getRelease(response)
        year = getYear(release)
        runtime = getRuntime(response)
        number = getNum(response, number)
        outline = getOutline(detail_page)
        tag = getTag(response)
        score = getScore(response)
        studio = getStudio(detail_page)
        series = getSeries(detail_page)
        extrafanart = getExtraFanart(detail_page)
        # 判断无码
        uncensorted_list = [
            "一本道",
            "HEYZO",
            "サムライポルノ",
            "キャットウォーク",
            "サイクロン",
            "ルチャリブレ",
            "スーパーモデルメディア",
            "スタジオテリヤキ",
            "レッドホットコレクション",
            "スカイハイエンターテインメント",
            "小天狗",
            "オリエンタルドリーム",
            "Climax Zipang",
            "CATCHEYE",
            "ファイブスター",
            "アジアンアイズ",
            "ゴリラ",
            "ラフォーレ ガール",
            "MIKADO",
            "ムゲンエンターテインメント",
            "ツバキハウス",
            "ザーメン二郎",
            "トラトラトラ",
            "メルシーボークー",
            "神風",
            "Queen 8",
            "SASUKE",
            "ファンタドリーム",
            "マツエンターテインメント",
            "ピンクパンチャー",
            "ワンピース",
            "ゴールデンドラゴン",
            "Tokyo Hot",
            "Caribbean",
        ]
        for each in uncensorted_list:
            if each == studio:
                mosaic = "无码"
                break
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
            publisher=studio,
            external_id=website,
            thumb=cover_url,
            poster=poster_url,
            extrafanart=extrafanart,
            image_download=image_download,
            image_cut=image_cut,
            mosaic=mosaic,
        )
