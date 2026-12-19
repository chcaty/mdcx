from unittest.mock import AsyncMock, Mock

import pytest

from mdcx.config.enums import Website
from mdcx.config.extend import deal_url
from mdcx.config.models import Config
from mdcx.crawlers import get_crawler
from mdcx.crawlers.voiceavi import VoiceAviCrawler
from mdcx.models.types import CrawlerInput

SEARCH = """
<a href="/schedule"><h2 class="entry-card-title">演员日程</h2></a>
<a href="/wrong"><h2 class="entry-card-title">OAE-320A｜分版</h2></a>
<a href="/post-28244/28244/"><h2 class="entry-card-title">OAE-320｜标题</h2></a>
"""
PAGE = """
<h1 class="entry-title">OAE-320｜标题</h1><p>宣传</p>
<h2><span>02作品概要</span></h2><p>四国での<em>旅</em>。</p><p>推广</p>
"""


@pytest.mark.asyncio
async def test_voiceavi():
    assert get_crawler(Website.VOICEAVI) is VoiceAviCrawler
    task = CrawlerInput.empty()
    task.number = "OAE-00320"
    client = Mock(get_text=AsyncMock(side_effect=[(SEARCH, ""), (PAGE, "")]))
    result = await VoiceAviCrawler(client).run(task)
    url = "https://voice-avi.com/post-28244/28244/"
    assert deal_url(url) == ("voiceavi", url)
    assert [c.args[0] for c in client.get_text.await_args_list] == ["https://voice-avi.com/?s=OAE-320", url]
    assert result.data and result.data.outline == result.data.originalplot == "四国での旅。"
    assert not result.data.title and result.data.source == "voiceavi"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "code,page",
    [
        ("T38-069", PAGE),
        ("OAE-320", PAGE.replace("OAE-320", "OAE-320B")),
        ("OAE-320", PAGE.replace("</h2>", "</h2><h2>其他</h2>")),
    ],
)
async def test_no_false_match(code, page):
    task = CrawlerInput.empty()
    task.number = code
    client = Mock(get_text=AsyncMock(side_effect=[(SEARCH, ""), (page, "")]))
    result = await VoiceAviCrawler(client).run(task)
    assert result.data is None
    assert client.get_text.await_count == (1 if code == "T38-069" else 2)


def test_upgrade_outline_only():
    data = Config().model_dump(mode="json")
    data["website_youma"].remove("voiceavi")
    fields = data["field_configs"]
    fields["outline"]["site_prority"].remove("voiceavi")
    fields["originalplot"]["site_prority"] = ["dmm"]
    assert Config.update(data)
    assert "voiceavi" in fields["outline"]["site_prority"]
    assert fields["originalplot"]["site_prority"] == ["dmm"]
    assert not Config.update(data)
