import pytest

from mdcx.config.enums import Website
from mdcx.config.models import Config
from mdcx.core.file_crawler import FileScraper
from mdcx.core.metadata_cache import MetadataCache
from mdcx.models.enums import FileMode
from mdcx.models.types import CrawlerDebugInfo, CrawlerResponse, CrawlerResult, CrawlTask


@pytest.mark.asyncio
@pytest.mark.parametrize(("capacity", "calls_expected"), [(0, 2), (1, 1)])
async def test_metadata_dependencies_without_network_or_global_site(capacity, calls_expected):
    calls = []

    async def fetch(request, site):
        calls.append(site)
        data = CrawlerResult.empty()
        data.title = request.number
        data.actors = ["first"]
        return CrawlerResponse(CrawlerDebugInfo(), data)

    config = Config(website_youma={Website.JAVBUS})
    workflow = FileScraper(config, request=fetch, cache=MetadataCache(capacity), single_site=lambda: "xcity")
    task = CrawlTask.empty()
    task.number = "OAE-320"
    result = await workflow.run(task, FileMode.Default)
    assert result
    result.actors.append("another")
    second = await workflow.run(task, FileMode.Default)
    assert second and second.actors == ["first"]
    assert calls == [Website.JAVBUS] * calls_expected
    await workflow.run(task, FileMode.Single)
    assert calls[-1] == Website.XCITY
