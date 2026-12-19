from unittest.mock import AsyncMock, MagicMock, Mock

import pytest
from patchright.async_api import TimeoutError as BrowserTimeout

from mdcx.config.enums import Website
from mdcx.config.manager import manager
from mdcx.config.models import Config, SiteConfig
from mdcx.crawler import CrawlerProvider
from mdcx.crawlers import get_crawler
from mdcx.crawlers.javdb_new import JavdbCrawler
from mdcx.crawlers.javlibrary import JavLibraryCrawler
from mdcx.models.types import CrawlerInput


def sample(number="ABC-123"):
    task = CrawlerInput.empty()
    task.number = number
    return task


@pytest.mark.asyncio
async def test_browser_is_opt_in_and_isolated_per_site(monkeypatch):
    monkeypatch.delenv("MDCX_SHOW_BROWSER", raising=False)
    config = Config(
        site_configs={
            Website.JAVLIBRARY: SiteConfig(use_browser=True, show_browser=True),
            Website.AIRAV: SiteConfig(use_browser=True),
        }
    )
    provider = CrawlerProvider(config, Mock())
    visible = AsyncMock()
    hidden = AsyncMock()
    provider.visible_browser_provider.get_browser = visible
    provider.browser_provider.get_browser = hidden
    try:
        library = await provider.get(Website.JAVLIBRARY)
        assert library.browser is visible.return_value and library.browser_visible
        airav = await provider.get(Website.AIRAV)
        assert airav.browser is hidden.return_value and not airav.browser_visible
        assert (await provider.get(Website.JAVDB)).browser is None
        visible.assert_awaited_once()
        hidden.assert_awaited_once()
    finally:
        await provider.close()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "site,number",
    [
        (Website.AIRAV, "PRED-300"),
        (Website.AIRAV_CC, "PRED-300"),
        (Website.AVSEX, "SSNI-871"),
        (Website.FC2HUB, "FC2-424646"),
        (Website.FREEJAVBT, "SSIS-118"),
        (Website.JAVDATABASE, "T38-069"),
        (Website.JAVDAY, "GDCM-018"),
        (Website.JAVDB, "T38-069"),
        (Website.JAVLIBRARY, "SSNI-990"),
        (Website.LULUBAR, "SSIS-463"),
        (Website.MADOUQU, "MD-0269"),
        (Website.MMTV, "JUC-694"),
    ],
)
async def test_opted_in_sites_do_not_parse_or_repeat_denials(site, number):
    client = Mock(get_text=AsyncMock(side_effect=AssertionError("意外的 HTTP 请求")))
    crawler = get_crawler(site)(client, browser=Mock())
    crawler._browser_fetch = AsyncMock(return_value=(None, "HTTP 403（Cloudflare 安全验证未完成）"))
    result = await crawler.run(sample(number))
    assert result.data is None and "验证未完成" in str(result.debug_info.error)
    assert crawler._browser_fetch.await_count == (2 if site == Website.JAVDATABASE else 1)
    client.get_text.assert_not_awaited()


@pytest.mark.asyncio
async def test_custom_site_relative_detail_and_session():
    client = Mock(get_text=AsyncMock())
    crawler = JavLibraryCrawler(client, "https://example.test", browser=Mock())
    crawler._browser_fetch = AsyncMock(
        side_effect=[
            (
                '<a title="ABC-1230 Wrong" href="./?v=javwrong"></a><a title="ABC-123 Example" href="./?v=jav123"></a>',
                "",
            ),
            ('<div id="video_title"><h3><a>ABC-123 Example</a></h3></div><footer>Cloudflare</footer>', ""),
        ]
    )
    result = await crawler.run(sample())
    assert result.data and result.data.title == "Example"
    assert result.data.external_id == "https://example.test/ja/?v=jav123"
    assert all(not call.kwargs["use_proxy"] for call in crawler._browser_fetch.await_args_list)
    client.get_text.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("completed", [False, True])
async def test_browser_waits_for_document_and_closes_page(completed):
    client = Mock(proxy=None)
    browser = AsyncMock()
    context = browser.new_context.return_value
    page = MagicMock()
    context.new_page.return_value.__aenter__.return_value = page
    crawler = JavLibraryCrawler(client, browser=browser)
    crawler.browser_visible = True
    ctx = crawler.new_context(sample())

    def navigate(status):
        response = Mock(
            status=status, headers={"cf-mitigated": "challenge"} if status == 403 else {}, frame=page.main_frame
        )
        response.request.is_navigation_request.return_value = True
        page.on.call_args.args[1](response)

    page.goto = AsyncMock(side_effect=lambda *a, **kw: navigate(403))
    page.content = AsyncMock(side_effect=["<title>Just a moment...</title>", "<p>Content</p>"])
    page.wait_for_event = AsyncMock(
        side_effect=(lambda *a, **kw: navigate(200)) if completed else BrowserTimeout("timeout")
    )
    page.wait_for_load_state = AsyncMock()
    text, error = await crawler._browser_fetch(ctx, "https://example.test/")
    if completed:
        assert text == "<p>Content</p>" and not error
    else:
        assert text is None and "验证未完成" in error
    assert page.wait_for_event.await_args.kwargs["timeout"] == 60000
    context.new_page.return_value.__aexit__.assert_awaited_once()
    await crawler.close()
    context.close.assert_awaited_once()


def test_javdb_configured_cookie_scoped_to_site(monkeypatch):
    monkeypatch.setattr(manager, "config", Config(javdb="locale=zh; example=sample"))
    crawler = JavdbCrawler(Mock())
    ctx = crawler.new_context(sample())
    cookies = crawler._get_cookies_browser(ctx)
    assert cookies and {cookie["name"] for cookie in cookies} == {"locale", "example"}
    assert all(cookie["url"] == "https://javdb.com/" for cookie in cookies)
    assert "sample" not in str(ctx.debug_info)


@pytest.mark.asyncio
async def test_blocked_javdb_does_not_prevent_automatic_fallback(monkeypatch):
    from mdcx.core.file_crawler import FileScraper
    from mdcx.models.enums import FileMode
    from mdcx.models.log_buffer import LogBuffer
    from mdcx.models.types import CrawlTask

    config = Config(website_youma={Website.JAVDB, Website.JAVDATABASE})
    monkeypatch.setattr(manager, "config", config)
    card = (
        '<main><div class="card-body"><p class="pcard"><a href="/movies/oae-320/">OAE-320</a></p>'
        '<div class="mt-auto"><a href="/movies/oae-320/">Example</a> 2026-12-18 </div></div></main>'
    )

    async def fetch(url, **kwargs):
        if url == "https://www.javdatabase.com/?s=OAE-320":
            return card, ""
        return None, "HTTP 403（Cloudflare 安全验证未完成）"

    client = Mock(get_text=AsyncMock(side_effect=fetch))
    provider = CrawlerProvider(config, client)
    task = CrawlTask.empty()
    task.number = "OAE-320"
    LogBuffer.clear_task()
    try:
        result = await FileScraper(config, provider).run(task, FileMode.Default)
        assert result and result.title == "Example"
        assert "403" in result.field_log and not LogBuffer.error().get()
        assert client.get_text.await_count == 3
    finally:
        await provider.close()
        LogBuffer.clear_task()
