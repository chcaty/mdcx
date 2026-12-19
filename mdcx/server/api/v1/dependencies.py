"""FastAPI 入口的生产依赖，可由应用通过 dependency_overrides 替换。"""

import asyncio
from functools import partial
from typing import Annotated

from fastapi import Depends, HTTPException

from mdcx.application import Snapshot, create_service
from mdcx.config.manager import ConfigManager, manager
from mdcx.core.commands import ScrapeService
from mdcx.server.signals import ServerSignals


def get_settings() -> ConfigManager:
    return manager


Settings = Annotated[ConfigManager, Depends(get_settings)]


async def get_scrapes(settings: Settings) -> ScrapeService:
    path = settings.path
    try:
        config, _ = await asyncio.to_thread(settings.read_config, path)
    except (OSError, ValueError, TypeError, AttributeError) as exc:
        raise HTTPException(status_code=500, detail="无法读取当前刮削配置") from exc
    return create_service(
        Snapshot(config, path.parent), event_factory=partial(ServerSignals, loop=asyncio.get_running_loop())
    )


Scrapes = Annotated[ScrapeService, Depends(get_scrapes)]
