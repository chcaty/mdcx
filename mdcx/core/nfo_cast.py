from pathlib import Path

from ..config.enums import (
    EmbyAction,
    NfoInclude,
)
from ..config.manager import manager
from ..config.models import Config
from ..config.resources import resources
from ..gen.field_enums import CrawlerResultFields
from ..models.log_buffer import LogBuffer
from ..models.types import CrawlersResult
from .actor_thumbs import ActorThumbs
from .portrait_sources import PortraitSources


def _nfo_actors(data: CrawlersResult, config: Config) -> list[str]:
    actors = data.all_actors if NfoInclude.ACTOR_ALL in config.nfo_include_new else data.actors
    return actors or [config.actor_no_name]


def missing_nfo_fields(data: CrawlersResult, photos: dict[str, str], *, config: Config | None = None) -> list[str]:
    if config is None:
        config = manager.config
    fields = config.nfo_include_new
    missing = []
    if (
        (NfoInclude.PLOT_ in fields or NfoInclude.OUTLINE in fields)
        and not data.outline.strip()
        and config.get_field_config(CrawlerResultFields.OUTLINE).site_prority
    ):
        missing.append("简介")
    if (
        NfoInclude.ACTOR in fields
        and config.nfo_actor_local
        and (EmbyAction.ACTOR_PHOTO_NET in config.emby_on or EmbyAction.ACTOR_PHOTO_LOCAL in config.emby_on)
    ):
        names = {name for name in _nfo_actors(data, config) if name and name != config.actor_no_name}
        if names.difference(photos):
            missing.append(f"头像 {len(names.intersection(photos))}/{len(names)}")
    return missing


async def prepare_actor_thumbs(
    data: CrawlersResult,
    output_dir: Path,
    portraits: ActorThumbs | None,
    source_dir: Path | None = None,
    *,
    config: Config | None = None,
) -> dict[str, str]:
    if config is None:
        config = manager.config
    if NfoInclude.ACTOR not in config.nfo_include_new:
        return {}
    actors = _nfo_actors(data, config)
    online = EmbyAction.ACTOR_PHOTO_NET in config.emby_on
    thumbs = data.actor_thumbs.copy() if online or config.main_mode == 4 else {}
    try:
        if portraits is None:
            portraits = ActorThumbs(sources=PortraitSources(config, resources, manager.computed.async_client))
        if config.nfo_actor_local:
            return await portraits.local(actors, thumbs, output_dir, source_dir=source_dir, movie=data)
        if online and config.main_mode != 4:
            missing = [name for name in actors if name not in thumbs]
            if missing:
                thumbs.update(await portraits.resolve(missing))
    except Exception as exc:
        LogBuffer.log().write(f"\n 头像获取失败，继续写入演员信息 ({type(exc).__name__})")
        if config.nfo_actor_local:
            return {}
    return thumbs
