import os.path
import re
from difflib import SequenceMatcher
from urllib.parse import urlencode, urlsplit

import oshash

from ..base.number import remove_escape_string
from ..config.enums import Switch, Website
from ..config.manager import manager
from ..number import long_name
from .base import BaseCrawler, Context, CralwerException, CrawlerData


def similarity(a, b):
    return SequenceMatcher(None, a, b).ratio()


def read_data(data: dict, endpoint: str) -> CrawlerData:
    title = data.get("title")
    if not title:
        raise CralwerException("ThePornDB 详情缺少标题")
    outline = (data.get("description") or "").replace("＜p＞", "").replace("＜/p＞", "")
    release = data.get("date") or ""
    site = data.get("site") or {}
    series = site.get("name") or ""
    studio = (site.get("network") or {}).get("name")
    try:
        runtime = str(int(data.get("duration")) // 60)
    except (ValueError, TypeError):
        runtime = ""
    actors, all_actors = [], []
    for person in data.get("performers") or []:
        if name := person.get("name"):
            all_actors.append(name)
            extras = (person.get("parent") or {}).get("extras") or {}
            if extras.get("gender") != "Male":
                actors.append(name)
    director = (data.get("director") or {}).get("name")
    return CrawlerData(
        number=get_number(series, release, title),
        title=title,
        originaltitle=title,
        actors=actors,
        all_actors=all_actors,
        outline=outline,
        originalplot=outline,
        tags=[tag["name"] for tag in data.get("tags") or [] if tag.get("name")],
        release=release,
        year=get_year(release),
        runtime=runtime,
        series=series,
        directors=[director] if director else [],
        studio=studio,
        publisher=studio,
        thumb=(data.get("background") or {}).get("large") or data.get("image"),
        poster=(data.get("posters") or {}).get("large") or data.get("poster"),
        trailer=data.get("trailer"),
        image_download=False,
        mosaic="无码",
        external_id=f"{endpoint}/{data['slug']}" if data.get("slug") else "",
    )


def get_real_url(
    endpoint,
    res_search,
    file_path,
    series_ex,
    date,
):
    search_data = res_search.get("data")
    file_name = os.path.split(file_path)[1].lower()
    new_file_name = re.findall(r"[\.-_]\d{2}\.\d{2}\.\d{2}(.+)", file_name)
    new_file_name = new_file_name[0] if new_file_name else file_name
    actor_number = len(new_file_name.replace(".and.", "&").split("&"))
    temp_file_path_space = re.sub(r"[\W_]", " ", file_path.lower()).replace("  ", " ").replace("  ", " ")
    temp_file_path_nospace = temp_file_path_space.replace(" ", "")
    try:
        if search_data:
            res_date_list = []
            res_title_list = []
            res_actor_list = []
            for each in search_data:
                res_id_url = f"{endpoint}/{each['slug']}"
                try:
                    res_series = each["site"]["short_name"]
                except Exception:
                    res_series = ""
                try:
                    res_url = each["site"]["url"].replace("-", "")
                except Exception:
                    res_url = ""
                res_date = each["date"]
                res_title_space = re.sub(r"[\W_]", " ", each["title"].lower())
                res_title_nospace = res_title_space.replace(" ", "")
                actor_list_space = []
                actor_list_nospace = []
                for a in each["performers"]:
                    ac = re.sub(r"[\W_]", " ", a["name"].lower())
                    actor_list_space.append(ac)
                    actor_list_nospace.append(ac.replace(" ", ""))
                res_actor_title_space = (" ".join(actor_list_space) + " " + res_title_space).replace("  ", " ")

                # 有系列时
                if series_ex:
                    # 系列相同时，先判断日期，再判断标题，再判断演员（系列有时会缩写，比如 BellesaFilms.19.10.11；日期有时会错误，比如 Throated.17.01.17）
                    if series_ex == res_series or series_ex in res_url:
                        if date and res_date == date:
                            res_date_list.append([res_id_url, res_actor_title_space])
                        elif res_title_nospace in temp_file_path_nospace:
                            res_title_list.append([res_id_url, res_actor_title_space])
                        elif actor_list_nospace and len(actor_list_nospace) >= actor_number:
                            for a in actor_list_nospace:
                                if a not in temp_file_path_nospace:
                                    break
                            else:
                                res_actor_list.append([res_id_url, res_actor_title_space])
                    else:
                        # 系列不同时，当日期和标题同时命中，则视为系列错误（比如 AdultTime.20.02.14.Angela.White.And.Courtney.Trouble.Love.Lust.Respect）
                        if date and res_date == date and res_title_nospace in temp_file_path_nospace:
                            res_title_list.append([res_id_url, res_actor_title_space])

                # 没有系列时，只判断标题
                else:
                    res_title_list.append([res_id_url, res_actor_title_space])

            for matches in (res_date_list, res_title_list, res_actor_list):
                if matches:
                    return max(matches, key=lambda item: similarity(item[1], temp_file_path_space))[0]
    except (TypeError, KeyError, AttributeError) as exc:
        raise CralwerException("ThePornDB 搜索数据格式异常") from exc
    return ""


def get_search_keyword(file_path):
    file_path = remove_escape_string(file_path)
    file_name = os.path.basename(file_path.replace("\\", "/")).replace(",", ".")
    file_name = os.path.splitext(file_name)[0]

    temp_number = re.findall(r"(([A-Z0-9-\.]{2,})[-_\. ]{1}2?0?(\d{2}[-\.]\d{2}[-\.]\d{2}))", file_path)
    keyword_list = []
    series_ex = ""
    date = ""
    if temp_number:
        full_number, series_ex, date = temp_number[0]
        series_ex = long_name(series_ex.lower().replace("-", "").replace(".", ""))
        date = "20" + date.replace(".", "-")
        keyword_list.append(series_ex + " " + date)  # 系列 + 发行时间
        temp_title = re.sub(r"[-_&\.]", " ", file_name.replace(full_number, "")).strip()
        temp_title_list = []
        [temp_title_list.append(i) for i in temp_title.split(" ") if i and i != series_ex]
        keyword_list.append(series_ex + " " + " ".join(temp_title_list[:2]))  # 系列 + 标题（去掉日期）
    else:
        keyword_list.append(" ".join(file_name.split(".")[:2]).replace("-", " "))
    return keyword_list, series_ex, date


def get_number(series, release, title):
    try:
        if series and release:
            return series.replace(" ", "") + "." + re.findall(r"\d{2}-\d{2}-\d{2}", release)[0].replace("-", ".")
    except Exception:
        pass
    return title


def get_year(release):
    try:
        return re.findall(r"\d{4}", release)[0]
    except Exception:
        return ""


class ThePornDBCrawler(BaseCrawler):
    @classmethod
    def site(cls) -> Website:
        return Website.THEPORNDB

    @classmethod
    def base_url_(cls) -> str:
        return "https://api.theporndb.net"

    async def _request(self, ctx: Context, url: str, *, search: bool = False):
        if search:
            ctx.debug_info.search_urls = [*(ctx.debug_info.search_urls or []), url]
        else:
            ctx.debug_info.detail_urls = [url]
        headers = {"Authorization": f"Bearer {manager.config.theporndb_api_token}", "Accept": "application/json"}
        result, error = await self.async_client.get_json(url, headers=headers)
        if result is None:
            if "HTTP 401" in str(error):
                raise CralwerException("请检查 ThePornDB API Token 是否正确")
            if "HTTP 404" in str(error):
                return {}
            raise CralwerException(f"ThePornDB 请求失败 {error}")
        return result

    async def _scrape(self, ctx: Context) -> CrawlerData:
        if not manager.config.theporndb_api_token:
            raise CralwerException("请添加 ThePornDB API Token 后刮削")
        if ctx.input.appoint_url:
            # 只取指定链接的资源路径，授权头仅发送给配置的 API。
            path = urlsplit(ctx.input.appoint_url).path.strip("/")
            if not re.fullmatch(r"(scenes|movies)/[^/]+", path):
                raise CralwerException("ThePornDB 链接必须指向 scenes 或 movies 详情")
            url = f"{self.base_url}/{path}"
            response = await self._request(ctx, url)
            return read_data(response.get("data") or {}, url.rsplit("/", 1)[0])

        file_path = str(ctx.input.file_path or f"{ctx.input.number}.mp4")
        file_hash = None
        if ctx.input.file_path and Switch.THEPORNDB_NO_HASH not in manager.config.switch_on:
            try:
                file_hash = oshash.oshash(file_path)
            except (OSError, ValueError) as exc:
                ctx.debug(f"无法计算文件哈希，改用文件名搜索 {exc}")
        keywords, series, date = get_search_keyword(file_path)
        for category, param in (("scenes", "parse"), ("movies", "q")):
            endpoint = f"{self.base_url}/{category}"
            if file_hash:
                response = await self._request(ctx, f"{endpoint}/hash/{file_hash}", search=True)
                if data := response.get("data"):
                    return read_data(data, endpoint)
            for keyword in keywords:
                query = urlencode({param: keyword, "per_page": 100})
                response = await self._request(ctx, f"{endpoint}?{query}", search=True)
                if url := get_real_url(endpoint, response, file_path, series, date):
                    detail = await self._request(ctx, url)
                    if data := detail.get("data"):
                        return read_data(data, endpoint)
        raise CralwerException("ThePornDB 未找到匹配的场景或影片")
