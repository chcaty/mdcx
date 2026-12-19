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
