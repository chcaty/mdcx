import asyncio
from typing import TYPE_CHECKING, Never, Protocol

from .browser import BrowserProvider
from .config.enums import Website
from .crawlers import get_crawler

if TYPE_CHECKING:
    from .config.models import Config
    from .crawlers.base import GenericBaseCrawler
    from .web_async import AsyncWebClient


class CrawlerProviderProtocol(Protocol):
    async def get(self, site: Website) -> "GenericBaseCrawler[Never]": ...
    async def close(self) -> None: ...


class CrawlerProvider:
    def __init__(self, config: "Config", client: "AsyncWebClient"):
        self.instances: dict[Website, GenericBaseCrawler[Never]] = {}
        self.config = config
        self.client = client
        self.browser_provider = BrowserProvider(config)
        self.visible_browser_provider = BrowserProvider(config, visible=True)
        self.lock = asyncio.Lock()

    async def get(self, site: Website):
        if r := self.instances.get(site):
            return r
        async with self.lock:
            if site not in self.instances:
                settings = self.config.get_site_config(site)
                provider = self.visible_browser_provider if settings.show_browser else self.browser_provider
                browser = await provider.get_browser() if settings.use_browser else None
                crawler = get_crawler(site)(
                    client=self.client,
                    base_url=self.config.get_site_url(site),
                    browser=browser,
                )
                crawler.browser_visible = browser is not None and provider.visible
                self.instances[site] = crawler
        return self.instances[site]

    async def close(self):
        for instance in self.instances.values():
            await instance.close()
        await self.browser_provider.close()
        await self.visible_browser_provider.close()
        self.instances.clear()
