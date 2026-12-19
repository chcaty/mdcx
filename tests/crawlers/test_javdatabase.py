from unittest.mock import AsyncMock, Mock

import pytest
from lxml import etree

from mdcx.config.enums import Website
from mdcx.config.extend import deal_url
from mdcx.config.manager import manager
from mdcx.config.models import Config
from mdcx.core.file_crawler import FileScraper
from mdcx.core.nfo import get_nfo_data, write_nfo
from mdcx.crawler import CrawlerProvider
from mdcx.crawlers import get_crawler
from mdcx.crawlers.javdatabase import JavDatabaseCrawler
from mdcx.models.enums import FileMode
from mdcx.models.types import CrawlerInput, CrawlTask, FileInfo

PAGE = """
<body>
<h1>T38-069 - Example</h1>
<b>Title:</b> Example <b>JAV Series:</b> Series
<b>DVD ID:</b> T38-069 <b>Content ID:</b> 55t3800069
<b>Release Date:</b> 2026-08-10 <b>Runtime:</b> 158 min.
<b>Studio:</b> <a>TMA</a> <b>Director:</b>
<b>Idol(s)/Actress(es):</b>
<img alt="Actor One" data-src="/idolimages/thumb/one.webp">Actor One
<img alt="Actor Two" src="/idolimages/thumb/default.webp">Actor Two
<img alt="Actor Three" src="https://other.site/idolimages/thumb/three.webp">Actor Three
<b>Favorite:</b> Favorite
<p>T38-069 is a movie by TMA</p>
<img alt="Unrelated" src="/idolimages/thumb/other.webp">Unrelated
</body>
"""


@pytest.mark.asyncio
async def test_javdatabase_merge_and_nfo(monkeypatch, tmp_path):
    assert get_crawler(Website.JAVDATABASE) is JavDatabaseCrawler
    config = Config(website_youma={Website.JAVDATABASE}, nfo_actor_local=False)
    monkeypatch.setattr(manager, "config", config)
    client = Mock(get_text=AsyncMock(return_value=(PAGE, "")))
    provider = CrawlerProvider(config, client)
    task = CrawlTask.empty()
    task.number = "T38-069"
    try:
        data = await FileScraper(config, provider).run(task, FileMode.Default)
    finally:
        await provider.close()
    detail = "https://www.javdatabase.com/movies/t38-069/"
    assert client.get_text.await_count == 1 and client.get_text.await_args.args == (detail,)
    assert deal_url(detail) == ("javdatabase", detail)
    assert data and data.title == "Example" and data.number == task.number
    assert data.fanza_id == "55t3800069"
    assert data.studio == "TMA" and data.runtime == "158" and data.release == "2026-08-10"
    assert not data.outline and not data.originalplot
    assert data.actors == ["Actor One", "Actor Two", "Actor Three"]
    assert data.actor_thumbs == {"Actor One": "https://www.javdatabase.com/idolimages/thumb/one.webp"}
    nfo = tmp_path / "sample.nfo"
    portraits = Mock(resolve=AsyncMock(return_value={}))
    assert await write_nfo(FileInfo.empty(), data, nfo, tmp_path, True, portraits)
    xml = etree.parse(str(nfo))
    assert xml.xpath("//actor[1]/thumb/text()") == [data.actor_thumbs["Actor One"]]
    assert xml.xpath('//uniqueid[@type="fanza"]/text()') == ["55t3800069"]
    restored, _ = await get_nfo_data(nfo.with_suffix(".mp4"), task.number)
    assert restored and restored.fanza_id == data.fanza_id


@pytest.mark.asyncio
@pytest.mark.parametrize("code", ["T38-069A", "T38-070", ""])
async def test_wrong_dvd_id(code):
    task = CrawlerInput.empty()
    task.number = "T38-069"
    page = PAGE.replace("DVD ID:</b> T38-069", f"DVD ID:</b> {code}")
    client = Mock(get_text=AsyncMock(return_value=(page, "")))
    result = await JavDatabaseCrawler(client).run(task)
    assert result.data is None and "DVD ID" in str(result.debug_info.error)


def test_upgrade_field_priorities():
    data = Config().model_dump(mode="json")
    data["website_youma"].remove("javdatabase")
    fields = data["field_configs"]
    for field in fields.values():
        field["site_prority"] = [s for s in field["site_prority"] if s != "javdatabase"]
    fields["runtime"]["site_prority"] = ["javbus"]
    assert Config.update(data)
    assert fields["actors"]["site_prority"][-1] == "javdatabase"
    assert fields["runtime"]["site_prority"] == ["javbus"]
    assert "javdatabase" not in fields["outline"]["site_prority"]
    assert not Config.update(data)


CARD = """
<div class="card-body">
<p class="pcard"><a href="/movies/t38-069/">T38-069</a></p>
<div class="movie-cover-thumb"><img src="/covers/thumb/55/55t3800069ps.webp"></div>
<div class="mt-auto"><a href="/movies/t38-069/">Example</a> 2026-08-10 </div>
<a href="/studios/tma/">TMA</a>
</div>
"""


@pytest.mark.asyncio
async def test_javdatabase_public_search_after_forbidden():
    wrong = CARD.replace("T38-069", "T38-069A").replace("Example", "Wrong")
    client = Mock(get_text=AsyncMock(side_effect=[(None, "HTTP 403"), (f"<main>{wrong}{CARD}</main>", "")]))
    task = CrawlerInput.empty()
    task.number = "T38-00069"
    result = await JavDatabaseCrawler(client).run(task)
    data = result.data
    assert data and data.title == "Example" and data.number == "T38-069"
    assert data.release == "2026-08-10" and data.studio == "TMA"
    assert data.fanza_id == "55t3800069" and data.poster.endswith("/55t3800069ps.webp")
    assert data.external_id == "https://www.javdatabase.com/movies/t38-069/"
    assert not data.actors and not data.outline
    assert result.debug_info.search_urls == ["https://www.javdatabase.com/?s=T38-069"]


@pytest.mark.asyncio
@pytest.mark.parametrize("card", [CARD.replace("t38-069", "t38-0690"), CARD.replace("T38-069", "T38-069A"), ""])
async def test_javdatabase_no_inexact_card_on_403(card):
    client = Mock(get_text=AsyncMock(side_effect=[(None, "HTTP 403"), (f"<main>{card}</main>", "")]))
    task = CrawlerInput.empty()
    task.number = "T38-069"
    result = await JavDatabaseCrawler(client).run(task)
    assert not result.data and "403" in str(result.debug_info.error)


@pytest.mark.asyncio
async def test_javdatabase_no_substitution_for_manual_link():
    client = Mock(get_text=AsyncMock(return_value=(None, "HTTP 403")))
    task = CrawlerInput.empty()
    task.number = "T38-069"
    task.appoint_url = "https://example.org/item/"
    result = await JavDatabaseCrawler(client).run(task)
    assert not result.data
    client.get_text.assert_awaited_once()
