"""在应用入口装配刮削流程及生产依赖。"""

import time
import traceback
from collections.abc import Callable
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Protocol

from . import signals
from .base.history import ScrapeHistory
from .base.media_scan import MediaScanner
from .base.path_claims import PathClaims
from .config.computed import Computed
from .config.enums import EmbyAction
from .config.extend import deal_url, resolve_movie_paths, should_clean
from .config.manager import manager
from .config.models import Config
from .config.resources import Resources
from .core.actor_thumbs import ActorThumbs
from .core.artwork_context import ArtworkContext
from .core.batch_files import BatchFiles
from .core.commands import ScrapeRequest, ScrapeService
from .core.control import BatchControl, BatchHandle
from .core.file_crawler import FileScraper
from .core.movie_assets import MovieSidecars, download_artwork
from .core.movie_metadata import MovieMetadata
from .core.movie_output import MovieStorage
from .core.pipeline import FilePipeline, FilePolicy
from .core.portrait_sources import PortraitSources
from .core.scraper import Scraper
from .crawler import CrawlerProvider
from .models.flags import _Flags
from .runtime import BatchRuntime
from .tools.emby_actor_image import update_emby_actor_photo
from .tools.emby_actor_info import creat_kodi_actors
from .utils import executor

if TYPE_CHECKING:
    from .server.signals import ServerSignals


class Settings(Protocol):
    @property
    def config(self) -> Config: ...
    @property
    def data_folder(self) -> Path: ...


@dataclass(frozen=True, slots=True)
class Snapshot:
    config: Config
    data_folder: Path


def build_scraper(
    request: ScrapeRequest,
    settings: Settings = manager,
    *,
    events: "signals.Signals | ServerSignals | None" = None,
    desktop: bool = False,
    control: BatchControl | None = None,
    compute: Callable[..., Computed] = Computed,
) -> Scraper:
    config = settings.config.model_copy(deep=True)
    folder = Path(settings.data_folder)
    control = control if control is not None else BatchControl()
    events = events if events is not None else signals.Signals()
    flags = _Flags(file_mode=request.mode, start_time=time.time())
    resources = Resources(folder)
    computed = compute(config, loop=None, log=events.add_log)
    runtime = BatchRuntime(config, computed, folder, resources, flags, events)
    paths_for = partial(resolve_movie_paths, config, folder)
    scanner = MediaScanner(config, flags, events, partial(should_clean, config, computed.can_clean))
    checkpoint = resources.u("remain.txt") if desktop else resources.u(f"remaining/{control.id}.txt")
    history = ScrapeHistory(config, flags, events, resources.u("."), checkpoint)
    provider = CrawlerProvider(config, computed.async_client)
    source = FileScraper(config, provider)
    actors = ActorThumbs(source.cast_photos, sources=PortraitSources(config, resources, computed.async_client))
    claims = PathClaims()
    pipeline = FilePipeline(
        policy=FilePolicy.from_config(config),
        check=scanner.check,
        metadata=MovieMetadata(source, config),
        storage=MovieStorage(config, flags, paths_for, history, claims),
        nfo=MovieSidecars(actors, config),
        artwork=partial(download_artwork, context=ArtworkContext(config, computed, flags)),
    )

    async def close() -> None:
        try:
            source.clear_cache()
        finally:
            try:
                await provider.close()
            finally:
                await computed.close()

    async def after_batch() -> None:
        if EmbyAction.ACTOR_PHOTO_AUTO in config.emby_on:
            await update_emby_actor_photo()
        if config.actor_photo_kodi_auto:
            await creat_kodi_actors(True)

    return Scraper(
        request=request,
        pipeline=pipeline,
        config=config,
        flags=flags,
        runtime=runtime,
        protect=claims.hold,
        control=control,
        events=events,
        files=BatchFiles(config, paths_for, computed.escape_string_list, events.show_log_text, scanner, history),
        after_batch=after_batch,
        retry=lambda: None,
        close=close,
    )


def create_service(
    settings: Settings = manager,
    *,
    desktop: bool = False,
    event_factory: Callable[[str], "signals.Signals | ServerSignals"] | None = None,
) -> ScrapeService:
    def launch(request: ScrapeRequest, selected: Settings = settings) -> BatchHandle:
        control = BatchControl()
        if event_factory is not None:
            events = event_factory(control.id)
        elif desktop:
            events = signals.signal_qt
        else:
            events = signals.Signals()
        try:
            worker = build_scraper(request, selected, events=events, desktop=desktop, control=control)
            worker.flags.count_claw = service.state.count_claw if desktop else 0
            # 重试只消费发起批次的队列，使用原配置和原数据目录。
            assert worker.runtime is not None
            snapshot = Snapshot(worker.config, worker.runtime.data_folder)
            pending = worker.flags.again_dic

            def retry() -> None:
                followup = ScrapeService(partial(launch, selected=snapshot), service.resolve_url, pending)
                handle = followup.retry()
                if service.current is not None and service.current.control is control:
                    service.current = handle

            worker.retry = retry
            events.change_buttons_status.emit()
            events.exec_set_processbar.emit(0)
            future = executor.submit(worker.run())
            return BatchHandle(control, worker.flags, worker.files.history, future)
        except Exception:
            events.show_traceback_log(traceback.format_exc())
            events.show_log_text(traceback.format_exc())
            events.reset_buttons_status.emit()
            raise

    service = ScrapeService(launch, lambda url: deal_url(url, config=settings.config), {})
    return service
