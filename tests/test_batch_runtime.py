import asyncio
from unittest.mock import AsyncMock, Mock

import pytest

from mdcx.base.file import pic_some_deal
from mdcx.base.number import deal_actor_more
from mdcx.base.web import download_file_with_filepath
from mdcx.config.extend import get_movie_path_setting
from mdcx.config.models import Config
from mdcx.core.artwork_context import ArtworkContext
from mdcx.models.flags import _Flags
from mdcx.runtime import BatchRuntime, current_events, current_runtime


@pytest.mark.asyncio
async def test_context_isolated_in_tasks_and_threads_and_restored_on_error(tmp_path):
    original = current_runtime()
    ready = asyncio.Barrier(2)

    async def run(label, limit):
        folder = tmp_path / label
        config = Config(media_path=str(folder), actor_name_max=limit, actor_name_more="...")
        deps = BatchRuntime(config, Mock(), folder, Mock(), _Flags(), Mock())
        with deps.activate():
            await ready.wait()
            assert (await asyncio.to_thread(get_movie_path_setting)).movie_path == folder
            assert current_events() is deps.events
            assert ArtworkContext.current().flags is deps.flags
            with pytest.raises(ValueError), original.activate():
                assert current_events() is original.events
                raise ValueError()
            return await asyncio.to_thread(deal_actor_more, "A,B,C")

    assert await asyncio.gather(run("a", 1), run("b", 2)) == ["A...", "A,B..."]
    assert current_runtime().config is original.config


@pytest.mark.asyncio
async def test_picture_reuse_uses_own_flags_and_downloader(tmp_path):
    config = Config(download_files=[], keep_files=[])
    flags = _Flags()
    flags.file_done_dic["OAE-320"] = {"thumb": None}
    client = Mock(download=AsyncMock(return_value=True))
    deps = BatchRuntime(config, Mock(async_client=client), tmp_path, Mock(), flags, Mock())
    fanart = tmp_path / "fanart.jpg"
    fanart.touch()
    with deps.activate():
        await pic_some_deal("OAE-320", tmp_path / "thumb.jpg", fanart)
        assert flags.file_done_dic["OAE-320"]["thumb"] == fanart
        assert await download_file_with_filepath("https://test.invalid/a.jpg", tmp_path / "a.jpg", tmp_path)
        client.download.assert_awaited_once()


def local_settings(root):
    from mdcx.application import Snapshot
    from mdcx.config.enums import NoEscape

    root.mkdir(exist_ok=True)
    return Snapshot(
        Config(
            media_path=str(root),
            main_mode=4,
            read_mode=[],
            file_size=0,
            thread_time=0,
            del_empty_folder=False,
            no_escape=[NoEscape.RECORD_SUCCESS_FILE],
            emby_on=[],
            actor_photo_kodi_auto=False,
            switch_on=[],
        ),
        root,
    )


def make_video(root, number):
    path = root / f"{number}.mp4"
    path.write_bytes(b"sample")
    path.with_suffix(".nfo").write_text(
        f"<movie><num>{number}</num><title>Local {number}</title></movie>", encoding="utf8"
    )
    return path


