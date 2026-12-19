import json
from unittest.mock import AsyncMock, Mock

import pytest

from mdcx.config.enums import Website
from mdcx.config.extend import deal_url
from mdcx.config.models import Config
from mdcx.core.file_crawler import FileScraper
from mdcx.crawler import CrawlerProvider
from mdcx.crawlers import get_crawler
from mdcx.crawlers.avwho import AvWhoCrawler
from mdcx.gen.field_enums import CrawlerResultFields as Fields
from mdcx.models.enums import FileMode
from mdcx.models.types import CrawlerInput, CrawlTask


def movie_page(number="OAE-00320", **overrides):
    movie = {
        "@type": "Movie",
        "identifier": number,
        "name": "Sample",
        "actor": [{"name": "A"}],
        "director": {"name": "D"},
        "productionCompany": {"name": "Studio"},
        "datePublished": "2026-12-18",
        "duration": "PT2H",
        "image": "https://pics.dmm.co.jp/digital/video/oae00320/oae00320pl.jpg",
        "description": "OAE-00320の出演女優特定データ。",
        **overrides,
    }
    data = {"@graph": [{"@type": "WebSite"}, movie]}
    return f'<script type="application/ld+json">{json.dumps(data)}</script>'


@pytest.mark.asyncio
async def test_avwho_movie_fields():
    assert get_crawler(Website.AVWHO) is AvWhoCrawler
    task = CrawlerInput.empty()
    task.number = "OAE-320"
    client = Mock(get_text=AsyncMock(return_value=(movie_page(), "")))
    response = await AvWhoCrawler(client).run(task)
    url = "https://avwho.com/product/OAE-00320"
    assert deal_url(url) == ("avwho", url)
    assert client.get_text.await_args.args == (url,)
    data = response.data
    assert data and data.external_id == url and data.source == "avwho"
    assert data.title == data.originaltitle == "Sample"
    assert data.directors == ["D"] and data.actors == ["A"]
    assert data.studio == "Studio" and data.runtime == "120"
    assert data.release == "2026-12-18" and data.year == "2026"
    assert data.thumb.endswith("pl.jpg") and data.poster.endswith("ps.jpg")
    assert not data.outline and not data.originalplot


@pytest.mark.asyncio
@pytest.mark.parametrize("code, valid", [("T38-00069A", True), ("T38-00069B", False), ("T38-00069", False)])
async def test_avwho_variant_and_custom_domain(code, valid):
    task = CrawlerInput.empty()
    task.number = "T38-069A"
    html = movie_page(code, description="Plot", image=[{"url": "/cover.jpg"}], duration="PT1H9M")
    client = Mock(get_text=AsyncMock(return_value=(html, "")))
    response = await AvWhoCrawler(client, base_url="https://example.org").run(task)
    assert client.get_text.await_args.args == ("https://example.org/product/T38-00069A",)
    if valid:
        assert response.data and response.data.outline == "Plot"
        assert response.data.thumb == "https://example.org/cover.jpg" and not response.data.poster
        assert response.data.runtime == "69"
    else:
        assert response.data is None and response.debug_info.error


@pytest.mark.asyncio
async def test_automatic_field_priority_and_caching():
    async def get_text(url, **kwargs):
        if "javcodewiki.com" in url:
            return (
                '<script type="application/ld+json">{"@type":"CreativeWork","identifier":"OAE-320",'
                '"actor":[{"name":"B"}],"datePublished":"2026-12-22"}</script>',
                "",
            )
        if "avwho.com" in url:
            return movie_page(), ""
        return None, "HTTP 403"

    config = Config(website_youma={Website.JAVDB, Website.JAVCODEWIKI, Website.AVWHO})
    client = Mock(get_text=AsyncMock(side_effect=get_text))
    provider = CrawlerProvider(config, client)
    task = CrawlTask.empty()
    task.number = "OAE-320"
    try:
        result = await FileScraper(config, provider).run(task, FileMode.Default)
    finally:
        await provider.close()
    assert result and result.number == "OAE-320"
    assert result.title == "Sample" and result.actors == ["B"]
    assert result.release == "2026-12-22" and result.runtime == "120"
    assert result.field_sources[Fields.TITLE] == "avwho"
    assert result.field_sources[Fields.ACTORS] == "javcodewiki"
    assert client.get_text.await_count == 3


def test_upgrade_both_defaults_without_overwriting_custom_sources():
    data = Config().model_dump(mode="json")
    sources = {"javcodewiki", "avwho"}
    data["website_youma"] = sorted(set(data["website_youma"]) - sources)
    fields = data["field_configs"]
    old = ["javbus", "official", "dmm", "javdb", "theporndb"]
    for field in fields.values():
        if sources.intersection(field["site_prority"]):
            field["site_prority"] = old.copy()
    fields["thumb"]["site_prority"] = ["javbus", "dmm", "theporndb", "javdb"]
    fields["outline"]["site_prority"] = ["official", "javbus"]
    assert Config.update(data)
    config = Config.model_validate(data)
    assert sources.issubset(config.website_youma)
    assert config.get_field_config(Fields.TITLE).site_prority[:2] == ["javbus", "avwho"]
    assert config.get_field_config(Fields.THUMB).site_prority[:2] == ["javbus", "avwho"]
    assert config.get_field_config(Fields.OUTLINE).site_prority == ["official", "javbus"]
    assert config.get_field_config(Fields.ACTORS).site_prority[:2] == ["javcodewiki", "javbus"]
    assert not Config.update(data)
