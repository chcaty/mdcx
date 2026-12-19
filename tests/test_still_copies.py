from pathlib import Path

import pytest
from PIL import Image

from mdcx.base.image import extrafanart_copy2, extrafanart_extras_copy, sync_stills
from mdcx.config.enums import DownloadableFile as File
from mdcx.config.manager import manager
from mdcx.config.models import Config


def test_migrate_only_old_defaults_once():
    defaults = Config().download_files
    copies = [File.EXTRAFANART_COPY, File.EXTRAFANART_EXTRAS]
    assert File.EXTRAFANART in defaults and not set(defaults).intersection(copies)
    old = {"download_files": [x.value for x in [*defaults, *copies]]}
    Config.update(old)
    assert old["download_files"] == defaults
    old["download_files"].extend(copies)
    Config.update(old)
    assert old["download_files"] == [*defaults, *copies]
    custom = {"download_files": [File.THUMB, *copies]}
    Config.update(custom)
    assert custom["download_files"] == [File.THUMB, *copies]


@pytest.fixture
def still(tmp_path, monkeypatch):
    monkeypatch.setattr(manager, "config", Config(keep_files=[]))
    source = tmp_path / "extrafanart"
    source.mkdir()
    image = source / "fanart1.jpg"
    Image.new("RGB", (16, 16)).save(image)
    (source / "note.txt").write_text("leave alone")
    return image


@pytest.mark.asyncio
async def test_preserve_videos_and_copy_images_only(tmp_path, still):
    dest = tmp_path / "behind the scenes"
    dest.mkdir()
    video = dest / "fanart1.mp4"
    video.write_bytes(b"video")
    copy = tmp_path / manager.config.extrafanart_folder
    copy.mkdir()
    user_file = copy / "other.jpg"
    user_file.write_bytes(b"photo")
    await extrafanart_copy2(tmp_path)
    await extrafanart_extras_copy(tmp_path)
    assert list(dest.iterdir()) == [video]
    assert list(copy.iterdir()) == [user_file]
    manager.config.download_files.extend([File.EXTRAFANART_COPY, File.EXTRAFANART_EXTRAS])
    await extrafanart_copy2(tmp_path)
    await extrafanart_extras_copy(tmp_path)
    assert (copy / "1.jpg").read_bytes() == still.read_bytes()
    assert (dest / still.name).read_bytes() == still.read_bytes()
    assert not (dest / "note.txt").exists()
    assert sync_stills(tmp_path, dest, numbered=False, remove=True) == 1
    assert sync_stills(tmp_path, copy, numbered=True, remove=True) == 1
    assert video.read_bytes() == b"video"
    assert user_file.read_bytes() == b"photo"
    assert still.exists()


def test_no_hardlink_support_or_overwrite(tmp_path, still, monkeypatch):
    def unsupported(*args):
        raise OSError

    monkeypatch.setattr(Path, "hardlink_to", unsupported)
    dest = tmp_path / "other"
    assert sync_stills(tmp_path, dest, numbered=True) == 1
    copy = dest / "1.jpg"
    assert copy.read_bytes() == still.read_bytes()
    copy.write_bytes(b"user photo")
    assert sync_stills(tmp_path, dest, numbered=True) == 0
    assert sync_stills(tmp_path, dest, numbered=True, remove=True) == 0
    assert copy.read_bytes() == b"user photo"
    assert sync_stills(tmp_path, still.parent, numbered=True, remove=True) == 0
    assert sync_stills(tmp_path, tmp_path.parent, numbered=False) == 0
