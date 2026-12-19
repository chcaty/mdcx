import hashlib
from unittest.mock import AsyncMock, Mock
from urllib.parse import parse_qs, urlsplit

import pytest

from mdcx.base import translate as base
from mdcx.config.enums import Language, Translator
from mdcx.config.manager import manager
from mdcx.config.models import Config
from mdcx.core import translate
from mdcx.gen.field_enums import CrawlerResultFields as F
from mdcx.models.types import CrawlersResult


@pytest.fixture
def info(monkeypatch):
    config = Config(title_sehua=False, title_sehua_zh=False, title_yesjav=False)
    config.translate_config.translate_by = [Translator.YOUDAO, Translator.GOOGLE, Translator.DEEPL, Translator.LLM]
    for field in (F.TITLE, F.OUTLINE):
        config.set_field_language(field, Language.ZH_CN)
        config.set_field_translate(field, True)
    monkeypatch.setattr(manager, "config", config)
    monkeypatch.setattr(manager.computed, "async_client", Mock(get_json=AsyncMock(), post_json=AsyncMock()))
    data = CrawlersResult.empty()
    data.title = "これはテストです"
    data.outline = "あらすじです"
    return data


@pytest.mark.asyncio
async def test_only_translate_missing_fields(info, monkeypatch):
    title, plot = info.title, info.outline
    first = AsyncMock(side_effect=TimeoutError)
    second = AsyncMock(return_value=("测试", "", "missing"))
    third = AsyncMock(return_value=("覆盖", "简介", None))
    last = AsyncMock()
    for key, fn in zip(["youdao", "google", "deepl", "llm"], [first, second, third, last], strict=True):
        monkeypatch.setattr(translate, key + "_translate", fn)
    await translate.translate_title_outline(info, "", "OAE-320")
    first.assert_awaited_once_with(title, plot)
    second.assert_awaited_once_with(title, plot)
    third.assert_awaited_once_with("", plot)
    last.assert_not_called()
    assert (info.title, info.outline) == ("测试", "简介")


@pytest.mark.asyncio
async def test_missing_credentials_and_malformed_response(info, monkeypatch):
    monkeypatch.delenv("YOUDAO_APP_SECRET", raising=False)
    manager.config.translate_config.translate_by = [Translator.YOUDAO, Translator.GOOGLE]
    client = manager.computed.async_client
    client.get_json.return_value = ([[]], "")
    orig = info.title, info.outline
    await translate.translate_title_outline(info, "", "T38-069")
    client.post_json.assert_not_called()
    assert (info.title, info.outline) == orig


@pytest.mark.asyncio
async def test_service_params(info, monkeypatch):
    text = "あ&b+c?#%20" * 4
    client = manager.computed.async_client
    client.get_json.return_value = ([[["测试"]]], "")
    assert await base.google_translate(text, "") == ("测试", "", None)
    assert parse_qs(urlsplit(client.get_json.await_args.args[0]).query)["q"] == [text]
    monkeypatch.setenv("YOUDAO_APP_KEY", "test")
    monkeypatch.setenv("YOUDAO_APP_SECRET", "secret")
    client.post_json.return_value = ({"errorCode": "0", "translation": ["结果"]}, "")
    assert await base.youdao_translate("", text) == ("", "结果", None)
    data = client.post_json.await_args.kwargs["data"]
    expected = f"test{text[:10]}40{text[-10:]}{data['salt']}{data['curtime']}secret"
    assert data["sign"] == hashlib.sha256(expected.encode()).hexdigest()
    assert data["signType"] == "v3" and data["q"] == text
