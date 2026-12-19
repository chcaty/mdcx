import asyncio
import os
from io import BytesIO
from pathlib import Path
from unittest.mock import AsyncMock, Mock

import pytest
from lxml import etree
from PIL import Image

from mdcx.config.enums import EmbyAction, NfoInclude, ReadMode
from mdcx.config.manager import manager
from mdcx.config.models import Config
from mdcx.config.resources import resources
from mdcx.core.actor_thumbs import KRONE, LIGHT, ActorThumbs
from mdcx.core.local_portraits import jellyfin_path
from mdcx.core.nfo import get_nfo_data, prepare_actor_thumbs, restore_missing_outline, write_nfo
from mdcx.core.portrait_sources import PortraitSources
from mdcx.models.log_buffer import LogBuffer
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
        get_json=AsyncMock(return_value=(tree, "")),
        get_text=AsyncMock(side_effect=lambda url: (pages[url], "")),
        get_content=AsyncMock(return_value=(None, "not available")),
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
    manager.config.nfo_actor_local = False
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


@pytest.mark.asyncio
async def test_parallel_portraits_and_agencies(client, tmp_path):
    pages = client.get_text.side_effect
    started = set()
    both = asyncio.Event()
    downloads = asyncio.Event()
    children = []

    async def directory(url):
        started.add(url)
        if len(started) == 2:
            both.set()
        await both.wait()
        return pages(url)

    async def image(url):
        children.append(asyncio.current_task())
        LogBuffer.log().write("portrait downloaded")
        if len(children) == 3:
            downloads.set()
        await downloads.wait()
        return _image(), ""

    client.get_text.side_effect = directory
    client.get_content.side_effect = image
    names = ["瀬戸環奈", "咲月ひな", "南日菜乃"]
    async with asyncio.timeout(3):
        paths = await ActorThumbs().local([*names, names[0]], {}, tmp_path)
    assert list(paths) == names
    assert all(Path(path).is_file() for path in paths.values())
    assert client.get_text.await_count == 2
    assert client.get_json.await_count == 1
    assert LogBuffer.log().get().count("portrait downloaded") == 3
    assert all(task not in LogBuffer.all_buffers for task in children)


@pytest.mark.asyncio
async def test_preserve_matching_nfo_only(client, tmp_path):
    data = CrawlersResult.empty()
    data.number = "OAE-320"
    video = tmp_path / "OAE-320.mp4"
    nfo = video.with_suffix(".nfo")
    await restore_missing_outline(data, video)
    assert not data.outline
    for num in ("", "T38-069", "OAE-320A", "OAE-320</num><num>T38-069"):
        nfo.write_text(f"<movie><num>{num}</num><plot>wrong</plot></movie>")
        await restore_missing_outline(data, video)
        assert not data.outline
    nfo.write_text("<movie><num>OAE-320</num><plot>old</plot><originalplot>jp</originalplot></movie>")
    await restore_missing_outline(data, video)
    assert data.outline == data.originalplot == "jp"
    assert data.outline_from == "local"
    data.outline = "new"
    await restore_missing_outline(data, video)
    assert data.outline == "new"


@pytest.mark.asyncio
async def test_restore_missing_actor_from_input_folder(client, tmp_path):
    data = CrawlersResult.empty()
    data.actors = data.all_actors = ["A", "B"]
    source = tmp_path / ".actors"
    source.mkdir()
    (source / "A.jpg").write_bytes(_image())
    (source / "B.jpg").write_bytes(b"not a picture")
    dest = tmp_path / "dest"
    dest.mkdir()
    photos = await prepare_actor_thumbs(data, dest, ActorThumbs(), tmp_path)
    assert photos == {"A": str(dest / ".actors" / "A.jpg")}
    assert Path(photos["A"]).read_bytes() == (source / "A.jpg").read_bytes()