@pytest.mark.asyncio
async def test_parallel_workers_with_same_number_keep_distinct_state(tmp_path):
    from mdcx.application import build_scraper
    from mdcx.core.commands import ScrapeRequest
    from mdcx.models.flags import Flags

    original = (Flags.scrape_done, Flags.succ_count, Flags.remain_list.copy())
    items = []
    barrier = asyncio.Barrier(2)

    def probe(worker, check):
        async def wrapped(path, minimum):
            await barrier.wait()
            assert current_runtime() is worker.runtime
            assert await asyncio.to_thread(current_runtime) is worker.runtime
            return await check(path, minimum)

        return wrapped

    for label in ("a", "b"):
        settings = local_settings(tmp_path / label)
        path = make_video(settings.data_folder, "OAE-320")
        worker = build_scraper(ScrapeRequest(paths=(path,)), settings, events=Mock())
        worker.pipeline.check = probe(worker, worker.pipeline.check)
        assert worker.config is not settings.config
        assert worker.config.field_configs is not settings.config.field_configs
        settings.config.media_path = "other"
        settings.config.main_mode = 1
        settings.config.no_escape.clear()
        items.append(worker)
    a, b = items
    assert a.flags is not b.flags
    assert a.runtime.computed.async_client is not b.runtime.computed.async_client
    assert a.runtime.computed.llm_client is not b.runtime.computed.llm_client
    assert a.runtime.resources is not b.runtime.resources
    assert a.runtime.resources.actor_mapping_data is not b.runtime.resources.actor_mapping_data
    assert a.files.history.checkpoint != b.files.history.checkpoint
    async with asyncio.timeout(10):
        await asyncio.gather(a.run(), b.run())
    for worker in items:
        (path,) = worker.request.paths
        assert worker.flags.succ_count == 1 and not worker.flags.failed_list
        assert worker.flags.success_list == {path}
        assert worker.files.history.success_path.read_text("utf8").strip() == str(path)
        assert worker.events.show_list_name.call_args.args[1].file_info.file_path == path
        assert worker.runtime.computed.llm_client.client.is_closed()
        assert worker.config.media_path == str(path.parent)
    assert (Flags.scrape_done, Flags.succ_count, Flags.remain_list) == original


@pytest.mark.asyncio
async def test_service_handles_do_not_cancel_other_jobs(tmp_path):
    from mdcx.application import create_service
    from mdcx.utils import executor

    settings = local_settings(tmp_path)
    first = make_video(tmp_path, "OAE-320")
    second = make_video(tmp_path, "T38-069")
    events = []

    def factory(identifier):
        event = Mock()
        events.append(event)
        return event

    service = create_service(settings, event_factory=factory)
    settings.config.thread_time = 10
    a = service.start([first, second])
    a.pause()
    settings.config.thread_time = 0
    b = service.start([second])
    unrelated = executor.submit(asyncio.sleep(0.1, result=42))
    try:
        await asyncio.wait_for(asyncio.wrap_future(b.future), 10)
        assert b.flags.succ_count == 1
        assert a.flags is not b.flags
        assert not a.future.done()
        assert service.state is b.flags
        assert a.id != b.id
    finally:
        a.cancel()
    with pytest.raises(asyncio.CancelledError):
        await asyncio.wait_for(asyncio.wrap_future(a.future), 5)
    assert await asyncio.wrap_future(unrelated) == 42
    assert events[0] is not events[1]
    assert b.flags.succ_count == 1


@pytest.mark.asyncio
async def test_background_retry_uses_parent_snapshot_but_fresh_flags(tmp_path):
    from threading import Event

    from mdcx.application import create_service
    from mdcx.models.enums import FileMode

    settings = local_settings(tmp_path)
    file = make_video(tmp_path, "OAE-320")
    entered, release = Event(), Event()
    events = []

    def first_progress(*args):
        entered.set()
        assert release.wait(8)

    def factory(identifier):
        event = Mock()
        if not events:
            event.set_main_info.side_effect = first_progress
        events.append(event)
        return event

    service = create_service(settings, event_factory=factory)
    first = service.start([file])
    try:
        assert await asyncio.to_thread(entered.wait, 4)
        service.queue(file, ("OAE-320", "", ""))
        settings.config.main_mode = 1
        settings.config.media_path = "elsewhere"
    finally:
        release.set()
    await asyncio.wait_for(asyncio.wrap_future(first.future), 10)
    retry = service.current
    assert retry is not None and retry.id != first.id
    await asyncio.wait_for(asyncio.wrap_future(retry.future), 10)
    assert retry.flags is not first.flags
    assert retry.flags.file_mode == FileMode.Again
    assert first.flags.succ_count == retry.flags.succ_count == 1
    assert not first.flags.again_dic
    assert retry.history.config.main_mode == 4 and retry.history.config.media_path == str(tmp_path)
