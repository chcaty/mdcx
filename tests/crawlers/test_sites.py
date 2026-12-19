from unittest.mock import AsyncMock, Mock

import pytest

from mdcx.crawlers.cnmdb import CnmdbCrawler
from mdcx.crawlers.jav321 import Jav321Crawler
from mdcx.crawlers.kin8 import Kin8Crawler
from mdcx.models.types import CrawlerInput


def sample(number, url=""):
    task = CrawlerInput.empty()
    task.number = number
    task.appoint_url = url
    return task


@pytest.mark.asyncio
async def test_kin8_new_detail_with_unrelated_links():
    page = """
    <title>Example | Site</title><video poster="/3681/pht/1.jpg"></video>
    <div class="Movie_Detail_info__xyz">
        <div class="Movie_Detail_actor__abc"><a href="/listpages/actor_1">Actor</a></div>
        <a href="/listpages/123_1">Tag</a>
        <div class="Movie_Detail_memo__abc">Description</div>
    </div><a href="/listpages/456_1">Unrelated</a>
    """
    client = Mock(get_text=AsyncMock(return_value=(page, "")))
    crawler = Kin8Crawler(client, "https://example.test/")
    result = await crawler.run(sample("kin8-3681"))
    assert result.data and result.data.source == "kin8"
    assert result.data.external_id == "https://example.test/movie/3681"
    assert result.data.title == "Example"
    assert result.data.actors == ["Actor"] and result.data.tags == ["Tag"]
    assert result.data.outline == "Description"
    assert (await crawler.run(sample("kin8-3682"))).data is None


@pytest.mark.asyncio
async def test_parked_cnmdb_domain_gets_no_searches():
    client = Mock(get_text=AsyncMock(return_value=(None, "HTTP 403")))
    response = await CnmdbCrawler(client).run(sample("MD-0269"))
    assert "停放" in str(response.debug_info.error)
    client.get_text.assert_not_awaited()
    await CnmdbCrawler(client, "https://example.test").run(sample("MD-0269", "https://example.test/item"))
    client.get_text.assert_awaited_once_with("https://example.test/item")


@pytest.mark.asyncio
async def test_jav321_uses_direct_url_without_post():
    client = Mock(get_text=AsyncMock(return_value=("<h3>Example <small></small></h3>", "")))
    url = "https://example.test/video/55t3800069"
    result = await Jav321Crawler(client).run(sample("T38-069", url))
    client.get_text.assert_awaited_once_with(url)
    assert result.data and result.data.title == "Example"
    assert result.data.external_id == url
