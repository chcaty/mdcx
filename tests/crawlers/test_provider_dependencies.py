from unittest.mock import AsyncMock, Mock

import pytest

from mdcx.config.crawler_options import CrawlerOptions
from mdcx.config.enums import Website
from mdcx.config.models import Config
from mdcx.crawler import CrawlerProvider


@pytest.mark.asyncio
async def test_provider_config_isolation_and_secret_scope():
    cfg = Config(javdb="sample=one", javbus="sample=two", theporndb_api_token="private-token")
    provider = CrawlerProvider(cfg, Mock())
    try:
        db = await provider.get(Website.JAVDB)
        bus = await provider.get(Website.JAVBUS)
        other = await provider.get(Website.XCITY)
        assert db.options.cookie == "sample=one"
        assert bus.options.cookie == "sample=two"
        assert other.options == CrawlerOptions()
        assert not db.options.api_token
        assert "sample" not in repr(db.options)
        assert "private-token" not in repr((await provider.get(Website.THEPORNDB)).options)
    finally:
        await provider.close()


@pytest.mark.asyncio
async def test_cleanup_closes_remaining_instances_after_error():
    good = Mock(close=AsyncMock())
    failed = Mock(close=AsyncMock(side_effect=ValueError("close")))
    browsers = Mock(close=AsyncMock())
    lookup = Mock(return_value=Mock(side_effect=[good, failed]))
    provider = CrawlerProvider(Config(), Mock(), lookup=lookup, browsers=browsers, browser_override=False)
    await provider.get(Website.DMM)
    await provider.get(Website.JAVDB)
    with pytest.raises(ValueError, match="close"):
        await provider.close()
    good.close.assert_awaited_once()
    browsers.close.assert_awaited_once()
    browsers.get_browser.assert_not_called()
    assert not provider.instances
