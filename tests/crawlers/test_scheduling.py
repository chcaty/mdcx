import asyncio
from collections import Counter
from unittest.mock import Mock

import pytest

from mdcx.config.enums import Language, Website
from mdcx.config.models import Config, FieldConfig
from mdcx.core import file_crawler
from mdcx.core.file_crawler import FileScraper
from mdcx.gen.field_enums import CrawlerResultFields as Field
from mdcx.models.enums import FileMode
from mdcx.models.types import CrawlerDebugInfo, CrawlerResponse, CrawlerResult, CrawlTask


def task(number="OAE-320"):
    item = CrawlTask.empty()
    item.number = number
    return item


def response(**fields):
    result = CrawlerResult.empty()
    for name, value in fields.items():
        setattr(result, name, value)
    return CrawlerResponse(debug_info=CrawlerDebugInfo(), data=result)


def make_scraper(run, **orders):
    async def get(site):
        return Mock(run=lambda request: run(site, request))

    config = Config(field_configs={Field(field): FieldConfig(site_prority=sites) for field, sites in orders.items()})
    return FileScraper(config, Mock(get=get))


@pytest.mark.asyncio
async def test_fields_overlap_without_racing_priority_or_starting_unused_fallbacks():
    slow = asyncio.Event()
    fast = asyncio.Event()
    calls = Counter()

    async def run(site, request):
        calls[site] += 1
        if site == Website.JAVBUS:
            slow.set()
            await fast.wait()
            return response(title="preferred", actor_thumbs={"A": "preferred"})
        await slow.wait()
        fast.set()
        return response(title="fast", actors=["A"], runtime="77", actor_thumbs={"A": "fast"})

    scraper = make_scraper(
        run,
        title=[Website.JAVBUS, Website.AVWHO, Website.XCITY],
        actors=[Website.AVWHO],
        runtime=[Website.JAVBUS, Website.AVWHO],
    )
    result = await asyncio.wait_for(scraper.run(task(), FileMode.Default), 2)
    assert result and result.title == "preferred" and result.actor_thumbs == {"A": "preferred"}
    assert result.actors == ["A"] and result.runtime == "77"
    assert calls == {Website.JAVBUS: 1, Website.AVWHO: 1}


@pytest.mark.asyncio
async def test_concurrent_languages_are_isolated_and_undefined_uses_first_configured_language():
    calls = []

    async def run(site, request):
        calls.append(request.language)
        if request.language == Language.ZH_CN:
            await asyncio.sleep(0)
        return response(
            title=request.language.value, originaltitle=request.language.value, outline=request.language.value
        )

    scraper = make_scraper(run, title=[Website.IQQTV], originaltitle=[Website.IQQTV], outline=[Website.IQQTV])
    scraper.config.set_field_language(Field.TITLE, Language.ZH_CN)
    scraper.config.set_field_language(Field.OUTLINE, Language.JP)
    item = task()
    result = await scraper.run(item, FileMode.Default)
    assert result and result.title == result.originaltitle == "zh_cn" and result.outline == "jp"
    assert item.language == item.org_language == Language.UNDEFINED
    assert calls == [Language.ZH_CN, Language.JP]


@pytest.mark.asyncio
async def test_site_slots_are_shared_between_movies_but_not_between_sites(monkeypatch):
    monkeypatch.setattr(file_crawler, "_MAX_MOVIES_PER_SITE", 1)
    monkeypatch.setattr(file_crawler, "_SITE_INTERVAL", 0.001)
    started = asyncio.Event()
    release = asyncio.Event()
    other = asyncio.Event()
    active = peak = 0

    async def run(site, request):
        nonlocal active, peak
        if site == Website.AVWHO:
            if request.number == "T38-069":
                other.set()
            return response(actors=["A"])
        active += 1
        peak = max(active, peak)
        started.set()
        try:
            await release.wait()
            return response(title=request.number)
        finally:
            active -= 1

    scraper = make_scraper(run, title=[Website.JAVBUS], actors=[Website.AVWHO])
    async with asyncio.timeout(2), asyncio.TaskGroup() as group:
        first = group.create_task(scraper.run(task(), FileMode.Default))
        await started.wait()
        second = group.create_task(scraper.run(task("T38-069"), FileMode.Default))
        await other.wait()
        release.set()
    assert peak == 1 and active == 0
    assert first.result().title == "OAE-320" and second.result().title == "T38-069"


@pytest.mark.asyncio
async def test_cancel_drains_shared_requests_and_does_not_launch_fallback():
    started = asyncio.Event()
    calls = []
    finished = asyncio.Event()

    async def run(site, request):
        calls.append(site)
        started.set()
        try:
            await asyncio.Event().wait()
        finally:
            finished.set()

    scraper = make_scraper(run, title=[Website.JAVBUS, Website.AVWHO], actors=[Website.JAVBUS])
    job = asyncio.create_task(scraper.run(task(), FileMode.Default))
    await asyncio.wait_for(started.wait(), 2)
    job.cancel()
    with pytest.raises(asyncio.CancelledError):
        await job
    assert finished.is_set() and calls == [Website.JAVBUS]
