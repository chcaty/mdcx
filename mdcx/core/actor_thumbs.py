"""Resolve public actor portraits for NFO files without a media server connection."""

import asyncio
import json
import re
from urllib.parse import quote, urljoin, urlsplit

import aiofiles
from parsel import Selector

from ..config.manager import manager
from ..config.resources import resources
from ..models.log_buffer import LogBuffer

KRONE = "https://krone-web.jp/model/"
LIGHT = "https://lightpro.jp/talent/"


def _key(name: str) -> str:
    return "".join(name.split()).casefold()


def _aliases(name: str) -> list[str]:
    data = resources.get_actor_data(name)
    return list(dict.fromkeys(_key(x) for x in [name, data["jp"], *data["keyword"]] if x))


def _directory(url: str, text: str) -> dict[str, str]:
    page = Selector(text=text)
    portraits = {}
    if url == KRONE:
        cards, label, image = ".model_item", ".model_item_title", ".model_thumb img"
        prefix = "/wp-content/uploads/"
    else:
        cards, label, image = 'a[href*="talent/"]', ".name .main", ".photo img"
        prefix = "/img/talent/"
    for card in page.css(cards):
        name = _key(card.css(label).xpath("string(.)").get(""))
        src = urljoin(url, card.css(image + "::attr(src)").get(""))
        parsed = urlsplit(src)
        if (
            name
            and parsed.scheme == "https"
            and parsed.netloc == urlsplit(url).netloc
            and parsed.path.startswith(prefix)
            and not re.search(r"noimage|dummy|placeholder|blank", parsed.path, re.I)
        ):
            portraits[name] = src
    return portraits


async def _gfriends() -> dict[str, str]:
    repo = str(manager.config.gfriends_github).rstrip("/").replace("github.com/", "raw.githubusercontent.com/")
    root = f"{repo}/master"
    tree, _ = await manager.computed.async_client.get_json(f"{root}/Filetree.json")
    records = {}
    if isinstance(tree, dict) and isinstance(tree.get("Content"), dict):
        for group, files in sorted(tree["Content"].items()):
            if isinstance(files, dict):
                for key, value in files.items():
                    if isinstance(value, str):
                        records.setdefault(key, f"{root}/Content/{group}/{value}")
    if not records:
        # 已有头像工具的缓存是文件名到完整 URL 的映射。只复用当前配置的仓库。
        try:
            async with aiofiles.open(resources.u("gfriends.json"), encoding="utf-8") as f:
                records = json.loads(await f.read())
        except (OSError, ValueError):
            return {}
    index = {}
    for filename, url in records.items():
        name, _, ext = filename.rpartition(".")
        if (
            name
            and ext.lower() in ("jpg", "jpeg", "png", "webp")
            and isinstance(url, str)
            and url.startswith(f"{root}/Content/")
            and url.startswith("https://")
        ):
            index.setdefault(_key(name), quote(url, safe=":/?&=%+-._~"))
    return index


class ActorThumbs:
    """A scrape batch shares each directory, including failed lookups."""

    def __init__(self):
        self._indexes: dict[str, dict[str, str]] = {}
        self._lock = asyncio.Lock()

    async def _index(self, source: str) -> dict[str, str]:
        async with self._lock:
            if source not in self._indexes:
                try:
                    async with asyncio.timeout(12):
                        if source == "Gfriends":
                            index = await _gfriends()
                        else:
                            html, _ = await manager.computed.async_client.get_text(source)
                            index = _directory(source, html) if html else {}
                except Exception as exc:
                    LogBuffer.log().write(f"\n 头像来源 {source} 读取失败 ({type(exc).__name__})")
                    index = {}
                self._indexes[source] = index
            return self._indexes[source]

    async def resolve(self, names: list[str]) -> dict[str, str]:
        pending = {name: _aliases(name) for name in names if name and name != manager.config.actor_no_name}
        result = {}
        for source in ("Gfriends", KRONE, LIGHT):
            if not pending:
                break
            index = await self._index(source)
            for name, aliases in list(pending.items()):
                for alias in aliases:
                    if alias in index:
                        result[name] = index[alias]
                        del pending[name]
                        break
        if result or pending:
            LogBuffer.log().write(f"\n NFO 演员头像 {len(result)}/{len(result) + len(pending)}")
        return result
