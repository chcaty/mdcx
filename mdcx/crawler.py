import asyncio
from collections.abc import Callable
from contextlib import AsyncExitStack
from typing import TYPE_CHECKING, Never, Protocol

from .browser import BrowserProvider
from .config.crawler_options import CrawlerOptions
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
    def __init__(
        self,
        config: "Config",
        client: "AsyncWebClient",
        *,
        lookup: Callable[[Website], type["GenericBaseCrawler[Never]"]] = get_crawler,
        browsers: BrowserProvider | None = None,
        browser_override: bool | None = None,
    ):
        self.instances: dict[Website, GenericBaseCrawler[Never]] = {}
        self.config = config
        self.client = client
        self.browser_provider = browsers if browsers is not None else BrowserProvider(config)
        self._lookup = lookup
        self._browser_override = browser_override
        self.lock = asyncio.Lock()

    async def get(self, site: Website):
        if r := self.instances.get(site):
            return r
        async with self.lock:
            if site not in self.instances:
                settings = self.config.get_site_config(site)
                use_browser = settings.use_browser if self._browser_override is None else self._browser_override
                browser = await self.browser_provider.get_browser() if use_browser else None
                self.instances[site] = self._lookup(site)(
                    options=CrawlerOptions.for_site(self.config, site),
                    client=self.client,
                    base_url=self.config.get_site_url(site),
                    browser=browser,
                )
        return self.instances[site]

    async def close(self):
        async with self.lock, AsyncExitStack() as cleanup:
            cleanup.push_async_callback(self.browser_provider.close)
            for instance in self.instances.values():
                cleanup.push_async_callback(instance.close)
            self.instances.clear()
