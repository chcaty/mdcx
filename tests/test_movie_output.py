from unittest.mock import AsyncMock

import pytest

from mdcx.config.extend import resolve_movie_paths
from mdcx.config.models import Config
from mdcx.core import existing_files


def test_output_paths_follow_config_and_source(tmp_path):
    config = Config()
    config.media_path = ""
    config.folders = ["ignore"]
    config.success_output_folder = "done/end_folder_name/first_folder_name"
    source = tmp_path / "series" / "T38-069.mp4"
    paths = resolve_movie_paths(config, tmp_path, source)
    assert paths.success_folder == tmp_path / "done" / tmp_path.name / "series"
    assert paths.ignore_dirs == [tmp_path / "ignore"]


@pytest.fixture
def images(tmp_path):
    return tuple(tmp_path / name for name in ("target.jpg", "named.jpg", "old.jpg", "thumb.jpg"))


async def reuse(images, downloaded=None, previous=None):
    return await existing_files._reuse_image(
        *images, downloaded, previous, case_sensitive_named=False, case_sensitive_others=False
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("first", [0, 1, 2, 3])
async def test_existing_image_precedence(images, first):
    for path in images[first:]:
        path.write_bytes(path.name.encode())
    target = images[0]
    assert await reuse(images) == (target, target)
    assert target.read_bytes() == images[first].name.encode()
    assert not any(p.exists() for p in images[1:])


@pytest.mark.asyncio
async def test_failed_move_keeps_all_copies(images, monkeypatch):
    monkeypatch.setattr(existing_files, "move_file_async", AsyncMock(return_value=(False, "locked")))
    for path in images[1:]:
        path.write_bytes(b"original")
    assert await reuse(images) == (None, None)
    assert all(p.read_bytes() == b"original" for p in images[1:])


@pytest.mark.asyncio
async def test_shared_image_deferred_to_download_step(images, tmp_path):
    other = tmp_path / "other-part.jpg"
    other.write_bytes(b"shared")
    assert await reuse(images, downloaded=other) == (None, images[0])
    assert not images[0].exists()
    assert await reuse(images, previous=other) == (None, other)
    assert images[0].read_bytes() == other.read_bytes()
