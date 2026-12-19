"""FastAPI 入口的生产依赖，可由应用通过 dependency_overrides 替换。"""

import asyncio
from functools import partial
from typing import Annotated

from fastapi import Depends

from mdcx.application import create_service
from mdcx.config.manager import ConfigManager, manager
from mdcx.core.commands import ScrapeService
from mdcx.server.signals import ServerSignals


def get_settings() -> ConfigManager:
    return manager


Settings = Annotated[ConfigManager, Depends(get_settings)]


async def get_scrapes(settings: Settings) -> ScrapeService:
    return create_service(settings, event_factory=partial(ServerSignals, loop=asyncio.get_running_loop()))


Scrapes = Annotated[ScrapeService, Depends(get_scrapes)]
