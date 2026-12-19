from pathlib import Path
from unittest.mock import AsyncMock, Mock

import pytest

from mdcx.config.enums import Language, Website
from mdcx.config.models import Config
from mdcx.core.file_crawler import FileScraper
from mdcx.gen.field_enums import CrawlerResultFields as Fields
from mdcx.models.enums import FileMode
from mdcx.models.log_buffer import LogBuffer
from mdcx.models.types import CrawlerDebugInfo, CrawlerResponse, CrawlerResult, CrawlTask
from mdcx.number import get_file_number


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("number", "site", "field", "value"),
    [
        ("OAE-320", Website.JAVBUS, Fields.TITLE, "Title"),
        ("OAE-320", Website.AVWHO, Fields.THUMB, "cover.jpg"),
        ("T38-069", Website.JAVCODEWIKI, Fields.ACTORS, ["A", "B", "C"]),
        ("T38-069", Website.JAVDATABASE, Fields.TITLE, "Fallback"),
        ("SNOS-157", Website.JAV321, Fields.SCORE, "8.5"),
        ("OAE-320", Website.VOICEAVI, Fields.OUTLINE, "Summary"),
        ("OAE-320", Website.KOYOICHI, Fields.OUTLINE, "Summary"),
        ("SNOS-157", Website.IQQTV, Fields.TAGS, ["标签"]),
        ("SNOS-157", Website.IQQTV, Fields.OUTLINE, "简介"),
        ("SNOS-157", Website.OFFICIAL, Fields.OUTLINE, "Original"),
        ("DLDSS-177", Website.DAHLIA, Fields.OUTLINE, "Original"),
        ("FAKWM-064", Website.FANTASTICA, Fields.OUTLINE, "Original"),
        ("MXGS563", Website.XCITY, Fields.OUTLINE, "Original"),
        ("FC2-1723984", Website.FC2, Fields.TITLE, "Title"),
        ("IDG5401", Website.HSCANGKU, Fields.TITLE, "Title"),
        ("KIN8-3681", Website.KIN8, Fields.TITLE, "Title"),
        ("DLID4024984", Website.GETCHU, Fields.TITLE, "Title"),
        ("ITEM4024984", Website.GETCHU_DMM, Fields.TITLE, "Title"),
    ],
)
async def test_active_source_can_contribute_to_automatic_scrape(number, site, field, value):
    config = Config()
    task = CrawlTask.empty()
    directory = Path("getchu") if site == Website.GETCHU_DMM else Path("movies")
    task.file_path = directory / f"{number}.mp4"
    task.number = get_file_number(str(task.file_path), [])
    if site == Website.IQQTV and field == Fields.OUTLINE:
        config.set_field_language(Fields.OUTLINE, Language.ZH_CN)
    calls = []

    async def get(website):
        async def run(request):
            calls.append((website, request.language))
            data = CrawlerResult.empty()
            data.source = website.value
            if website == Website.FC2:
                data.mosaic = "无码"
            if website == site:
                if site != Website.IQQTV or request.language == Language.ZH_CN:
                    setattr(data, field.value, value)
            elif website == Website.JAVBUS and field != Fields.TITLE:
                data.title = "Title"
            else:
                raise ValueError("no match")
            return CrawlerResponse(data=data, debug_info=CrawlerDebugInfo())

        return Mock(run=run)

    LogBuffer.clear_task()
    try:
        result = await FileScraper(config, Mock(get=get)).run(task, FileMode.Default)
        assert result and getattr(result, field.value) == value
        assert result.field_sources[field] == site.value
        if site == Website.FC2:
            assert result.mosaic == "无码"
        if site == Website.HSCANGKU:
            assert result.mosaic == "国产"
        visited = {s for s, _ in calls}
        if site in config.website_youma:
            assert visited <= config.website_youma
            assert (Website.DAHLIA in visited) == (site == Website.DAHLIA)
            assert (Website.FANTASTICA in visited) == (site == Website.FANTASTICA)
        else:
            assert visited == {site}
        assert len([s for s, lang in calls if s == Website.IQQTV and lang == Language.JP]) <= 1
    finally:
        LogBuffer.clear_task()


@pytest.mark.asyncio
async def test_padded_catalog_number_uses_enabled_sites_and_preserves_input():
    config = Config(website_youma={Website.JAVBUS})
    task = CrawlTask.empty()
    task.number = "ssni00321"
    data = CrawlerResult.empty()
    data.title = "Title"
    crawler = Mock(run=AsyncMock(return_value=CrawlerResponse(data=data, debug_info=CrawlerDebugInfo())))
    provider = Mock(get=AsyncMock(return_value=crawler))
    result = await FileScraper(config, provider).run(task, FileMode.Default)
    assert result and result.number == task.number == "ssni00321"
    provider.get.assert_awaited_once_with(Website.JAVBUS)
    assert crawler.run.await_args.args[0].number == "SSNI-321"
