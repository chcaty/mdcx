import re

from ..config.enums import Website
from .base import BaseCrawler, Context, CralwerException, CrawlerData, split_values


def get_actor(page_data):
    actor_new_list = []
    for each in page_data["actress"]:
        actor_new_list.append(each["name"].replace(" ", ""))
    return ",".join(actor_new_list)


def get_extrafanart(page_data):
    result = []
    for each in page_data["media"]:
        result.append("https://www.prestige-av.com/api/media/" + each["path"])
    return result


def get_year(release):
    try:
        result = str(re.search(r"\d{4}", release).group())
        return result
    except Exception:
        return release


def get_tag(page_data):
    new_list = []
    for each in page_data["genre"]:
        new_list.append(each["name"])
    return ",".join(new_list)


def get_real_url(html_search, number, base_url):
    if not isinstance(html_search, dict):
        raise CralwerException("Prestige 搜索返回内容异常")
    result = html_search.get("hits", {}).get("hits", [])
    for each in result:
        productUuid = each["_source"]["productUuid"]
        deliveryItemId = each["_source"]["deliveryItemId"]
        if deliveryItemId.endswith(number.upper()):
            return base_url + "/api/product/" + productUuid
    return ""


class PrestigeCrawler(BaseCrawler):
    @classmethod
    def site(cls) -> Website:
        return Website.PRESTIGE

    @classmethod
    def base_url_(cls) -> str:
        return "https://www.prestige-av.com"

    async def _scrape(self, ctx: Context) -> CrawlerData:
        number = ctx.input.number
        appoint_url = ctx.input.appoint_url
        real_url = appoint_url.replace("goods", "api/product")
        image_cut = "right"
        image_download = True
        search_url = ""
        mosaic = ""
        poster = ""

        # search_url = https://www.prestige-av.com/api/search?isEnabledQuery=true&searchText=abw-130&isEnableAggregation=false&release=false&reservation=false&soldOut=false&from=0&aggregationTermsSize=0&size=20

        if not real_url:
            # 通过搜索获取real_url
            search_url = f"{self.base_url}/api/search?isEnabledQuery=true&searchText={number}&isEnableAggregation=false&release=false&reservation=false&soldOut=false&from=0&aggregationTermsSize=0&size=20"
            ctx.debug(f"搜索地址: {search_url} ")
            html_search, error = await self.async_client.get_json(search_url)
            if html_search is None:
                raise CralwerException(f"网络请求错误: {error} ")
            real_url = get_real_url(html_search, number, self.base_url)
            if not real_url:
                raise CralwerException("搜索结果: 未匹配到番号！")
        if real_url:
            # 'https://www.prestige-av.com/goods/2e4a2de8-7275-4803-bb07-7585fd4f2ff3'
            # 'https://www.prestige-av.com/api/product/2e4a2de8-7275-4803-bb07-7585fd4f2ff3'
            ctx.debug(f"番号地址: {real_url.replace('api/product', 'goods')} ")
            page_data, error = await self.async_client.get_json(real_url)
            if page_data is None:
                raise CralwerException(f"网络请求错误: {error} ")
            if not isinstance(page_data, dict) or not page_data.get("title"):
                raise CralwerException("Prestige 详情页未提供作品标题")
            title = page_data["title"].replace("【配信専用】", "")
            if not title:
                raise CralwerException("数据获取失败: 未获取到 title！")
            outline = page_data["body"]
            actor = get_actor(page_data)
            # https://www.prestige-av.com/api/media/goods/prestige/abw/130/pf_abw-130.jpg
            try:
                poster = self.base_url + "/api/media/" + page_data["thumbnail"]["path"]
                if "noimage" in poster:
                    poster = ""
            except Exception:
                poster = ""
            try:
                cover_url = self.base_url + "/api/media/" + page_data["packageImage"]["path"]
            except Exception:
                cover_url = ""
            try:
                release = page_data["sku"][0]["salesStartAt"][:10]
            except Exception:
                release = ""
            year = get_year(release)
            runtime = str(page_data["playTime"])
            score = ""
            try:
                series = page_data["series"]["name"]
            except Exception:
                series = ""
            tag = get_tag(page_data)
            try:
                director = page_data["directors"][0]["name"]
            except Exception:
                director = ""
            try:
                studio = page_data["maker"]["name"]
            except Exception:
                studio = ""
            try:
                publisher = page_data["label"]["name"]
            except Exception:
                publisher = ""
            extrafanart = get_extrafanart(page_data)
            try:
                trailer = self.base_url + "/api/media/" + page_data["movie"]["path"]
            except Exception:
                trailer = ""
            mosaic = "有码"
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
                external_id=real_url.replace("api/product", "goods"),
            )
        raise CralwerException("未找到匹配的详情页")
