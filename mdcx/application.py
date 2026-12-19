"""在应用入口装配刮削流程及生产依赖。"""

import time
import traceback
from functools import partial

from . import signals
from .base.history import ScrapeHistory
from .base.media_scan import MediaScanner
from .config.enums import EmbyAction
from .config.extend import deal_url, resolve_movie_paths, should_clean
from .config.manager import ConfigManager, manager
from .config.resources import resources
from .core.actor_thumbs import ActorThumbs
from .core.artwork_context import ArtworkContext
from .core.batch_files import BatchFiles
from .core.commands import ScrapeRequest, ScrapeService
from .core.file_crawler import FileScraper
from .core.movie_assets import MovieSidecars, download_artwork
from .core.movie_metadata import MovieMetadata
from .core.movie_output import MovieStorage
from .core.pipeline import FilePipeline, FilePolicy
from .core.portrait_sources import PortraitSources
from .core.scraper import Scraper
from .crawler import CrawlerProvider
from .models.flags import Flags
from .tools.emby_actor_image import update_emby_actor_photo
from .tools.emby_actor_info import creat_kodi_actors
from .utils import executor


def build_scraper(request: ScrapeRequest, settings: ConfigManager = manager) -> Scraper:
    config, computed = settings.config, settings.computed
    events = signals.signal
    paths_for = partial(resolve_movie_paths, config, settings.data_folder)
    scanner = MediaScanner(config, Flags, events, partial(should_clean, config, computed.can_clean))
    history = ScrapeHistory(config, Flags, events, resources.u("."))
    provider = CrawlerProvider(config, computed.async_client)
    source = FileScraper(config, provider)
    actors = ActorThumbs(source.cast_photos, sources=PortraitSources(config, resources, computed.async_client))
    pipeline = FilePipeline(
        policy=FilePolicy.from_config(config),
        check=scanner.check,
        metadata=MovieMetadata(source, config),
        storage=MovieStorage(config, Flags, paths_for, history),
        nfo=MovieSidecars(actors, config),
        artwork=partial(download_artwork, context=ArtworkContext(config, computed, Flags)),
    )

    async def close() -> None:
        try:
            source.clear_cache()
        finally:
            await provider.close()

    async def after_batch() -> None:
        if EmbyAction.ACTOR_PHOTO_AUTO in config.emby_on:
            await update_emby_actor_photo()
        if config.actor_photo_kodi_auto:
            await creat_kodi_actors(True)

    return Scraper(
        request=request,
        pipeline=pipeline,
        config=config,
        flags=Flags,
        events=events,
        files=BatchFiles(config, paths_for, computed.escape_string_list, events.show_log_text, scanner, history),
        after_batch=after_batch,
        retry=create_service(settings).retry,
        close=close,
    )


def create_service(settings: ConfigManager = manager) -> ScrapeService:
    def launch(request: ScrapeRequest) -> None:
        events = signals.signal
        events.change_buttons_status.emit()
        events.exec_set_processbar.emit(0)
        try:
            Flags.start_time = time.time()
            worker = build_scraper(request, settings)
            executor.submit(worker.run())
        except Exception:
            events.show_traceback_log(traceback.format_exc())
            events.show_log_text(traceback.format_exc())
            events.reset_buttons_status.emit()
            raise

    return ScrapeService(launch, lambda url: deal_url(url, config=settings.config), Flags.again_dic)
