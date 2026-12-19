from unittest.mock import AsyncMock, Mock

import pytest

from mdcx.config.enums import Language, Website
from mdcx.config.manager import manager
from mdcx.crawlers import get_crawler
from mdcx.crawlers.cnmdb import CnmdbCrawler
from mdcx.crawlers.iqqtv import IqqtvCrawler
from mdcx.crawlers.jav321 import Jav321Crawler
from mdcx.crawlers.javlibrary import JavLibraryCrawler
from mdcx.crawlers.kin8 import Kin8Crawler
from mdcx.crawlers.mywife import MywifeCrawler
from mdcx.crawlers.theporndb import ThePornDBCrawler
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


@pytest.mark.asyncio
@pytest.mark.parametrize("site", [Website.GETCHU, Website.GETCHU_DMM])
async def test_getchu_dl_branch_preserves_registered_source(site):
    client = Mock(get_text=AsyncMock(return_value=('<meta property="og:title" content="Example">', "")))
    factory = get_crawler(site)
    assert factory
    result = await factory(client).run(sample("DLID4024984"))
    assert result.data and result.data.number == "DLID-4024984"
    assert result.data.source == site.value
    assert result.data.external_id == "https://dl.getchu.com/i/item4024984"


@pytest.mark.asyncio
@pytest.mark.parametrize("fallback", [False, True])
async def test_javlibrary_localized_title_and_japanese_fallback(fallback):
    original = '<div id="video_title"><h3><a>ABC-123 Original</a></h3></div>'
    localized = (None, "HTTP 403") if fallback else (original.replace("Original", "Localized"), "")
    client = Mock(get_text=AsyncMock(side_effect=[(original, ""), localized]))
    task = sample("ABC-123", "https://example.test/cn/?v=jav123")
    task.language = Language.ZH_CN
    result = await JavLibraryCrawler(client).run(task)
    assert result.data and result.data.originaltitle == "Original"
    assert result.data.title == ("Original" if fallback else "Localized")
    assert [call.args[0] for call in client.get_text.await_args_list] == [
        "https://example.test/ja/?v=jav123",
        task.appoint_url,
    ]


@pytest.mark.asyncio
async def test_iqqtv_search_rejects_longer_number_and_fetches_localization():
    page = '<span class="title"><a title="ABC-1234" href="player?id=1"></a></span>'
    page += '<span class="title"><a title="ABC-123" href="/jp/player?id=2"></a></span>'
    jp = '<h1 class="h4 b">Original ABC-123</h1>'
    tw = '<h1 class="h4 b">Localized ABC-123</h1>'
    client = Mock(get_text=AsyncMock(side_effect=[(page, ""), (jp, ""), (tw, "")]))
    task = sample("ABC-123")
    task.language = Language.ZH_TW
    result = await IqqtvCrawler(client, "https://example.test").run(task)
    assert result.data and result.data.originaltitle == "Original"
    assert result.data.title == "Localized"
    assert result.debug_info.detail_urls == ["https://example.test/jp/player?id=2", "https://example.test/player?id=2"]


@pytest.mark.asyncio
async def test_mywife_placeholder_has_no_data():
    page = "<title>　|セレブクラブ舞ワイフ</title>"
    result = await MywifeCrawler(Mock(get_text=AsyncMock(return_value=(page, "")))).run(sample("mywife-1525"))
    assert result.data is None
    assert "未提供作品编号和标题" in str(result.debug_info.error)


@pytest.mark.asyncio
async def test_theporndb_fallback_and_token_handling(monkeypatch):
    monkeypatch.setattr(manager.config, "theporndb_api_token", "private-test-token")
    item = {"title": "Example", "slug": "example", "performers": [], "date": "2025-01-01"}
    client = Mock(
        get_json=AsyncMock(
            side_effect=[
                ({"data": []}, ""),
                ({"data": [item]}, ""),
                ({"data": item}, ""),
                (None, "HTTP 401"),
            ]
        )
    )
    crawler = ThePornDBCrawler(client)
    result = await crawler.run(sample("Example"))
    assert result.data and result.data.external_id == "https://api.theporndb.net/movies/example"
    assert len(result.debug_info.search_urls) == 2
    result = await crawler.run(sample("Example", "https://theporndb.net/movies/example"))
    assert "Token" in str(result.debug_info.error)
    assert "private-test-token" not in str(result.debug_info)
    assert client.get_json.await_args.args[0] == "https://api.theporndb.net/movies/example"


@pytest.mark.asyncio
@pytest.mark.parametrize("site", [Website.AIRAV_CC, Website.FC2PPVDB, Website.JAVDAY])
async def test_direct_url_fetch_preserves_network_errors(site):
    client = Mock(get_text=AsyncMock(return_value=(None, "HTTP 503")))
    factory = get_crawler(site)
    assert factory
    url = "https://example.test/item/123"
    result = await factory(client).run(sample("ABC-123", url))
    client.get_text.assert_awaited_once_with(url)
    assert result.data is None
    assert result.debug_info.detail_urls == [url]
    assert "HTTP 503" in str(result.debug_info.error)


@pytest.mark.asyncio
@pytest.mark.parametrize("site", [Website.CABLEAV, Website.HSCANGKU, Website.LOVE6, Website.MADOUQU])
async def test_direct_notice_is_not_a_movie(site):
    client = Mock(get_text=AsyncMock(return_value=("<title>Notice</title>", "")))
    factory = get_crawler(site)
    assert factory
    result = await factory(client).run(sample("ABC-123", "https://example.test/item/123"))
    assert result.data is None
    assert "标题" in str(result.debug_info.error) or "title" in str(result.debug_info.error)
