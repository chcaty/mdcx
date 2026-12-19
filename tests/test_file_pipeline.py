import asyncio
from unittest.mock import AsyncMock, Mock

import pytest

from mdcx.config.enums import ReadMode, Switch
from mdcx.config.models import Config
from mdcx.core.pipeline import FilePipeline, FilePolicy, Movie, Output, OutputPaths
from mdcx.models.enums import FileMode
from mdcx.models.types import CrawlersResult, FileInfo, OtherInfo


def build(tmp_path, **config):
    file = FileInfo.empty()
    file.file_path = tmp_path / "T38-069.mp4"
    file.number = "T38-069"
    data = CrawlersResult.empty()
    data.number = file.number
    paths = OutputPaths(
        tmp_path,
        tmp_path / "organized.mp4",
        tmp_path / "movie.nfo",
        tmp_path,
        tmp_path,
        tmp_path,
        "organized",
        tmp_path,
        tmp_path,
        tmp_path,
    )
    out = Output(paths, OtherInfo.empty(), file.file_path, tmp_path, tmp_path)
    metadata = Mock(
        fetch=AsyncMock(side_effect=lambda f, mode, update: Movie(f, data, f.number, update, True)), prepare=AsyncMock()
    )
    nfo = Mock(
        read=AsyncMock(return_value=(data, out.other)),
        portraits=AsyncMock(return_value={}),
        write=AsyncMock(return_value=True),
    )
    store = Mock(
        prepare=AsyncMock(return_value=out),
        move=AsyncMock(return_value=True),
        reconcile=AsyncMock(return_value=(True, True)),
        record=AsyncMock(),
        finish=AsyncMock(),
    )
    return (
        FilePipeline(
            FilePolicy.from_config(Config(**config)),
            AsyncMock(return_value=True),
            metadata,
            store,
            nfo,
            AsyncMock(return_value=True),
        ),
        file,
        out,
    )


@pytest.mark.asyncio
async def test_read_only_never_starts_crawler_or_moves(tmp_path):
    pipeline, file, out = build(tmp_path, main_mode=4, read_mode=[])
    data, existing = await pipeline.run(file, FileMode.Default)
    assert data and existing is out.other
    pipeline.metadata.fetch.assert_not_called()
    pipeline.storage.move.assert_not_called()
    pipeline.storage.record.assert_awaited_once_with(file.file_path, file.file_path)
    pipeline.nfo.read.return_value = None, None
    assert await pipeline.run(file, FileMode.Default) == (None, None)
    pipeline.metadata.fetch.assert_not_called()


@pytest.mark.asyncio
async def test_read_update_without_images(tmp_path):
    pipeline, file, out = build(tmp_path, main_mode=4, read_mode=[ReadMode.HAS_NFO_UPDATE, ReadMode.READ_UPDATE_NFO])
    await pipeline.run(file, FileMode.Default)
    pipeline.metadata.fetch.assert_not_called()
    pipeline.artwork.assert_not_called()
    pipeline.nfo.write.assert_awaited_once()
    pipeline.nfo.portraits.assert_awaited_once()


@pytest.mark.asyncio
async def test_read_missing_can_recover_online(tmp_path):
    pipeline, file, out = build(tmp_path, main_mode=4, read_mode=[ReadMode.NO_NFO_SCRAPE])
    pipeline.nfo.read.return_value = None, None
    data, _ = await pipeline.run(file, FileMode.Default)
    assert data and data.number == file.number
    pipeline.metadata.fetch.assert_awaited_once()
    pipeline.artwork.assert_awaited_once()


@pytest.mark.asyncio
async def test_sort_and_cleanup_order_preserves_original_record(tmp_path):
    pipeline, file, out = build(tmp_path, main_mode=2, switch_on=[Switch.SORT_DEL])
    calls = []

    async def move(movie, output, *, sort_only):
        assert sort_only
        calls.append("move")
        file.file_path = output.paths.video
        return True

    pipeline.storage.move.side_effect = move
    pipeline.storage.reconcile.side_effect = lambda *args: calls.append("clean")
    await pipeline.run(file, FileMode.Default)
    assert calls == ["move", "clean"]
    pipeline.storage.record.assert_awaited_once_with(out.source_path, out.paths.video)
    pipeline.nfo.write.assert_not_called()
    pipeline.artwork.assert_not_called()
    pipeline.storage.finish.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize("stage", ["input", "fetch", "prepare", "write", "move"])
async def test_failure_stops_before_recording(tmp_path, stage):
    flow, file, _ = build(tmp_path)
    if stage == "input":
        flow.check.return_value = False
    if stage == "fetch":
        flow.metadata.fetch.side_effect = None
        flow.metadata.fetch.return_value = None
    if stage == "prepare":
        flow.storage.prepare.return_value = None
    if stage == "write":
        flow.nfo.write.return_value = False
    if stage == "move":
        flow.storage.move.return_value = False
    assert await flow.run(file, FileMode.Default) == (None, None)
    if stage != "move":
        flow.storage.move.assert_not_called()
    flow.storage.record.assert_not_called()
    flow.storage.finish.assert_not_called()


@pytest.mark.asyncio
async def test_artwork_failure_cancels_and_joins_portraits(tmp_path):
    pipeline, file, _ = build(tmp_path)
    started, closed = asyncio.Event(), asyncio.Event()

    async def portraits(*args):
        started.set()
        try:
            await asyncio.Event().wait()
        finally:
            closed.set()

    async def fail(*args):
        await started.wait()
        return False

    pipeline.nfo.portraits.side_effect = portraits
    pipeline.artwork.side_effect = fail
    async with asyncio.timeout(2):
        assert await pipeline.run(file, FileMode.Default) == (None, None)
    assert closed.is_set()
    pipeline.nfo.write.assert_not_called()
    pipeline.storage.move.assert_not_called()
