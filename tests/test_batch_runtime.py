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
