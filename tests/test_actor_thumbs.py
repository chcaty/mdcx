import asyncio
import os
from unittest.mock import AsyncMock, Mock

import pytest
from lxml import etree

from mdcx.config.enums import EmbyAction, NfoInclude
from mdcx.config.manager import manager
from mdcx.config.models import Config
from mdcx.config.resources import resources
from mdcx.core.actor_thumbs import KRONE, LIGHT, ActorThumbs
from mdcx.core.nfo import get_nfo_data, write_nfo
from mdcx.models.types import CrawlersResult, FileInfo


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setattr(manager, "config", Config())
    monkeypatch.setattr(resources, "u", lambda name: tmp_path / name)
    monkeypatch.setattr(resources, "actor_mapping_data", None)
    tree = {"Content": {"A": {"瀬戸環奈.jpg": "photo.jpg?t=1&v=2"}}}
    pages = {
        KRONE: '<div class="model_item"><div class="model_item_title">咲月 ひな</div>'
        '<a class="model_thumb"><img src="/wp-content/uploads/h.jpg"></a></div>',
        LIGHT: '<a href="../talent/m.html"><div class="photo"><img src="../img/talent/m.jpg"></div>'
        '<div class="name"><p class="main">南日菜乃</p></div></a>',
    }
    client = Mock(
        get_json=AsyncMock(return_value=(tree, "")), get_text=AsyncMock(side_effect=lambda url: (pages[url], ""))
    )
    monkeypatch.setattr(manager.computed, "async_client", client)
    return client


@pytest.mark.asyncio
async def test_index_shared_and_lazy(client):
    portraits = ActorThumbs()
    assert await portraits.resolve(["瀬戸環奈"])
    client.get_text.assert_not_called()
    a, b = await asyncio.gather(portraits.resolve(["咲月ひな"]), portraits.resolve(["南日菜乃", "未知"]))
    assert a == {"咲月ひな": "https://krone-web.jp/wp-content/uploads/h.jpg"}
    assert b == {"南日菜乃": "https://lightpro.jp/img/talent/m.jpg"}
    assert client.get_text.await_count == 2
    assert client.get_json.await_count == 1


@pytest.mark.asyncio
async def test_nfo_roundtrip(client, tmp_path):
    data = CrawlersResult.empty()
    data.number = "OAE-320"
    data.title = "Test"
    data.actors = data.all_actors = ["瀬戸環奈", "未知"]
    nfo = tmp_path / "movie.nfo"
    assert await write_nfo(FileInfo.empty(), data, nfo, tmp_path, True)
    xml = etree.parse(str(nfo))
    url = "https://raw.githubusercontent.com/gfriends/gfriends/master/Content/A/photo.jpg?t=1&v=2"
    assert xml.xpath("//actor/thumb/text()") == [url]
    assert xml.xpath("//actor/name/text()") == data.actors
    restored, _ = await get_nfo_data(nfo.with_suffix(".mp4"), data.number)
    assert restored and restored.actor_thumbs == {"瀬戸環奈": url}


@pytest.mark.asyncio
async def test_cache_and_offline(client, tmp_path):
    client.get_json.return_value = (None, "timeout")
    url = "https://raw.githubusercontent.com/gfriends/gfriends/master/Content/A/test.jpg"
    (tmp_path / "gfriends.json").write_text('{"Name.jpg":"' + url + '"}', encoding="utf-8")
    assert await ActorThumbs().resolve(["Name"]) == {"Name": url}
    client.get_text.assert_not_called()


@pytest.mark.asyncio
async def test_reuse_fresh_and_stale_cache(client, tmp_path):
    names = ["瀬戸環奈", "咲月ひな", "南日菜乃"]
    expected = await ActorThumbs().resolve(names)
    assert len(expected) == 3
    client.get_json.reset_mock()
    client.get_text.reset_mock()
    client.get_json.side_effect = TimeoutError()
    client.get_text.side_effect = TimeoutError()
    assert await ActorThumbs().resolve(names) == expected
    client.get_json.assert_not_called()
    client.get_text.assert_not_called()
    for cache in tmp_path.glob("nfo-*.json"):
        os.utime(cache, (1, 1))
    assert await ActorThumbs().resolve(names) == expected
    client.get_json.assert_awaited_once()
    assert client.get_text.await_count == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["local", "disabled", "read", "fail"])
async def test_optional_avatars(client, tmp_path, mode):
    data = CrawlersResult.empty()
    data.number = "OAE-320"
    data.actors = data.all_actors = ["瀬戸環奈"]
    nfo = tmp_path / "movie.nfo"
    if mode == "local":
        manager.config.emby_on = [EmbyAction.ACTOR_PHOTO_LOCAL]
    elif mode == "disabled":
        manager.config.nfo_include_new.remove(NfoInclude.ACTOR)
    elif mode == "read":
        manager.config.main_mode = 4
    else:
        client.get_json.side_effect = TimeoutError()
        client.get_text.side_effect = TimeoutError()
    assert await write_nfo(FileInfo.empty(), data, nfo, tmp_path, True)
    xml = etree.parse(str(nfo))
    assert not xml.xpath("//actor/thumb")
    assert bool(xml.xpath("//actor/name")) == (mode != "disabled")
    assert client.get_json.await_count == (1 if mode == "fail" else 0)
