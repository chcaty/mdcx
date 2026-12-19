"""Resolve public actor portraits for NFO files without a media server connection."""

import asyncio
import json
import re
import time
from collections import defaultdict
from collections.abc import AsyncIterator, Awaitable, Callable
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import quote, urljoin, urlsplit

import aiofiles
from parsel import Selector

from ..config.enums import EmbyAction, ReadMode
from ..config.manager import manager
from ..config.resources import resources
from ..crawlers.javdatabase import profile_for_thumb, profile_japanese_name
from ..models.log_buffer import LogBuffer
from ..models.types import CrawlersResult
from .local_portraits import EXTENSIONS, MAX_BYTES, existing_portrait, jellyfin_path, save_portrait

KRONE = "https://krone-web.jp/model/"
LIGHT = "https://lightpro.jp/talent/"


def _key(name: str) -> str:
    return "".join(name.split()).casefold()


def _aliases(name: str) -> list[str]:
    data = resources.get_actor_data(name)
    return list(dict.fromkeys(_key(x) for x in [name, data["jp"], *data["keyword"]] if x))


def _directory(url: str, text: str) -> dict[str, str]:
    page = Selector(text=text)
    portraits = {}
    if url == KRONE:
        cards, label, image = ".model_item", ".model_item_title", ".model_thumb img"
        prefix = "/wp-content/uploads/"
    else:
        cards, label, image = 'a[href*="talent/"]', ".name .main", ".photo img"
        prefix = "/img/talent/"
    for card in page.css(cards):
        name = _key(card.css(label).xpath("string(.)").get(""))
        src = urljoin(url, card.css(image + "::attr(src)").get(""))
        parsed = urlsplit(src)
        if (
            name
            and parsed.scheme == "https"
            and parsed.netloc == urlsplit(url).netloc
            and parsed.path.startswith(prefix)
            and not re.search(r"noimage|dummy|placeholder|blank", parsed.path, re.I)
        ):
            portraits[name] = src
    return portraits


def _repo() -> str:
    return str(manager.config.gfriends_github).rstrip("/").replace("github.com/", "raw.githubusercontent.com/")


async def _gfriends() -> dict[str, str]:
    root = f"{_repo()}/master"
    try:
        async with asyncio.timeout(15):
            tree, _ = await manager.computed.async_client.get_json(f"{root}/Filetree.json")
    except TimeoutError:
        tree = None
    records = {}
    if isinstance(tree, dict) and isinstance(tree.get("Content"), dict):
        for group, files in sorted(tree["Content"].items()):
            if isinstance(files, dict):
                for key, value in files.items():
                    if isinstance(value, str):
                        records.setdefault(key, f"{root}/Content/{group}/{value}")
    if not records:
        # 已有头像工具的缓存是文件名到完整 URL 的映射。只复用当前配置的仓库。
        try:
            async with aiofiles.open(resources.u("gfriends.json"), encoding="utf-8") as f:
                records = json.loads(await f.read())
        except (OSError, ValueError):
            return {}
    index = {}
    for filename, url in records.items():
        name, _, ext = filename.rpartition(".")
        if (
            name
            and ext.lower() in ("jpg", "jpeg", "png", "webp")
            and isinstance(url, str)
            and url.startswith(f"{root}/Content/")
            and url.startswith("https://")
        ):
            index.setdefault(_key(name), quote(url, safe=":/?&=%+-._~"))
    return index


def _read_cache(path: Path, prefix: str) -> tuple[dict[str, str], bool]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            index = {k: v for k, v in data.items() if isinstance(v, str) and v.startswith(prefix)}
            return index, time.time() - path.stat().st_mtime < 86400
    except (OSError, ValueError):
        pass
    return {}, False


def _save_cache(path: Path, index: dict[str, str]) -> None:
    # 只缓存公开名录，不保存影片、查询记录和媒体文件路径。
    with NamedTemporaryFile(dir=path.parent, mode="w", encoding="utf-8", delete_on_close=False) as f:
        json.dump(index, f, ensure_ascii=False)
        f.close()
        Path(f.name).replace(path)


async def _load_index(source: str) -> dict[str, str]:
    if source == "Gfriends":
        path = resources.u("nfo-gfriends.json")
        prefix = f"{_repo()}/master/Content/"
    else:
        path = resources.u(f"nfo-{urlsplit(source).hostname}.json")
        prefix = f"https://{urlsplit(source).netloc}/"
    cached, fresh = await asyncio.to_thread(_read_cache, path, prefix)
    if cached and fresh:
        return cached
    index = {}
    try:
        if source == "Gfriends":
            index = await _gfriends()
        else:
            async with asyncio.timeout(12):
                html, error = await manager.computed.async_client.get_text(source)
            if html:
                index = _directory(source, html)
            elif error and "等待页" in error:
                LogBuffer.log().write(f"\n 头像来源 {source} 返回等待页")
    except Exception as exc:
        LogBuffer.log().write(f"\n 头像来源 {source} 读取失败 ({type(exc).__name__})")
    if not index:
        LogBuffer.log().write(f"\n 头像来源 {source} 暂不可用，{'使用缓存' if cached else '无缓存'}")
        return cached
    try:
        await asyncio.to_thread(_save_cache, path, index)
    except OSError:
        LogBuffer.log().write(f"\n 头像来源 {source} 缓存写入失败")
    return index