@pytest.mark.asyncio
async def test_verified_profile_fallback_is_lazy_and_order_independent(client, tmp_path):
    photos = AsyncMock(
        return_value={
            "Alpha": "https://www.javdatabase.com/idolimages/thumb/alpha.webp",
            "Beta": "https://www.javdatabase.com/idolimages/thumb/beta.webp",
            "Other": "https://invalid.example/idolimages/thumb/other.webp",
        }
    )
    pages = client.get_text.side_effect

    def profile(url):
        if url in (KRONE, LIGHT):
            return pages(url)
        assert url.startswith("https://www.javdatabase.com/idols/")
        name = "甲" if url.endswith("/alpha/") else "乙"
        return f'<link rel="canonical" href="{url}"><p><b>JP:</b> {name} <br></p>', ""

    client.get_text.side_effect = profile
    client.get_content.return_value = (_image(), "")
    actor = ActorThumbs(photos)
    data = CrawlersResult.empty()
    assert await actor.local(["瀬戸環奈"], {}, tmp_path, movie=data)
    photos.assert_not_called()
    result = await actor.local(["乙", "丙"], {}, tmp_path, movie=data)
    assert list(result) == ["乙"] and Path(result["乙"]).is_file()
    assert client.get_content.await_args.args[0].endswith("beta.webp")
    assert client.get_text.await_count == 4
    assert await actor.local(["甲"], {}, tmp_path, movie=data)
    assert client.get_text.await_count == 4


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "page",
    [
        '<link rel="canonical" href="https://example.com/"><b>JP:</b>甲',
        '<link rel="canonical" href="{url}"><b>JP:</b>乙<p>甲</p>',
        '<link rel="canonical" href="{url}"><b>JP:</b>甲<br><b>JP:</b>乙',
    ],
)
async def test_do_not_guess_identity(client, tmp_path, page):
    photos = AsyncMock(return_value={"A": "https://www.javdatabase.com/idolimages/thumb/alpha.webp"})
    actor = ActorThumbs(photos)
    client.get_text.side_effect = lambda url: (page.format(url=url), "")
    assert not await actor.local(["甲"], {}, tmp_path, movie=CrawlersResult.empty())
    client.get_content.assert_not_called()


@pytest.mark.asyncio
async def test_mapped_profile_only_when_enabled(client, tmp_path, monkeypatch):
    movie = CrawlersResult.empty()
    photos = AsyncMock(return_value={})
    actor = ActorThumbs(photos)
    client.get_content.return_value = (_image(), "")
    monkeypatch.setattr(resources, "actor_profile", lambda name: "https://www.javdatabase.com/idols/example-name/")
    assert not await actor.local(["A"], {}, tmp_path, movie=movie)
    client.get_content.assert_not_called()
    photos.reset_mock()
    movie.query_cast_photos = True
    assert await actor.local(["A"], {}, tmp_path, movie=movie)
    photos.assert_not_called()
    client.get_content.assert_awaited_once_with("https://www.javdatabase.com/idolimages/thumb/example-name.webp")
    monkeypatch.setattr(resources, "actor_profile", lambda name: "https://www.javdatabase.com.evil.test/idols/fake/")
    assert not await actor.local(["B"], {}, tmp_path, movie=movie)
    assert client.get_content.await_count == 1


def test_existing_custom_profile_takes_priority(client, monkeypatch):
    assert resources.actor_profile("咲月ひな") == "https://www.javdatabase.com/idols/hina-satsuki/"
    custom = etree.fromstring('<actor><a jp="咲月ひな" keyword=",咲月ひな," href="https://example.test/"/></actor>')
    monkeypatch.setattr(resources, "actor_mapping_data", custom)
    assert resources.actor_profile("咲月ひな") == "https://example.test/"


def _image(fmt="JPEG"):
    buffer = BytesIO()
    Image.new("RGB", (64, 96), "blue").save(buffer, fmt)
    return buffer.getvalue()


@pytest.mark.asyncio
async def test_offline_nfo_and_docker_mapping(client, tmp_path):
    client.get_content.return_value = (_image("PNG"), "")
    data = CrawlersResult.empty()
    data.number = "OAE-320"
    data.actors = data.all_actors = ["瀬戸環奈"]
    nfo = tmp_path / "电影 & Movies" / "OAE-320.nfo"
    assert await write_nfo(FileInfo.empty(), data, nfo, nfo.parent, True)
    portrait = nfo.parent / ".actors" / "瀬戸環奈.jpg"
    with Image.open(portrait) as photo:
        assert photo.format == "JPEG" and photo.size == (64, 96)
    assert etree.parse(str(nfo)).findtext("actor/thumb") == str(portrait.absolute())
    first = portrait.read_bytes()
    manager.config.nfo_actor_local_root = str(tmp_path)
    manager.config.nfo_actor_jellyfin_root = "/media/movies"
    assert await write_nfo(FileInfo.empty(), data, nfo, nfo.parent, True)
    path = etree.parse(str(nfo)).findtext("actor/thumb")
    assert path == "/media/movies/电影 & Movies/.actors/瀬戸環奈.jpg"
    assert portrait.read_bytes() == first
    client.get_content.assert_awaited_once()
    client.get_json.assert_awaited_once()
    client.get_text.assert_not_called()


@pytest.mark.asyncio
async def test_local_library_no_network(client, tmp_path):
    manager.config.emby_on = [EmbyAction.ACTOR_PHOTO_LOCAL]
    manager.config.actor_photo_folder = str(tmp_path / "library")
    source = tmp_path / "library" / "group" / "Actor One.jpg"
    source.parent.mkdir(parents=True)
    source.write_bytes(_image())
    paths = await ActorThumbs().local(["Actor One"], {}, tmp_path)
    assert Path(paths["Actor One"]).read_bytes() == source.read_bytes()
    assert Path(paths["Actor One"]).parent == tmp_path / ".actors"
    client.get_content.assert_not_called()
    client.get_json.assert_not_called()
    client.get_text.assert_not_called()


