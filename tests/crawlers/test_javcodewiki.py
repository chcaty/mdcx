import json
from unittest.mock import AsyncMock, Mock

import pytest

from mdcx.config.enums import Website
from mdcx.config.extend import deal_url
from mdcx.config.models import Config
from mdcx.crawlers import get_crawler
from mdcx.crawlers.javcodewiki import JavCodeWikiCrawler
from mdcx.models.types import CrawlerInput


def page(number):
    work = {
        "@type": "CreativeWork",
        "identifier": number,
        "name": number,
        "actor": [{"name": "A"}, {"name": "B"}, {"name": "A"}],
        "productionCompany": {"name": "TMA"},
    }
    return (
        '<script type="application/ld+json">invalid</script>'
        '<script type="application/ld+json">{"@type":"FAQPage"}</script>'
        f'<script type="application/ld+json">{json.dumps(work)}</script>'
        '<div class="status">共演作品(2 人) · 159 分钟</div>'
        "<dl><dt>发售日期</dt><dd>2026年8月28日 <a>其他日期</a></dd></dl>"
        '<meta property="og:image" content="/img/og.png">'
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("number", ["OAE-320", "T38-069", "T38-069A"])
async def test_direct_lookup(number):
    assert get_crawler(Website.JAVCODEWIKI) is JavCodeWikiCrawler
    client = Mock(get_text=AsyncMock(return_value=(page(number), "")))
    task = CrawlerInput.empty()
    task.number = number
    response = await JavCodeWikiCrawler(client).run(task)
    data = response.data
    url = f"https://javcodewiki.com/work/{number.lower()}.html"
    assert deal_url(url) == ("javcodewiki", url)
    assert client.get_text.await_count == 1
    assert client.get_text.await_args.args == (url,)
    assert data and data.number == number and data.external_id == url
    assert data.actors == data.all_actors == ["A", "B"]
    assert data.release == "2026-08-28" and data.runtime == "159"
    assert data.studio == "TMA"
    assert not data.title and not data.thumb and not data.poster


@pytest.mark.asyncio
@pytest.mark.parametrize("wrong", ["", "T38-069A", "T38-0690", "T38-068"])
async def test_reject_missing_or_wrong_number(wrong):
    task = CrawlerInput.empty()
    task.number = "T38-069"
    task.appoint_url = "https://javcodewiki.com/work/t38-069.html"
    client = Mock(get_text=AsyncMock(return_value=(page(wrong), "")))
    response = await JavCodeWikiCrawler(client).run(task)
    assert response.data is None and response.debug_info.error


def test_default_source_migration_preserves_custom_fields():
    data = Config().model_dump(mode="json")
    data["website_youma"].remove("javcodewiki")
    fields = data["field_configs"]
    for field in fields.values():
        field["site_prority"] = [s for s in field["site_prority"] if s != "javcodewiki"]
    fields["actors"]["site_prority"] = ["javbus", "official", "dmm", "javdb", "theporndb"]
    fields["actors"]["language"] = "zh_cn"
    fields["release"]["site_prority"] = ["javdb"]
    assert Config.update(data)
    assert Website.JAVCODEWIKI in data["website_youma"]
    assert fields["actors"]["site_prority"][:3] == ["javdb", "javcodewiki", "javbus"]
    assert fields["actors"]["language"] == "zh_cn"
    assert fields["release"]["site_prority"] == ["javdb"]
    assert not Config.update(data)
