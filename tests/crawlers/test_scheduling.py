import asyncio
from collections import Counter
from pathlib import Path
from unittest.mock import AsyncMock, Mock

import pytest

from mdcx.config.enums import DownloadableFile, Language, Website
from mdcx.config.models import Config, FieldConfig
from mdcx.core import file_crawler
from mdcx.core.file_crawler import FileScraper
from mdcx.core.metadata_cache import MetadataCache
from mdcx.gen.field_enums import CrawlerResultFields as Field
from mdcx.models.enums import FileMode
from mdcx.models.log_buffer import LogBuffer
from mdcx.models.types import CrawlerDebugInfo, CrawlerResponse, CrawlerResult, CrawlTask, FileInfo


def task(number="OAE-320"):
    item = CrawlTask.empty()
    item.number = number
    return item


def response(**fields):
    result = CrawlerResult.empty()
    for name, value in fields.items():
        setattr(result, name, value)
    return CrawlerResponse(debug_info=CrawlerDebugInfo(), data=result)


def make_scraper(run, *, cache=None, **orders):
    async def get(site):
        return Mock(run=lambda request: run(site, request))

    config = Config(field_configs={Field(field): FieldConfig(site_prority=sites) for field, sites in orders.items()})
    return FileScraper(config, Mock(get=get), cache=cache)


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["info", "speed"])
@pytest.mark.parametrize(
    ("number", "bad", "valid"),
    [
        ("OAE-320", "OAE-3200", "OAE-00320"),
        ("T38-069", "T38-069A", "T38-00069"),
        ("T38-069B", "T38-069A", "T38-00069B"),
    ],
)
async def test_conflicting_result_excluded_before_merge_and_cache(mode, number, bad, valid):
    calls = []

    async def run(site, request):
        calls.append(site)
        label = "wrong" if site == Website.JAVBUS else "ok"
        return response(
            number=bad if label == "wrong" else valid,
            title=label,
            outline=label,
            thumb=label,
            actors=[label],
            actor_thumbs={label: label},
        )

    order = [Website.JAVBUS, Website.AVWHO]
    scraper = make_scraper(run, title=order, outline=order, thumb=order, actors=order)
    scraper.config.website_youma = set(order)
    scraper.config.scrape_like = mode
    for _ in range(2):
        result = await scraper.run(task(number), FileMode.Default)
        assert result and result.number == number
        assert result.title == result.outline == result.thumb == "ok"
        assert result.actors == ["ok"] and result.actor_thumbs == {"ok": "ok"}
        assert [url for _, url in result.thumb_list] == ["ok"]
    assert calls == order


@pytest.mark.asyncio
async def test_single_rejects_wrong_number_except_explicit_detail_url():
    async def run(site, request):
        return response(number="T38-069", title="manual")

    scraper = make_scraper(run, title=[Website.JAVBUS])
    scraper.config.scrape_like = "single"
    scraper.config.website_single = Website.JAVBUS
    item = task()
    assert await scraper.run(item, FileMode.Default) is None
    item.appoint_url = "https://example.org/explicit"
    result = await scraper.run(item, FileMode.Default)
    assert result and result.title == "manual"


@pytest.mark.asyncio
async def test_cast_photo_source_only_queried_when_enabled_and_needed():
    calls = []

    async def run(site, request):
        calls.append(site)
        if site == Website.JAVDATABASE:
            return response(number="T38-069A", actor_thumbs={"wrong": "url"})
        return response(number=request.number, title="Title", actors=["A"])

    scraper = make_scraper(run, title=[Website.JAVBUS], actors=[Website.JAVBUS, Website.JAVDATABASE])
    data = await scraper.run(task("T38-069"), FileMode.Default)
    assert data and calls == [Website.JAVBUS]
    assert not await scraper.cast_photos(data)
    assert calls == [Website.JAVBUS, Website.JAVDATABASE]
    scraper.config.website_youma.remove(Website.JAVDATABASE)
    data = await scraper.run(task("OAE-320"), FileMode.Default)
    assert data and not await scraper.cast_photos(data)
    assert calls.count(Website.JAVDATABASE) == 1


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


