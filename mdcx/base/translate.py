import asyncio
import hashlib
import os
import time
from typing import Literal
from urllib.parse import quote
from uuid import uuid4

from ..runtime import current_runtime


async def _youdao_translate(text: str, app_key: str, secret: str) -> str | None:
    if not text:
        return ""
    # https://ai.youdao.com/DOCSIRMA/html/trans/api/wbfy/index.html
    salt = str(uuid4())
    timestamp = str(int(time.time()))
    summary = text if len(text) <= 20 else f"{text[:10]}{len(text)}{text[-10:]}"
    data = {
        "q": text,
        "from": "auto",
        "to": "zh-CHS",
        "appKey": app_key,
        "salt": salt,
        "curtime": timestamp,
        "signType": "v3",
        "sign": hashlib.sha256(f"{app_key}{summary}{salt}{timestamp}{secret}".encode()).hexdigest(),
    }
    response, _ = await current_runtime().computed.async_client.post_json("https://openapi.youdao.com/api", data=data)
    if not isinstance(response, dict) or str(response.get("errorCode")) != "0":
        return None
    result = response.get("translation")
    if isinstance(result, list) and result and isinstance(result[0], str):
        return result[0].strip() or None
    return None


async def youdao_translate(title: str, outline: str):
    key, secret = os.getenv("YOUDAO_APP_KEY"), os.getenv("YOUDAO_APP_SECRET")
    if not key or not secret:
        return "", "", "未配置 YOUDAO_APP_KEY 和 YOUDAO_APP_SECRET"
    t, o = await asyncio.gather(_youdao_translate(title, key, secret), _youdao_translate(outline, key, secret))
    return t or "", o or "", "有道翻译未返回有效结果" if t is None or o is None else None


async def _deepl_translate(text: str, source_lang: Literal["JA", "EN"] = "JA") -> str | None:
    """调用 DeepL API 翻译文本"""
    runtime = current_runtime()
    if not text:
        return ""

    deepl_key = runtime.config.translate_config.deepl_key
    if not deepl_key:
        return None

    # 确定 API URL, 免费版本的 key 包含 ":fx" 后缀，付费版本的 key 不包含 ":fx" 后缀
    deepl_url = "https://api-free.deepl.com" if ":fx" in deepl_key else "https://api.deepl.com"
    url = f"{deepl_url}/v2/translate"
    # 构造请求头
    headers = {"Content-Type": "application/json", "Authorization": f"DeepL-Auth-Key {deepl_key}"}
    # 构造请求体
    data = {"text": [text], "source_lang": source_lang, "target_lang": "ZH"}
    res, error = await runtime.computed.async_client.post_json(url, json_data=data, headers=headers)
    if res is None:
        runtime.events.add_log(f"DeepL API 请求失败: {error}")
        return None
    if "translations" in res and len(res["translations"]) > 0:
        return res["translations"][0]["text"]
    else:
        runtime.events.add_log(f"DeepL API 返回数据异常: {res}")
        return None


async def deepl_translate(title: str, outline: str, ls: Literal["JA", "EN"] = "JA"):
    """DeepL 翻译接口"""
    r1, r2 = await asyncio.gather(_deepl_translate(title, ls), _deepl_translate(outline, ls))
    if r1 is None or r2 is None:
        return r1 or "", r2 or "", "DeepL 翻译失败! 查看网络日志以获取更多信息"
    return r1, r2, None


async def _llm_translate(text: str, target_language: str = "简体中文") -> str | None:
    """调用 LLM 翻译文本"""
    runtime = current_runtime()
    if not text:
        return ""
    return await runtime.computed.llm_client.ask(
        model=runtime.config.translate_config.llm_model,
        system_prompt="You are a professional translator.",
        user_prompt=runtime.config.translate_config.llm_prompt.replace("{content}", text).replace(
            "{lang}", target_language
        ),
        temperature=runtime.config.translate_config.llm_temperature,
        max_try=runtime.config.translate_config.llm_max_try,
        log_fn=runtime.events.add_log,
    )


async def llm_translate(title: str, outline: str, target_language: str = "简体中文"):
    r1, r2 = await asyncio.gather(_llm_translate(title, target_language), _llm_translate(outline, target_language))
    if r1 is None or r2 is None:
        return r1 or "", r2 or "", "LLM 翻译失败! 查看网络日志以获取更多信息"
    return r1, r2, None


async def _google_translate(msg: str) -> tuple[str | None, str]:
    if not msg:
        return "", ""
    encoded = quote(msg, safe="")
    url = f"https://translate.google.com/translate_a/single?client=gtx&sl=auto&tl=zh-CN&dt=t&q={encoded}"
    response, _ = await current_runtime().computed.async_client.get_json(url)
    if isinstance(response, list) and response and isinstance(response[0], list):
        parts = response[0]
        if parts and all(isinstance(p, list) and p and isinstance(p[0], str) for p in parts):
            if translated := "".join(p[0] for p in parts).strip():
                return translated, ""
    return None, "未返回有效译文"


async def google_translate(title: str, outline: str) -> tuple[str, str, str | None]:
    (r1, e1), (r2, e2) = await asyncio.gather(_google_translate(title), _google_translate(outline))
    if r1 is None or r2 is None:
        return r1 or "", r2 or "", f"Google 翻译失败! {e1} {e2}"
    return r1, r2, None
