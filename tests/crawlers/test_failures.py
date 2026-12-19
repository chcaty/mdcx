from unittest.mock import AsyncMock, Mock

import pytest

from mdcx.config.enums import Website
from mdcx.config.models import Config
from mdcx.core.file_crawler import FileScraper
from mdcx.crawlers.base import CralwerException
from mdcx.crawlers.javbus import JavBusCrawler
from mdcx.crawlers.javdb_new import JavdbCrawler
from mdcx.models.enums import FileMode
from mdcx.models.log_buffer import LogBuffer
from mdcx.models.types import CrawlerDebugInfo, CrawlerResponse, CrawlerResult, CrawlTask


@pytest.mark.asyncio
@pytest.mark.parametrize("fallback", [True, False])
async def test_auto_scrape_keeps_failure_reasons_only_when_needed(fallback):
    async def get(site):
        if site == Website.JAVBUS:
            crawler = JavBusCrawler(Mock())
            crawler._scrape = AsyncMock(side_effect=CralwerException("详情页 HTTP 404"))
            return crawler
        if site == Website.OFFICIAL:
            raise ValueError("前缀未配置")
        if site == Website.DMM:
            raise TimeoutError
        assert site == Website.JAVDB
        if fallback:
            result = CrawlerResult.empty()
            result.title = "Example"
            return Mock(run=AsyncMock(return_value=CrawlerResponse(data=result, debug_info=CrawlerDebugInfo())))
        client = Mock(get_text=AsyncMock(return_value=(None, "HTTP 503")))
        return JavdbCrawler(client)

    sites = {Website.JAVBUS, Website.OFFICIAL, Website.DMM, Website.JAVDB}
    scraper = FileScraper(Config(website_youma=sites), Mock(get=get))
    task = CrawlTask.empty()
    task.number = "OAE-320"
    LogBuffer.clear_task()
    try:
        result = await scraper.run(task, FileMode.Default)
        errors = LogBuffer.error().get()
        if fallback:
            assert result and result.title == "Example"
            assert not errors
            assert "详情页 HTTP 404" in result.field_log
        else:
            assert result is None
            assert "OAE-320" in errors
            for site in ("javbus", "official", "dmm", "javdb"):
                assert errors.count(site) == 1
            for message in ("详情页 HTTP 404", "前缀未配置", "请求超时", "HTTP 503"):
                assert message in errors
            assert "优先级设置" in LogBuffer.log().get()
    finally:
        LogBuffer.clear_task()