def _local_files(folder: Path) -> dict[str, Path]:
    index = {}
    for file in folder.rglob("*"):
        if file.suffix.lower() in EXTENSIONS and not file.is_symlink() and file.is_file():
            index.setdefault(_key(file.stem), file)
    return index


def _trusted_portrait(url: str) -> bool:
    # NFO 文件可能来自外部，不能按其中的任意地址发起请求。
    return url.startswith("https://") and url.startswith(
        (
            f"{_repo()}/master/Content/",
            "https://krone-web.jp/wp-content/uploads/",
            "https://lightpro.jp/img/talent/",
            "https://www.javdatabase.com/idolimages/thumb/",
        )
    )


class ActorThumbs:
    """A scrape batch shares each directory, including failed lookups."""

    def __init__(self, cast_photos: Callable[[CrawlersResult], Awaitable[dict[str, str]]] | None = None):
        self._cast_photos = cast_photos
        self._profiles: dict[str, str] = {}
        self._profile_locks = defaultdict(asyncio.Lock)
        self._indexes: dict[str, dict[str, str]] = {}
        self._lock = asyncio.Lock()
        self._index_locks = defaultdict(asyncio.Lock)
        self._local_files: dict[str, Path] | None = None
        self._downloads = asyncio.Semaphore(4)

    async def _index(self, source: str) -> dict[str, str]:
        async with self._index_locks[source]:
            if source not in self._indexes:
                self._indexes[source] = await _load_index(source)
            return self._indexes[source]

    async def _sources(self) -> AsyncIterator[dict[str, str]]:
        yield await self._index("Gfriends")
        # 主库未命中才请求事务所目录。并行加载，始终按相同优先级选取。
        async with asyncio.TaskGroup() as group:
            agencies = [group.create_task(LogBuffer.child(self._index, site)) for site in (KRONE, LIGHT)]
        for task in agencies:
            yield task.result()

    async def resolve(self, names: list[str]) -> dict[str, str]:
        pending = {name: _aliases(name) for name in names if name and name != manager.config.actor_no_name}
        result = {}
        if not pending:
            return result
        async for index in self._sources():
            for name, aliases in list(pending.items()):
                for alias in aliases:
                    if alias in index:
                        result[name] = index[alias]
                        del pending[name]
                        break
            if not pending:
                break
        if result or pending:
            LogBuffer.log().write(f"\n NFO 演员头像 {len(result)}/{len(result) + len(pending)}")
        return result

    async def _download(self, folder: Path, name: str, url: str) -> Path | None:
        if not _trusted_portrait(url):
            return None
        try:
            async with self._downloads, asyncio.timeout(15):
                content, _ = await manager.computed.async_client.get_content(url)
            if content:
                return await asyncio.to_thread(save_portrait, folder, name, content)
        except Exception as exc:
            LogBuffer.log().write(f"\n 头像下载或校验失败 {name} ({type(exc).__name__})")
        return None

    async def _local_file(self, folder: Path, name: str, supplied: str) -> Path | None:
        found = await asyncio.to_thread(existing_portrait, folder, name)
        if found or (manager.config.main_mode == 4 and ReadMode.READ_DOWNLOAD_AGAIN not in manager.config.read_mode):
            return found
        aliases = _aliases(name)
        if EmbyAction.ACTOR_PHOTO_NET not in manager.config.emby_on:
            library = manager.config.actor_photo_folder
            if library and EmbyAction.ACTOR_PHOTO_LOCAL in manager.config.emby_on:
                async with self._lock:
                    if self._local_files is None:
                        self._local_files = await asyncio.to_thread(_local_files, Path(library))
                for key in aliases:
                    file = self._local_files.get(key)
                    if file and (await asyncio.to_thread(file.stat)).st_size <= MAX_BYTES:
                        content = await asyncio.to_thread(file.read_bytes)
                        return await asyncio.to_thread(save_portrait, folder, name, content)
            return None

        tried = set()
        if supplied:
            tried.add(supplied)
            if image := await self._download(folder, name, supplied):
                return image
        async for index in self._sources():
            for key in aliases:
                url = index.get(key)
                if url and url not in tried:
                    tried.add(url)
                    if image := await self._download(folder, name, url):
                        return image
        return None

    async def _profile(self, url: str) -> str:
        async with self._profile_locks[url]:
            if url not in self._profiles:
                try:
                    async with self._downloads, asyncio.timeout(6):
                        html, _ = await manager.computed.async_client.get_text(url)
                    self._profiles[url] = _key(profile_japanese_name(url, html)) if html else ""
                except Exception:
                    self._profiles[url] = ""
            return self._profiles[url]

    async def _supplement(self, data: CrawlersResult, missing: list[str], folder: Path, paths: dict[str, str]) -> None:
        """仅补缺失的头像，按资料页日文姓名匹配，严禁依赖演员排列顺序。"""
        if not self._cast_photos:
            return
        config = manager.config
        if data.query_cast_photos is not None:
            for name in missing:
                homepage = await asyncio.to_thread(resources.actor_profile, name)
                match = re.fullmatch(r"https://www\.javdatabase\.com/idols/([a-z0-9-]+)/?", homepage)
                if not match:
                    continue
                url = f"https://www.javdatabase.com/idolimages/thumb/{match[1]}.webp"
                if profile_for_thumb(url) and (path := await self._download(folder, name, url)):
                    paths[name] = jellyfin_path(path, config.nfo_actor_local_root, config.nfo_actor_jellyfin_root)
                    LogBuffer.log().write(f"\n 已按映射表主页补齐演员头像 {name}")
        aliases = {name: _aliases(name) for name in missing if name not in paths}
        if not aliases:
            return
        candidates = await self._cast_photos(data)
        # 防止合集触发无界的资料页请求。
        profiles = {profile: url for url in candidates.values() if (profile := profile_for_thumb(url))}
        if not profiles or len(profiles) > 8:
            return
        async with asyncio.TaskGroup() as group:
            jobs = {
                url: group.create_task(LogBuffer.child(self._profile, profile)) for profile, url in profiles.items()
            }
        matched = defaultdict(list)
        for url, job in jobs.items():
            names = [name for name, keys in aliases.items() if job.result() in keys]
            if len(names) == 1:
                matched[names[0]].append(url)
        for name, urls in matched.items():
            if len(urls) == 1 and (path := await self._download(folder, name, urls[0])):
                paths[name] = jellyfin_path(path, config.nfo_actor_local_root, config.nfo_actor_jellyfin_root)
                LogBuffer.log().write(f"\n JAVDatabase 日文名核对通过，已补齐头像 {name}")

    async def local(
        self,
        names: list[str],
        supplied: dict[str, str],
        output_dir: Path,
        *,
        source_dir: Path | None = None,
        movie: CrawlersResult | None = None,
    ) -> dict[str, str]:
        config = manager.config
        folder = output_dir / ".actors"

        async def prepare(name: str) -> str | None:
            try:
                path = await self._local_file(folder, name, supplied.get(name, ""))
                if (
                    not path
                    and source_dir
                    and source_dir != output_dir
                    and config.main_mode != 4
                    and (EmbyAction.ACTOR_PHOTO_NET in config.emby_on or EmbyAction.ACTOR_PHOTO_LOCAL in config.emby_on)
                ):
                    # 整理到另一目录时，按演员名补用源目录已校验头像，绝不跟随 NFO 中的任意路径。
                    old = await asyncio.to_thread(existing_portrait, source_dir / ".actors", name)
                    if old:
                        path = await asyncio.to_thread(
                            save_portrait, folder, name, await asyncio.to_thread(old.read_bytes)
                        )
                        LogBuffer.log().write(f"\n 已从源目录恢复演员头像 {name}")
                if path:
                    return jellyfin_path(path, config.nfo_actor_local_root, config.nfo_actor_jellyfin_root)
                elif (
                    config.main_mode == 4
                    and ReadMode.READ_DOWNLOAD_AGAIN not in config.read_mode
                    and supplied.get(name)
                ):
                    # 只读更新不发起网络请求，保留已填写的头像。
                    return supplied[name]
            except Exception as exc:
                LogBuffer.log().write(f"\n 无法保存或映射演员头像 {name} ({exc})")
            return None

        async with asyncio.TaskGroup() as group:
            jobs = {
                name: group.create_task(LogBuffer.child(prepare, name))
                for name in dict.fromkeys(names)
                if name and name != config.actor_no_name
            }
        paths = {name: path for name, task in jobs.items() if (path := task.result())}
        missing = [name for name in jobs if name not in paths]
        if missing and movie and config.main_mode != 4 and EmbyAction.ACTOR_PHOTO_NET in config.emby_on:
            try:
                async with asyncio.timeout(12):
                    await self._supplement(movie, missing, folder, paths)
            except Exception as exc:
                LogBuffer.log().write(f"\n 头像备用来源暂不可用 ({type(exc).__name__})")
        for name in missing:
            if name not in paths:
                LogBuffer.log().write(f"\n 缺少本地演员头像 {name}")
        return {name: paths[name] for name in jobs if name in paths}
