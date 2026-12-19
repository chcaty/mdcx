from unittest.mock import AsyncMock, Mock

import pytest

from mdcx.config.enums import Website
from mdcx.config.extend import deal_url
from mdcx.config.models import Config
from mdcx.crawlers import get_crawler
from mdcx.crawlers.koyoichi import KoyoichiCrawler
from mdcx.models.types import CrawlerInput

PAGE = """
<link rel="canonical" href="https://koyoichi.com/articles/oae00320-new-release">
<h1>【OAE-320】タイトル</h1>
<h2>発売情報</h2><p>价格</p>
<h2>公式説明から分かること</h2><p>作品の<em>紹介</em>。</p>
<h2>関連記事</h2><p>其他作品</p>
"""


@pytest.mark.asyncio
async def test_article_identity_and_outline():
    task = CrawlerInput.empty()
    task.number = "OAE-00320"
    client = Mock(get_text=AsyncMock(return_value=(PAGE, "")))
    result = await get_crawler(Website.KOYOICHI)(client).run(task)
    url = "https://koyoichi.com/articles/oae00320-new-release"
    assert deal_url(url) == ("koyoichi", url)
    assert client.get_text.await_args.args[0] == url
    assert result.data and result.data.outline == result.data.originalplot == "作品の紹介。"
    assert result.data.source == "koyoichi" and not result.data.title


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "page",
    [
        PAGE.replace("OAE-320", "OAE-320A"),
        PAGE.replace("oae00320", "oae00321"),
        PAGE.replace("公式説明から分かること", "発売日"),
        PAGE.replace("作品の<em>紹介</em>。", " "),
    ],
)
async def test_reject_related_content(page):
    task = CrawlerInput.empty()
    task.number = "OAE-320"
    client = Mock(get_text=AsyncMock(return_value=(page, "")))
    assert (await KoyoichiCrawler(client).run(task)).data is None


def test_only_extend_defaults():
    data = Config().model_dump(mode="json")
    data["website_youma"].remove("koyoichi")
    fields = data["field_configs"]
    fields["outline"]["site_prority"].remove("koyoichi")
    fields["originalplot"]["site_prority"] = ["xcity"]
    Config.update(data)
    assert "koyoichi" in data["website_youma"]
    assert fields["outline"]["site_prority"][-1] == "koyoichi"
    assert fields["originalplot"]["site_prority"] == ["xcity"]
    assert not Config.update(data)
