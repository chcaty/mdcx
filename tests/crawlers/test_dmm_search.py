import json
from unittest.mock import AsyncMock, Mock

import pytest
from parsel import Selector

from mdcx.crawlers.dmm_new import DmmCrawler
from mdcx.models.types import CrawlerInput


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "title, reason",
    [("このページはお住まいの地域からご利用になれません。 - FANZA", "地区不可用"), ("年齢認証 - FANZA", "年龄确认")],
)
async def test_dmm_unavailable_page(title, reason):
    client = Mock(get_text=AsyncMock(return_value=(f"<title>{title}</title>", "")))
    task = CrawlerInput.empty()
    task.number = "T38-069"
    result = await DmmCrawler(client).run(task)
    assert result.data is None
    assert reason in str(result.debug_info.error)
    assert client.get_text.await_count == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("number, padded", [("OAE-320", "oae00320"), ("T38-069", "t3800069")])
async def test_dmm_search_formats(number, padded):
    crawler = DmmCrawler(Mock())
    ctx = crawler.new_context(CrawlerInput.empty())
    ctx.input.number = number
    searches = await crawler._generate_search_url(ctx)
    assert searches and f"searchstr={padded}/" in searches[0]
    video = f"https://video.dmm.co.jp/av/content/?id={padded}"
    dvd = f"https://www.dmm.co.jp/mono/dvd/-/detail/=/cid=h_086{padded}/?i=1&ref=search"
    tv = f"https://tv.dmm.co.jp/list/?content=1{padded}"
    urls = [video + "0", video + "a", video.replace(padded, "wrong") + "&q=" + padded, video, video]
    plain = json.dumps([{"detailUrl": url} for url in urls])
    escaped = json.dumps(json.dumps({"detailUrl": dvd})).replace("&", r"\u0026")
    slashes = json.dumps({"detailUrl": tv}).replace("/", r"\/")
    page = Selector(f"<script>{plain};{escaped};{slashes}</script>")
    assert await crawler._parse_search_page(ctx, page, searches[0]) == [video, dvd, tv]


@pytest.mark.asyncio
@pytest.mark.parametrize("success", [True, False])
async def test_dmm_detail_errors_and_partial_success(success):
    async def get_text(url, **kwargs):
        if "/search/" in url:
            return (
                '<script>[{"detailUrl":"https://www.dmm.co.jp/mono/dvd/-/detail/=/cid=t3800069/"},'
                '{"detailUrl":"https://video.dmm.co.jp/av/content/?id=t3800069"}]</script>',
                "",
            )
        if "/mono/" in url and success:
            return '<h1 id="title">Example</h1>', ""
        return None, "HTTP 502"

    crawler = DmmCrawler(Mock(get_text=get_text))
    task = CrawlerInput.empty()
    task.number = "T38-069"
    response = await crawler.run(task)
    assert len(response.debug_info.detail_urls or []) == 2
    if success:
        assert response.data and response.data.title == "Example"
        assert response.data.number == task.number
    else:
        assert response.data is None
        assert "HTTP 502" in str(response.debug_info.error)
