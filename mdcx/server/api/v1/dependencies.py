"""FastAPI 入口的生产依赖，可由应用通过 dependency_overrides 替换。"""

from typing import Annotated

from fastapi import Depends

from mdcx.application import create_service
from mdcx.config.manager import ConfigManager, manager
from mdcx.core.commands import ScrapeService


def get_settings() -> ConfigManager:
    return manager


Settings = Annotated[ConfigManager, Depends(get_settings)]


def get_scrapes(settings: Settings) -> ScrapeService:
    return create_service(settings)


Scrapes = Annotated[ScrapeService, Depends(get_scrapes)]