@pytest.mark.asyncio
async def test_invalid_image_falls_back_and_replaces_corrupt_file(client, tmp_path):
    old = tmp_path / ".actors" / "咲月ひな.jpg"
    old.parent.mkdir()
    old.write_bytes(b"bad")
    client.get_content.side_effect = [(b"<html>not a photo</html>", ""), (_image(), "")]
    links = {"咲月ひな": "https://www.javdatabase.com/idolimages/thumb/one.webp"}
    assert await ActorThumbs().local(["咲月ひな"], links, tmp_path) == {"咲月ひな": str(old)}
    assert old.read_bytes() == _image()
    assert client.get_content.await_count == 2


@pytest.mark.asyncio
async def test_download_failure_keeps_actor_without_remote_thumb(client, tmp_path):
    data = CrawlersResult.empty()
    data.number = "OAE-320"
    data.actors = data.all_actors = ["瀬戸環奈"]
    data.actor_thumbs = {"瀬戸環奈": "https://untrusted.example/avatar"}
    client.get_content.return_value = (b"Forbidden", "")
    nfo = tmp_path / "movie.nfo"
    assert await write_nfo(FileInfo.empty(), data, nfo, tmp_path, True)
    xml = etree.parse(str(nfo))
    assert xml.findtext("actor/name") == "瀬戸環奈"
    assert not xml.xpath("//actor/thumb")
    assert not (tmp_path / ".actors").exists()
    client.get_content.assert_awaited_once()
    assert client.get_content.await_args.args[0].startswith("https://raw.githubusercontent.com/")


@pytest.mark.asyncio
async def test_existing_nfo_explicit_refresh(client, tmp_path):
    manager.config.main_mode = 4
    url = "https://krone-web.jp/wp-content/uploads/h.jpg"
    nfo = tmp_path / "movie.nfo"
    nfo.write_text(
        f"<movie><title>T</title><actor><name>咲月ひな</name><thumb>{url}</thumb></actor></movie>", encoding="utf-8"
    )
    data, _ = await get_nfo_data(nfo.with_suffix(".mp4"), "T38-069")
    assert data
    assert await write_nfo(FileInfo.empty(), data, nfo, tmp_path, True)
    assert etree.parse(str(nfo)).findtext("actor/thumb") == url
    client.get_content.assert_not_called()
    manager.config.read_mode = [ReadMode.READ_DOWNLOAD_AGAIN]
    client.get_content.return_value = (_image(), "")
    assert await write_nfo(FileInfo.empty(), data, nfo, tmp_path, True)
    path = etree.parse(str(nfo)).findtext("actor/thumb")
    assert Path(path).read_bytes() == _image()
    client.get_content.assert_awaited_once_with(url)


@pytest.mark.asyncio
async def test_invalid_names_cannot_escape(client, tmp_path):
    names = ["../outside", "foo/bar", r"..\bad", "C:bad", "NUL", ".", ".."]
    assert await ActorThumbs().local(names, {}, tmp_path) == {}
    client.get_json.assert_not_called()
    client.get_content.assert_not_called()


def test_map_paths(tmp_path):
    path = tmp_path / "film" / ".actors" / "actor.jpg"
    assert jellyfin_path(path, str(tmp_path), r"Z:\Movies") == r"Z:\Movies\film\.actors\actor.jpg"
    with pytest.raises(ValueError):
        jellyfin_path(path, str(tmp_path / "other"), "/data")
    with pytest.raises(ValueError):
        jellyfin_path(path, str(tmp_path), "relative")


@pytest.mark.asyncio
async def test_injected_portrait_sources_are_scoped(tmp_path):
    directory = Mock()
    directory.get_actor_data.return_value = {"jp": "Actor", "keyword": []}
    directory.u.side_effect = lambda name: tmp_path / name
    client = Mock(get_json=AsyncMock(return_value=({"Content": {"A": {"Actor.jpg": "a.jpg"}}}, "")))
    config = Config()
    config.gfriends_github = "https://github.com/example/Actors"
    sources = PortraitSources(config, directory, client)
    actor = ActorThumbs(sources=sources)
    result = await actor.resolve(["Alias"])
    root = "https://raw.githubusercontent.com/example/Actors/master"
    client.get_json.assert_awaited_once_with(root + "/Filetree.json")
    assert result == {"Alias": root + "/Content/A/a.jpg"}
    assert sources.trusted_portrait(result["Alias"])
    assert not sources.trusted_portrait("https://raw.githubusercontent.com/other/Actors/master/Content/A/a.jpg")
