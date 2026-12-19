from unittest.mock import Mock

import pytest
from PIL import Image

from mdcx.config.enums import DownloadableFile, Website
from mdcx.config.manager import manager
from mdcx.config.models import Config, FieldConfig
from mdcx.core import web
from mdcx.core.file_crawler import FileScraper
from mdcx.gen.field_enums import CrawlerResultFields as Field
from mdcx.models.enums import FileMode
from mdcx.models.types import CrawlerDebugInfo, CrawlerResponse, CrawlerResult, CrawlTask, OtherInfo


@pytest.mark.asyncio
@pytest.mark.parametrize("first", ["ok", "failed", "corrupt"])
async def test_lazy_cover_fallback_updates_url_and_source(tmp_path, monkeypatch, first):
    calls, downloads = [], []
    order = [Website.JAVBUS, Website.AVWHO, Website.XCITY]
    cfg = Config(
        website_youma=set(order),
        field_configs={
            Field.TITLE: FieldConfig(site_prority=[Website.JAVBUS]),
            Field.THUMB: FieldConfig(site_prority=order),
        },
        download_files=[DownloadableFile.THUMB],
        download_hd_pics=[],
    )
    monkeypatch.setattr(manager, "config", cfg)

    async def get(site):
        async def run(request):
            calls.append(site)
            data = CrawlerResult.empty()
            data.number = "OAE-00320" if site == Website.AVWHO else request.number
            data.title = site.value
            data.source = site.value
            data.thumb = f"https://example.test/{site.value}.jpg"
            return CrawlerResponse(CrawlerDebugInfo(), data)

        return Mock(run=run)

    async def download(url, path, folder):
        downloads.append(url)
        if len(downloads) == 1 and first != "ok":
            if first == "failed":
                return False
            path.write_bytes(b"not a photo")
        else:
            Image.new("RGB", (50, 30)).save(path)
        return True

    monkeypatch.setattr(web, "download_file_with_filepath", download)
    scraper = FileScraper(cfg, Mock(get=get))
    task = CrawlTask.empty()
    task.number = "OAE-320"
    result = await scraper.run(task, FileMode.Default)
    assert calls == [Website.JAVBUS]
    path = tmp_path / "thumb.jpg"
    assert await web.thumb_download(
        result, OtherInfo.empty(), "", tmp_path, path, scraper.thumb_candidates(task, result)
    )
    assert calls == order[: 1 if first == "ok" else 2]
    assert len(downloads) == len(calls)
    assert result.thumb_from == calls[-1].value and result.thumb == downloads[-1]
    assert result.title == "javbus"
    with Image.open(path) as image:
        image.load()