@pytest.mark.asyncio
async def test_same_number_shares_fetch_but_not_per_file_mutations():
    calls = []

    async def run(site, request):
        calls.append(request.number)
        await asyncio.sleep(0)
        return response(title="Title", actors=["A"], tags=["Common"], actor_thumbs={"A": "url"})

    scraper = make_scraper(run, title=[Website.JAVBUS], actors=[Website.JAVBUS], tags=[Website.JAVBUS])
    one, two = task(), task()
    one.file_path = Path("OAE-320-CD1.mp4")
    two.file_path = Path("OAE-320-CD2.mp4")
    two.leak = "无码流出"
    first, second = await asyncio.gather(scraper.run(one, FileMode.Default), scraper.run(two, FileMode.Default))
    assert calls == ["OAE-320"]
    assert first.mosaic == "有码" and second.mosaic == "无码流出"
    first.actors.append("B")
    first.tags.append("4K")
    second.actor_thumbs.clear()
    second.field_sources.clear()
    third = await scraper.run(one, FileMode.Default)
    assert third.actors == second.actors == ["A"]
    assert third.tags == second.tags == ["Common"]
    assert third.actor_thumbs == {"A": "url"} and third.field_sources[Field.TITLE] == "javbus"
    assert "缓存" in third.site_log and calls == ["OAE-320"]


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", ["empty", "partial", "cancel"])
async def test_failed_or_cancelled_leader_never_strands_same_number(monkeypatch, failure):
    monkeypatch.setattr(file_crawler, "_SITE_INTERVAL", 0.001)
    calls = 0
    started = asyncio.Event()
    release = asyncio.Event()

    async def run(site, request):
        nonlocal calls
        calls += 1
        if calls == 1:
            started.set()
            await release.wait()
            if failure == "empty":
                raise TimeoutError
            return response(actors=["A"])
        return response(title="Retry")

    async def scrape():
        try:
            return await scraper.run(task(), FileMode.Default)
        finally:
            LogBuffer.clear_task()

    cache = MetadataCache(10)
    scraper = make_scraper(run, cache=cache, title=[Website.JAVBUS], actors=[Website.JAVBUS])
    async with asyncio.timeout(2), asyncio.TaskGroup() as group:
        leader = group.create_task(scrape())
        await started.wait()
        follower = group.create_task(scrape())
        await asyncio.sleep(0)
        if failure == "cancel":
            leader.cancel()
        else:
            release.set()
    assert calls == 2 and follower.result().title == "Retry"
    assert not cache._locks


@pytest.mark.asyncio
async def test_cache_bypasses_manual_and_file_dependent_requests(monkeypatch):
    monkeypatch.setattr(file_crawler, "_SITE_INTERVAL", 0.001)
    calls = Counter()

    async def run(site, request):
        calls[site] += 1
        return response(title=str(request.file_path))

    scraper = make_scraper(run, title=[Website.JAVBUS, Website.HSCANGKU])
    for n in ["OAE-320", "IDG5401"]:
        item = task(n)
        item.file_path = Path("one.mp4")
        assert (await scraper.run(item, FileMode.Default)).title == "one.mp4"
        item.file_path = Path("two.mp4")
        if n == "IDG5401":
            assert (await scraper.run(item, FileMode.Default)).title == "two.mp4"
        else:
            assert (await scraper.run(item, FileMode.Again)).title == "two.mp4"
            item.appoint_url = "https://example.test/detail"
            assert (await scraper.run(item, FileMode.Default)).title == "two.mp4"
    assert calls == {Website.JAVBUS: 3, Website.HSCANGKU: 2}


@pytest.mark.asyncio
async def test_cache_respects_priority_changes_capacity_and_batch_reset(monkeypatch):
    monkeypatch.setattr(file_crawler, "_CACHE_SIZE", 1)
    monkeypatch.setattr(file_crawler, "_SITE_INTERVAL", 0.001)
    calls = []

    async def run(site, request):
        calls.append(site)
        return response(title=site.value)

    scraper = make_scraper(run, title=[Website.JAVBUS, Website.AVWHO])
    assert (await scraper.run(task(), FileMode.Default)).title == "javbus"
    scraper.config.get_field_config(Field.TITLE).site_prority.reverse()
    assert (await scraper.run(task(), FileMode.Default)).title == "avwho"
    await scraper.run(task("T38-069"), FileMode.Default)
    await scraper.run(task(), FileMode.Default)
    scraper.clear_cache()
    await scraper.run(task(), FileMode.Default)
    assert calls == [Website.JAVBUS] + [Website.AVWHO] * 4


