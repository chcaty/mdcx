import json
from unittest.mock import AsyncMock, Mock

import pytest

from mdcx.config.enums import Website
from mdcx.config.models import Config
from mdcx.crawler import CrawlerProvider
from mdcx.crawlers.base import GenericBaseCrawler, crawler_registry, get_crawler
from mdcx.web_async import AsyncWebClient


def test_crawler_classes():
    """测试所有注册的爬虫类可正常初始化."""
    async_client = AsyncWebClient(timeout=1)
    assert set(crawler_registry) == set(Website)
    for site in Website:
        crawler_class = get_crawler(site)
        assert crawler_class is not None, f"未找到 {site} 的爬虫"
        assert issubclass(crawler_class, GenericBaseCrawler)
        assert crawler_class.site() == site, f"{crawler_class} 的 site 方法返回值不正确"
        crawler_class(client=async_client)


@pytest.mark.asyncio
async def test_provider_reuses_instances_and_closes_them():
    provider = CrawlerProvider(Config(), Mock())
    first = await provider.get(Website.JAVBUS)
    assert first is await provider.get(Website.JAVBUS)
    assert first is not await provider.get(Website.JAVLIBRARY)
    await provider.close()
    assert not provider.instances


def test_crawl_command_uses_provider_and_closes_client(monkeypatch, tmp_path):
    monkeypatch.setenv("MDCX_SHOW_BROWSER", "1")
    from mdcx.cmd import crawl
    from mdcx.models.types import CrawlerInput

    task = CrawlerInput.empty()
    task.number = "T38-069"
    task.appoint_url = "https://example.test/video/55t3800069"
    client = Mock(get_text=AsyncMock(return_value=("<h3>Example <small></small></h3>", "")))
    client.curl_session.close = AsyncMock()
    monkeypatch.setattr(crawl, "AsyncWebClient", Mock(return_value=client))
    monkeypatch.setattr(crawl.manager, "config", Config())
    crawl._crawl([Website.JAV321], task, str(tmp_path / "{site}.json"), None, 1, 1)
    saved = json.loads((tmp_path / "jav321.json").read_text(encoding="utf8"))
    assert saved["title"] == "Example"
    assert saved["source"] == "jav321"
    client.curl_session.close.assert_awaited_once()
