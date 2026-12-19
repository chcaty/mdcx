from unittest.mock import AsyncMock

import pytest
from PIL import Image

from mdcx.config.enums import DownloadableFile as File
from mdcx.config.enums import KeepableFile, NfoInclude
from mdcx.config.manager import manager
from mdcx.config.models import Config
from mdcx.core import web
from mdcx.core.nfo import missing_nfo_fields
from mdcx.models.types import CrawlersResult, OtherInfo


@pytest.fixture(autouse=True)
def config(monkeypatch):
    monkeypatch.setattr(manager, "config", Config())


def image(path):
    Image.new("RGB", (32, 32)).save(path)


@pytest.mark.asyncio
async def test_partial_stills_and_repair(tmp_path, monkeypatch):
    manager.config.keep_files = [KeepableFile.EXTRAFANART]
    calls = []

    async def download(url, path, folder):
        calls.append(url)
        if url == "bad":
            path.write_bytes(b"html")
            return False
        image(path)
        return True

    monkeypatch.setattr("mdcx.base.web.download_file_with_filepath", download)
    monkeypatch.setattr(web, "check_url", AsyncMock(return_value=None))
    assert not await web.extrafanart_download(["bad", "second", "third"], "test", tmp_path)
    folder = tmp_path / "extrafanart"
    assert len(list(folder.iterdir())) == 2
    (folder / "fanart2.jpg").write_bytes(b"corrupt")
    calls.clear()
    assert await web.extrafanart_download(["first", "second", "third"], "test", tmp_path)
    assert sorted(calls) == ["first", "second"]
    assert len(list(folder.iterdir())) == 3
    manager.config.keep_files = []
    old = (folder / "fanart1.jpg").read_bytes()
    assert not await web.extrafanart_download(["bad"], "test", tmp_path)
    assert (folder / "fanart1.jpg").read_bytes() == old
    assert len(list(folder.iterdir())) == 3


@pytest.mark.asyncio
async def test_strict_and_optional_image_validation(tmp_path):
    manager.config.download_files = [File.THUMB, File.FANART]
    path = tmp_path / "thumb.jpg"
    image(path)
    broken = tmp_path / "fanart.jpg"
    broken.write_bytes(b"not an image")
    other = OtherInfo.empty()
    assert not await web.verify_main_images(other, path, tmp_path / "poster.jpg", broken)
    assert other.missing == ["fanart"] and broken.read_bytes() == b"not an image"
    manager.config.download_files.append(File.IGNORE_PIC_FAIL)
    other = OtherInfo.empty()
    assert await web.verify_main_images(other, path, tmp_path / "poster.jpg", broken)
    assert other.missing == ["fanart"]


def test_nfo_completeness_only_for_enabled_fields():
    data = CrawlersResult.empty()
    data.actors = data.all_actors = ["A", "B"]
    manager.config.nfo_include_new = [NfoInclude.ACTOR, NfoInclude.PLOT_]
    assert missing_nfo_fields(data, {"A": "path"}) == ["简介", "头像 1/2"]
    manager.config.nfo_include_new = []
    assert not missing_nfo_fields(data, {})
