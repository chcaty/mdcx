from unittest.mock import AsyncMock, Mock

import pytest
from lxml import etree
from parsel import Selector

from mdcx.config.enums import Website
from mdcx.crawlers import javbus, official
from mdcx.crawlers.base import CralwerException
from mdcx.crawlers.base.compat import LegacyCrawler
from mdcx.crawlers.javdb_new import JavdbCrawler
from mdcx.models.types import CrawlerInput


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "links",
    [
        '<a href="/actors/1" class="actor-female">A</a>, <a href="/actors/2">B</a>',
        '<a href="/actors/1">A</a><strong class="female"></strong>'
        '<a href="/actors/2">B</a><strong class="male"></strong>',
    ],
)
async def test_javdb_actor_markup_and_detail_number(links):
    crawler = JavdbCrawler(Mock())
    ctx = crawler.new_context(CrawlerInput.empty())
    ctx.input.number = "T38-069"
    html = (
        '<h2 class="title"><strong class="current-title">Example</strong></h2>'
        '<a class="copy-to-clipboard button" data-clipboard-text="T38-069"></a>'
        f'<div class="panel-block"><strong>演員:</strong><span class="value">{links}</span></div>'
        '<a href="/actors/3">Unrelated</a>'
    )
    result = await crawler._parse_detail_page(ctx, Selector(html), "/v/test")
    assert result and result.actors == ["A"]
    assert result.all_actors == ["A", "B"]
    for code in ("T38-069c", "T38-068", ""):
        with pytest.raises(CralwerException, match="番号不符"):
            await crawler._parse_detail_page(ctx, Selector(html.replace("T38-069", code)), "/v/test")


@pytest.mark.asyncio
async def test_javbus_reads_number_before_other_links(monkeypatch):
    page = (
        "<h3>T38-069 Example</h3>"
        '<p><span class="header">識別碼:</span> T38-069 <a href="/search">Search</a></p>'
        '<div class="movie row"><a href="/star/1">Actor</a></div>'
    )
    monkeypatch.setattr(javbus, "get_text_rate_limited", AsyncMock(return_value=(page, "")))
    task = CrawlerInput.empty()
    task.number = "T38-069"
    result = await LegacyCrawler(javbus.main, Website.JAVBUS).run(task)
    assert result.data and result.data.number == task.number
    assert result.data.title == "Example"
    assert result.data.actors == ["Actor"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "page, reason",
    [
        ("<title>Notice - JavBus</title>", "缺少影片详情"),
        ("<h3>Example</h3><p><span>識別碼:</span> OAE-3200</p>", "番号不符"),
    ],
)
async def test_javbus_rejects_wrong_detail_pages(monkeypatch, page, reason):
    monkeypatch.setattr(javbus, "get_text_rate_limited", AsyncMock(return_value=(page, "")))
    crawler = LegacyCrawler(javbus.main, Website.JAVBUS)
    task = CrawlerInput.empty()
    task.number = "OAE-320"
    response = await crawler.run(task)
    assert response.data is None
    assert reason in str(response.debug_info.error)


@pytest.mark.asyncio
@pytest.mark.parametrize("number, alias", [("OAE-320", "oae_00320"), ("T38-069", "t38.00069")])
async def test_search_candidates(number, alias, monkeypatch):
    rows = [number + "0", number + "A", "X" + number, alias]
    javdb = JavdbCrawler(Mock())
    ctx = javdb.new_context(CrawlerInput.empty())
    ctx.input.number = number
    cards = "".join(
        f'<a class="box" href="/v/{i}"><div class="video-title"><strong>{code}</strong></div></a>'
        for i, code in enumerate(rows)
    )
    assert await javdb._parse_search_page(ctx, Selector(cards), "") == ["https://javdb.com/v/3"]

    links = "".join(f'<a class="movie-box" href="/{code}?ref=search"></a>' for code in rows)
    monkeypatch.setattr(javbus, "get_text_rate_limited", AsyncMock(return_value=(links, "")))
    url = await javbus.get_real_url(number, "censored", "https://example.com", {})
    assert url == f"https://example.com/{alias}?ref=search"

    links = "".join(f'<a class="img hover" href="/detail/{code}"></a>' for code in rows)
    assert official.get_real_url(etree.HTML(links), number) == (f"/detail/{alias}", "")
