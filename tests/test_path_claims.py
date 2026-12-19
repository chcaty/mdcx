from contextlib import ExitStack
from unittest.mock import Mock

import pytest

from mdcx.application import build_scraper
from mdcx.base.path_claims import PathBusy, PathClaims
from mdcx.core.commands import ScrapeRequest
from mdcx.core.pipeline import OutputPaths
from tests.test_batch_runtime import local_settings, make_video


def test_claims_reenter_for_same_batch_and_release_on_failure(tmp_path):
    a, b = PathClaims(), PathClaims()
    path = tmp_path / "sample.mp4"
    with pytest.raises(ValueError), a.hold(path):
        with a.hold(path):
            with pytest.raises(PathBusy), b.hold(path):
                pytest.fail("另一个批次获得了源文件")
        with pytest.raises(PathBusy), b.hold(path):
            pytest.fail("提前释放了锁")
        raise ValueError
    with b.hold(path):
        pass


@pytest.mark.asyncio
async def test_busy_source_is_not_moved_to_failed_folder(tmp_path):
    settings = local_settings(tmp_path)
    settings.config.main_mode = 1
    settings.config.failed_file_move = True
    path = make_video(tmp_path, "OAE-320")
    job = build_scraper(ScrapeRequest(paths=(path,)), settings, events=Mock())
    with PathClaims().hold(path):
        await job.run()
    assert job.flags.fail_count == 1
    ((failed, reason),) = job.flags.failed_list
    assert failed == path and str(path) in reason
    assert path.read_bytes() == b"sample"
    assert not job.flags.remain_list


@pytest.mark.asyncio
async def test_busy_poster_releases_previous_targets_before_creating_folder(tmp_path, monkeypatch):
    from mdcx.core.movie_output import MovieStorage

    folder = tmp_path / "output"
    paths = OutputPaths(
        folder,
        folder / "a.mp4",
        folder / "a.nfo",
        folder / "a-poster.jpg",
        folder / "a-thumb.jpg",
        folder / "a-fanart.jpg",
        "a",
        folder / "poster.jpg",
        folder / "thumb.jpg",
        folder / "fanart.jpg",
    )
    monkeypatch.setattr("mdcx.core.movie_output.get_output_name", lambda *args, **kwargs: paths)
    movie = Mock()
    movie.file.file_path = tmp_path / "a.mp4"
    storage = MovieStorage(Mock(), Mock(), Mock(), Mock(), PathClaims())
    other = PathClaims()
    with other.hold(paths.poster):
        with pytest.raises(PathBusy), ExitStack() as lifetime:
            await storage.prepare(movie, lifetime)
        assert not folder.exists()
        with other.hold(paths.video), other.hold(paths.nfo):
            pass
