"""单文件用例。具体的网络、文件、界面和配置存储由外层装配。"""

import asyncio
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import ExitStack
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple, Protocol

from ..config.enums import DownloadableFile, ReadMode, Switch
from ..models.enums import FileMode
from ..models.log_buffer import LogBuffer
from ..models.types import CrawlersResult, FileInfo, OtherInfo

if TYPE_CHECKING:
    from ..config.models import Config

type Result = tuple[CrawlersResult | None, OtherInfo | None]
type Covers = AsyncIterator[tuple[str, str]]


class OutputPaths(NamedTuple):
    """保留原有解包顺序，调用端通过字段名取路径。"""

    folder: Path
    video: Path
    nfo: Path
    named_poster: Path
    named_thumb: Path
    named_fanart: Path
    stem: str
    poster: Path
    thumb: Path
    fanart: Path


@dataclass(frozen=True, slots=True)
class FilePolicy:
    read_local: bool
    allow_crawl: bool
    read_only: bool
    rewrite_local: bool
    redownload: bool
    write_new: bool
    sort_only: bool
    clean_after_sort: bool
    min_size: float

    @classmethod
    def from_config(cls, config: "Config") -> "FilePolicy":
        read = config.main_mode == 4
        sort = config.main_mode == 2
        clean = sort and Switch.SORT_DEL in config.switch_on
        options = config.read_mode
        return cls(
            read_local=read,
            allow_crawl=not read or ReadMode.NO_NFO_SCRAPE in options,
            read_only=read and ReadMode.HAS_NFO_UPDATE not in options,
            rewrite_local=ReadMode.READ_UPDATE_NFO in options,
            redownload=ReadMode.READ_DOWNLOAD_AGAIN in options,
            write_new=not clean and DownloadableFile.NFO in config.download_files,
            sort_only=sort,
            clean_after_sort=clean,
            min_size=float(config.file_size),
        )


@dataclass(slots=True)
class Movie:
    file: FileInfo
    data: CrawlersResult
    number: str
    update_nfo: bool
    download: bool
    covers: Covers | None = None


@dataclass(slots=True)
class Output:
    paths: OutputPaths
    other: OtherInfo
    source_path: Path
    media_root: Path
    success_root: Path


class Metadata(Protocol):
    async def fetch(self, file: FileInfo, mode: FileMode, update: bool) -> Movie | None: ...
    async def prepare(self, movie: Movie, started: float) -> None: ...
    def display_local(self, file: FileInfo, data: CrawlersResult, started: float) -> None: ...


class Sidecars(Protocol):
    async def read(self, file: FileInfo) -> Result: ...
    async def portraits(self, movie: Movie, out: Output) -> dict[str, str]: ...
    async def write(self, movie: Movie, out: Output, photos: dict[str, str] | None) -> bool: ...


class Storage(Protocol):
    async def prepare(self, movie: Movie, lifetime: ExitStack) -> Output | None: ...
    async def reconcile(self, movie: Movie, out: Output) -> tuple[bool, bool]: ...
    async def move(self, movie: Movie, out: Output, *, sort_only: bool) -> bool: ...
    async def record(self, source: Path, target: Path) -> None: ...
    async def finish(self, movie: Movie, out: Output) -> None: ...


@dataclass(slots=True)
class FilePipeline:
    policy: FilePolicy
    check: Callable[[Path, float], Awaitable[bool]]
    metadata: Metadata
    storage: Storage
    nfo: Sidecars
    artwork: Callable[[Movie, Output, bool], Awaitable[bool]]

    async def run(self, file: FileInfo, mode: FileMode) -> Result:
        started = time.time()
        policy = self.policy
        if not await self.check(file.file_path, policy.min_size):
            return None, None

        data, old = await self.nfo.read(file) if policy.read_local else (None, None)
        if data is not None:
            if policy.read_only:
                self.metadata.display_local(file, data, started)
                await self.storage.record(file.file_path, file.file_path)
                return data, old
            movie = Movie(file, data, data.number, policy.rewrite_local, policy.redownload)
        elif policy.allow_crawl:
            movie = await self.metadata.fetch(file, mode, policy.write_new)
            if movie is None:
                return None, None
        else:
            return None, None

        await self.metadata.prepare(movie, started)
        with ExitStack() as lifetime:
            out = await self.storage.prepare(movie, lifetime)
            if out is None:
                return None, None
            if not policy.sort_only and not await self._assets_and_nfo(movie, out):
                return None, None
            if not await self.storage.move(movie, out, sort_only=policy.sort_only):
                return None, None
            if policy.clean_after_sort:
                await self.storage.reconcile(movie, out)
            await self.storage.record(out.source_path, out.paths.video)
            if not policy.sort_only:
                await self.storage.finish(movie, out)
            return movie.data, out.other

    async def _assets_and_nfo(self, movie: Movie, out: Output) -> bool:
        images, shared_folder = await self.storage.reconcile(movie, out)
        async with asyncio.TaskGroup() as group:
            portraits = None
            if movie.update_nfo:
                portraits = group.create_task(LogBuffer.child(self.nfo.portraits, movie, out))
            if images and movie.download and not await self.artwork(movie, out, shared_folder):
                if portraits:
                    portraits.cancel()
                return False
        return await self.nfo.write(movie, out, portraits.result() if portraits else None)
