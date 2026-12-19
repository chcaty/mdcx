"""Resolve public actor portraits for NFO files without a media server connection."""

import asyncio
import re
from collections import defaultdict
from collections.abc import AsyncIterator, Awaitable, Callable
from pathlib import Path

from ..config.enums import EmbyAction, ReadMode
from ..config.manager import manager
from ..config.resources import resources
from ..crawlers.javdatabase import profile_for_thumb, profile_japanese_name
from ..models.log_buffer import LogBuffer
from ..models.types import CrawlersResult
from .local_portraits import EXTENSIONS, MAX_BYTES, existing_portrait, jellyfin_path, save_portrait
from .portrait_sources import KRONE, LIGHT, PortraitSources, _key


def _local_files(folder: Path) -> dict[str, Path]:
    index = {}
    for file in folder.rglob("*"):
        if file.suffix.lower() in EXTENSIONS and not file.is_symlink() and file.is_file():
            index.setdefault(_key(file.stem), file)
    return index


class ActorThumbs:
    """A scrape batch shares each directory, including failed lookups."""

    def __init__(
        self,
        cast_photos: Callable[[CrawlersResult], Awaitable[dict[str, str]]] | None = None,
        *,
        sources: PortraitSources | None = None,
    ):
        self.sources = (
            sources
            if sources is not None
            else PortraitSources(manager.config, resources, manager.computed.async_client)
        )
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
                self._indexes[source] = await self.sources.load_index(source)
            return self._indexes[source]

    async def _sources(self) -> AsyncIterator[dict[str, str]]:
        yield await self._index("Gfriends")
        # 主库未命中才请求事务所目录。并行加载，始终按相同优先级选取。
        async with asyncio.TaskGroup() as group:
            agencies = [group.create_task(LogBuffer.child(self._index, site)) for site in (KRONE, LIGHT)]
        for task in agencies:
            yield task.result()

    async def resolve(self, names: list[str]) -> dict[str, str]:
        pending = {
            name: self.sources.aliases(name) for name in names if name and name != self.sources.config.actor_no_name
        }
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
        if not self.sources.trusted_portrait(url):
            return None
        try:
            async with self._downloads, asyncio.timeout(15):
                content, _ = await self.sources.client.get_content(url)
            if content:
                return await asyncio.to_thread(save_portrait, folder, name, content)
        except Exception as exc:
            LogBuffer.log().write(f"\n 头像下载或校验失败 {name} ({type(exc).__name__})")
        return None

    async def _local_file(self, folder: Path, name: str, supplied: str) -> Path | None:
        found = await asyncio.to_thread(existing_portrait, folder, name)
        if found or (
            self.sources.config.main_mode == 4 and ReadMode.READ_DOWNLOAD_AGAIN not in self.sources.config.read_mode
        ):
            return found
        aliases = self.sources.aliases(name)
        if EmbyAction.ACTOR_PHOTO_NET not in self.sources.config.emby_on:
            library = self.sources.config.actor_photo_folder
            if library and EmbyAction.ACTOR_PHOTO_LOCAL in self.sources.config.emby_on:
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
                        html, _ = await self.sources.client.get_text(url)
                    self._profiles[url] = _key(profile_japanese_name(url, html)) if html else ""
                except Exception:
                    self._profiles[url] = ""
            return self._profiles[url]

    async def _supplement(self, data: CrawlersResult, missing: list[str], folder: Path, paths: dict[str, str]) -> None:
        """仅补缺失的头像，按资料页日文姓名匹配，严禁依赖演员排列顺序。"""
        if not self._cast_photos:
            return
        config = self.sources.config
        if data.query_cast_photos is not None:
            for name in missing:
                homepage = await asyncio.to_thread(self.sources.resources.actor_profile, name)
                match = re.fullmatch(r"https://www\.javdatabase\.com/idols/([a-z0-9-]+)/?", homepage)
                if not match:
                    continue
                url = f"https://www.javdatabase.com/idolimages/thumb/{match[1]}.webp"
                if profile_for_thumb(url) and (path := await self._download(folder, name, url)):
                    paths[name] = jellyfin_path(path, config.nfo_actor_local_root, config.nfo_actor_jellyfin_root)
                    LogBuffer.log().write(f"\n 已按映射表主页补齐演员头像 {name}")
        aliases = {name: self.sources.aliases(name) for name in missing if name not in paths}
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
        config = self.sources.config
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
