import asyncio
from pathlib import Path
from unittest.mock import AsyncMock, Mock

import pytest

from mdcx.config.models import Config
from mdcx.core.batch_files import BatchFiles
from mdcx.core.commands import Override, ScrapeRequest, ScrapeService, UnsupportedSite
from mdcx.core.scraper import Scraper
from mdcx.models.enums import FileMode
from mdcx.models.flags import _Flags


@pytest.mark.asyncio
async def test_single_selection_is_captured_per_request(tmp_path):
    submitted = []
    service = ScrapeService(submitted.append, lambda url: (url.split("/")[0], "https://" + url), {})
    files = BatchFiles(Config(), lambda _: Mock(movie_path=tmp_path), [], Mock(), Mock(), Mock())
    for site, number in [("javbus", "OAE-320"), ("xcity", "T38-069")]:
        path = tmp_path / (number + ".mp4")
        path.touch()
        service.single(path, site + "/" + number)
    for request, site in zip(submitted, ["javbus", "xcity"], strict=True):
        assert request.mode == FileMode.Single
        _, [path] = await files.discover(request)
        task = (await files.identify(path, request.overrides[path])).crawl_task()
        assert task.website_name == site
        assert task.appoint_url == "https://" + site + "/" + path.stem
        assert task.number == path.stem


def test_retry_keeps_snapshot_and_restores_if_launch_fails():
    path = Path("video.mp4")
    pending = {path: ("OAE-320", "", "")}
    launch = Mock(side_effect=ValueError)
    service = ScrapeService(launch, Mock(), pending)
    with pytest.raises(ValueError):
        service.retry()
    assert pending[path][0] == "OAE-320"
    launch.side_effect = None
    service.retry()
    assert not pending
    request = launch.call_args.args[0]
    pending[path] = ("T38-069", "", "")
    assert request.overrides[path] == Override(number="OAE-320")
    assert request.mode == FileMode.Again


def test_no_submission_on_invalid_site_or_empty_retry():
    service = ScrapeService(Mock(), lambda url: (None, url), {})
    with pytest.raises(UnsupportedSite):
        service.single(Path("movie.mp4"), "invalid")
    service.retry()
    service.launch.assert_not_called()


@pytest.mark.asyncio
async def test_failure_drains_siblings_before_releasing_resources(tmp_path):
    started = asyncio.Event()
    order = []

    async def identify(path, override):
        if path.name == "a":
            await started.wait()
            raise ValueError("invalid input")
        try:
            started.set()
            await asyncio.Event().wait()
        finally:
            order.append("cancel")

    async def close():
        order.append("close")

    files = Mock(discover=AsyncMock(return_value=(tmp_path, [tmp_path / "a", tmp_path / "b"])), identify=identify)
    worker = Scraper(
        ScrapeRequest(),
        Mock(),
        Config(thread_number=2, thread_time=0),
        _Flags(),
        Mock(stop=False),
        files,
        AsyncMock(),
        Mock(),
        close,
    )
    async with asyncio.timeout(2):
        with pytest.raises(ValueError, match="invalid input"):
            await worker.run()
    assert order == ["cancel", "close"]


def empty_batch():
    files = Mock(discover=AsyncMock(return_value=(Path("."), [])), clean=AsyncMock())
    return Scraper(
        ScrapeRequest(),
        Mock(),
        Config(switch_on=[]),
        _Flags(),
        Mock(stop=False),
        files,
        AsyncMock(),
        Mock(),
        AsyncMock(),
    )


@pytest.mark.asyncio
async def test_cross_thread_pause_resume_and_cancellation_are_local():
    first, second = empty_batch(), empty_batch()
    first.control.pause()
    paused = asyncio.create_task(first.run())
    await asyncio.wait_for(second.run(), timeout=2)
    first.files.discover.assert_not_called()
    second.files.discover.assert_awaited_once()
    await asyncio.to_thread(first.control.resume)
    await asyncio.wait_for(paused, timeout=2)
    first.files.discover.assert_awaited_once()
    first.close.assert_awaited_once()
    first.control.cancel()
    with pytest.raises(RuntimeError):
        await first.run()

    first, second = empty_batch(), empty_batch()
    first.control.pause()
    second.control.pause()
    a, b = asyncio.create_task(first.run()), asyncio.create_task(second.run())
    await asyncio.sleep(0)
    await asyncio.to_thread(first.control.cancel)
    with pytest.raises(asyncio.CancelledError):
        await asyncio.wait_for(a, timeout=2)
    first.close.assert_awaited_once()
    first.after_batch.assert_not_called()
    assert not b.done()
    second.control.resume()
    await asyncio.wait_for(b, timeout=2)
    second.close.assert_awaited_once()


@pytest.mark.asyncio
async def test_cancel_before_start_releases_resources():
    batch = empty_batch()
    batch.control.cancel()
    with pytest.raises(asyncio.CancelledError):
        await batch.run()
    batch.close.assert_awaited_once()
    batch.files.discover.assert_not_called()


@pytest.mark.asyncio
async def test_rest_groups_drain_before_next_group():
    from mdcx.config.enums import Switch

    batch = empty_batch()
    batch.config.switch_on = [Switch.REST_SCRAPE]
    batch.config.rest_count = 2
    finished = []

    async def process(item):
        if item[1] > 2:
            assert set(finished) == {1, 2}
        await asyncio.sleep(0)
        finished.append(item[1])

    batch.process_one_file = process
    await batch._schedule([(Path(str(i)), i, 3) for i in range(1, 4)], 3)
    assert finished[-1] == 3
