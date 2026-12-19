import asyncio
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


@pytest.mark.asyncio
async def test_concurrent_history_merge_and_separate_checkpoints(tmp_path):
    config = Config(no_escape=[NoEscape.RECORD_SUCCESS_FILE], switch_on=[Switch.REMAIN_TASK])

    def create(name):
        flags = _Flags(can_save_remain=True, remain_list=[tmp_path / f"{name}.mp4"])
        history = ScrapeHistory(config, flags, Mock(), tmp_path, tmp_path / "remaining" / f"{name}.txt")
        history.load()
        return history

    a, b = create("a"), create("b")
    first, second = tmp_path / "OAE-320.mp4", tmp_path / "T38-069.mp4"
    await asyncio.gather(a.record(first, first), b.record(second, second))
    await asyncio.gather(a.record(), b.record())
    assert a.flags.success_list == {first}
    assert b.flags.success_list == {second}
    assert create("next").flags.success_list == {first, second}
    await asyncio.gather(asyncio.to_thread(a.save_remaining), asyncio.to_thread(b.save_remaining))
    assert a.checkpoint.read_text("utf8").strip() == str(tmp_path / "a.mp4")
    assert b.checkpoint.read_text("utf8").strip() == str(tmp_path / "b.mp4")
    a.flags.remain_list.clear()
    a.flags.can_save_remain = True
    a.save_remaining()
    assert not a.checkpoint.read_text("utf8")
    assert b.checkpoint.read_text("utf8").strip() == str(tmp_path / "b.mp4")


@pytest.mark.asyncio
async def test_flush_does_not_restore_manually_cleared_snapshot(tmp_path):
    config = Config(no_escape=[NoEscape.RECORD_SUCCESS_FILE])
    first, second = tmp_path / "old.mp4", tmp_path / "new.mp4"
    history = ScrapeHistory(config, _Flags(), Mock(), tmp_path)
    editor = ScrapeHistory(config, _Flags(), Mock(), tmp_path)
    editor.replace({first})
    history.load()
    editor.replace(set())
    await history.record(second, second)
    await history.record()
    editor.load()
    assert editor.flags.success_list == {second}