@pytest.mark.asyncio
@pytest.mark.parametrize("strict_images", [False, True])
async def test_speed_mode_stops_at_first_usable_title_source(strict_images):
    calls = []

    async def run(site, request):
        calls.append(site)
        if site == Website.AVWHO:
            raise TimeoutError
        if site == Website.XCITY:
            return response(actors=["A"])
        if site == Website.JAVBUS:
            return response(title="First")
        return response(title="With image", thumb="cover.jpg")

    scraper = make_scraper(run, title=[Website.AVWHO, Website.XCITY, Website.JAVBUS, Website.JAV321, Website.IQQTV])
    scraper.config.scrape_like = "speed"
    if strict_images:
        scraper.config.download_files = [DownloadableFile.THUMB]
    LogBuffer.clear_task()
    try:
        result = await scraper.run(task(), FileMode.Default)
        assert result and "请求超时" in result.field_log and not LogBuffer.error().get()
        assert not result.actors
        assert calls[:3] == [Website.AVWHO, Website.XCITY, Website.JAVBUS]
        if strict_images:
            assert calls[3:] == [Website.JAV321]
            assert result.title == "With image" and result.thumb == "cover.jpg"
        else:
            assert len(calls) == 3
            assert result.title == "First"
    finally:
        LogBuffer.clear_task()


@pytest.mark.asyncio
async def test_speed_does_not_pollute_field_mode_or_override_explicit_site(monkeypatch):
    monkeypatch.setattr(file_crawler, "_SITE_INTERVAL", 0.001)
    calls = []

    async def run(site, request):
        calls.append(site)
        if site == Website.VOICEAVI:
            return response(outline="summary")
        return response(title="Title")

    scraper = make_scraper(run, title=[Website.JAVBUS], outline=[Website.VOICEAVI])
    scraper.config.scrape_like = "speed"
    fast = await scraper.run(task(), FileMode.Default)
    assert fast.title == "Title" and not fast.outline
    assert calls == [Website.JAVBUS]
    scraper.config.scrape_like = "info"
    full = await scraper.run(task(), FileMode.Default)
    assert full.outline == "summary" and calls.count(Website.JAVBUS) == 2
    scraper.config.scrape_like = "single"
    scraper.config.website_single = Website.VOICEAVI
    single = await scraper.run(task(), FileMode.Default)
    assert single.outline == "summary" and not single.title
    assert calls.count(Website.VOICEAVI) == 2


@pytest.mark.asyncio
async def test_batch_releases_file_lock_after_failed_part_and_retries(monkeypatch, tmp_path):
    from mdcx.core import scraper as batch

    paths = [tmp_path / f"OAE-320-CD{i}.mp4" for i in (1, 2)]
    from mdcx.application import build_scraper
    from mdcx.config.manager import manager
    from mdcx.core.commands import ScrapeRequest
    from mdcx.models.flags import _Flags

    flags = _Flags(remain_list=paths.copy())
    settings = Mock(config=Config(main_mode=1, thread_time=0), computed=manager.computed, data_folder=tmp_path)

    async def file_info(path, override):
        info = FileInfo.empty()
        info.file_path = path
        info.number = "OAE-320"
        info.file_show_name = path.stem
        return info

    production = build_scraper(ScrapeRequest(), settings)
    pipeline = production.pipeline
    pipeline.check = AsyncMock(return_value=True)
    files = Mock(identify=file_info, failed=AsyncMock(side_effect=lambda path, old: path))
    worker = batch.Scraper(
        ScrapeRequest(), pipeline, settings.config, flags, Mock(stop=False), files, AsyncMock(), Mock(), AsyncMock()
    )
    calls = []

    async def fail(item, mode):
        calls.append("start")
        await asyncio.sleep(0)
        calls.append("end")
        LogBuffer.error().write("missing")
        return None

    monkeypatch.setattr(worker.pipeline.metadata.source, "run", fail)
    async with asyncio.timeout(2):
        await asyncio.gather(*(worker.process_one_file((path, i, 2)) for i, path in enumerate(paths, 1)))
    assert calls == ["start", "end", "start", "end"]
    assert flags.failed_list == [(path, "missing") for path in paths]
    await production.close()
    assert not worker._file_locks
    assert flags.scrape_done == 2 and not flags.remain_list
