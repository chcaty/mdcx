"""Resolve public actor portraits for NFO files without a media server connection."""

import asyncio
import json
import re
import time
from pathlib import Path
from tempfile import NamedTemporaryFile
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


def _repo() -> str:
    return str(manager.config.gfriends_github).rstrip("/").replace("github.com/", "raw.githubusercontent.com/")


async def _gfriends() -> dict[str, str]:
    root = f"{_repo()}/master"
    try:
        async with asyncio.timeout(15):
            tree, _ = await manager.computed.async_client.get_json(f"{root}/Filetree.json")
    except TimeoutError:
        tree = None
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


def _read_cache(path: Path, prefix: str) -> tuple[dict[str, str], bool]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            index = {k: v for k, v in data.items() if isinstance(v, str) and v.startswith(prefix)}
            return index, time.time() - path.stat().st_mtime < 86400
    except (OSError, ValueError):
        pass
    return {}, False


def _save_cache(path: Path, index: dict[str, str]) -> None:
    # 只缓存公开名录，不保存影片、查询记录和媒体文件路径。
    with NamedTemporaryFile(dir=path.parent, mode="w", encoding="utf-8", delete_on_close=False) as f:
        json.dump(index, f, ensure_ascii=False)
        f.close()
        Path(f.name).replace(path)


async def _load_index(source: str) -> dict[str, str]:
    if source == "Gfriends":
        path = resources.u("nfo-gfriends.json")
        prefix = f"{_repo()}/master/Content/"
    else:
        path = resources.u(f"nfo-{urlsplit(source).hostname}.json")
        prefix = f"https://{urlsplit(source).netloc}/"
    cached, fresh = await asyncio.to_thread(_read_cache, path, prefix)
    if cached and fresh:
        return cached
    index = {}
    try:
        if source == "Gfriends":
            index = await _gfriends()
        else:
            async with asyncio.timeout(12):
                html, _ = await manager.computed.async_client.get_text(source)
            if html:
                index = _directory(source, html)
    except Exception as exc:
        LogBuffer.log().write(f"\n 头像来源 {source} 读取失败 ({type(exc).__name__})")
    if not index:
        LogBuffer.log().write(f"\n 头像来源 {source} 暂不可用，{'使用缓存' if cached else '无缓存'}")
        return cached
    try:
        await asyncio.to_thread(_save_cache, path, index)
    except OSError:
        LogBuffer.log().write(f"\n 头像来源 {source} 缓存写入失败")
    return index


class ActorThumbs:
    """A scrape batch shares each directory, including failed lookups."""

    def __init__(self):
        self._indexes: dict[str, dict[str, str]] = {}
        self._lock = asyncio.Lock()

    async def _index(self, source: str) -> dict[str, str]:
        async with self._lock:
            if source not in self._indexes:
                self._indexes[source] = await _load_index(source)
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
