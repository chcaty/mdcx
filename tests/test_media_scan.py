from unittest.mock import Mock

import pytest

from mdcx.base.history import ScrapeHistory
from mdcx.base.media_scan import MediaScanner
from mdcx.config.enums import CleanAction, NoEscape, Switch
from mdcx.config.models import Config
from mdcx.models.enums import FileMode
from mdcx.models.flags import _Flags


@pytest.mark.asyncio
async def test_scan_filters_on_disk_and_respects_history(tmp_path):
    config = Config(no_escape=[NoEscape.SKIP_SUCCESS_FILE], media_type=[".mp4"], clean_enable=[])
    flags = _Flags(success_list={tmp_path / "done.mp4"})
    scanner = MediaScanner(config, flags, Mock(), Mock(), Mock())
    for folder in ("excluded", "behind the scenes", "skip-me"):
        sub = tmp_path / folder
        sub.mkdir()
        (sub / "ignored.mp4").touch()
    (tmp_path / "skip-me" / ".ignore").touch()
    for name in (
        "done.mp4",
        "OAE-320.MP4",
        "T38-069.mp4",
        ".hidden.mp4",
        "movie-trailer.mp4",
        "theme_video.mp4",
        "abc.nfo",
    ):
        (tmp_path / name).touch()
    result = await scanner.discover(FileMode.Default, tmp_path, [tmp_path / "excluded"])
    assert result == [tmp_path / "OAE-320.MP4", tmp_path / "T38-069.mp4"]
    scanner.remove.assert_not_called()
    scanner.should_clean.assert_not_called()


@pytest.mark.asyncio
async def test_scan_delegates_cleanup(tmp_path):
    remove = Mock(return_value=(True, ""))
    scanner = MediaScanner(
        Config(clean_enable=[CleanAction.AUTO_CLEAN]), _Flags(), Mock(), lambda path, name, ext: ext == ".tmp", remove
    )
    path = tmp_path / "sample.tmp"
    path.touch()
    assert await scanner.collect([], [".mp4"], tmp_path) == []
    remove.assert_called_once_with(path)
    assert path.exists()


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", [0, 1, 2])
async def test_records_source_for_links_and_target_for_move(tmp_path, mode):
    source, target = tmp_path / "OAE-320.mp4", tmp_path / "out" / "OAE-320.mp4"
    flags = _Flags(can_save_remain=True, remain_list=[source])
    config = Config(soft_link=mode, no_escape=[NoEscape.RECORD_SUCCESS_FILE], switch_on=[Switch.REMAIN_TASK])
    history = ScrapeHistory(config, flags, Mock(), tmp_path)
    await history.record(source, target)
    history.save_remaining()
    expected = source if mode else target
    assert (tmp_path / "success.txt").read_text("utf8").splitlines() == [str(expected)]
    assert (tmp_path / "remain.txt").read_text("utf8").splitlines() == [str(source)]
    assert not flags.can_save_remain


@pytest.mark.asyncio
async def test_relative_link_checked_in_containing_folder(tmp_path, monkeypatch):
    path = tmp_path / "linked.mp4"
    path.touch()
    cls = type(path)
    monkeypatch.setattr(cls, "is_symlink", lambda current: current == path)
    monkeypatch.setattr(cls, "readlink", lambda current: cls("relative-target.mp4"))
    remove = Mock(return_value=(True, ""))
    scanner = MediaScanner(
        Config(no_escape=[NoEscape.CHECK_SYMLINK], clean_enable=[]), _Flags(), Mock(), Mock(), remove
    )
    assert await scanner.collect([], [".mp4"], tmp_path) == [path]
    remove.assert_not_called()
    monkeypatch.setattr(cls, "exists", lambda current: current != path)
    assert await scanner.collect([], [".mp4"], tmp_path) == []
    remove.assert_called_once_with(path)
