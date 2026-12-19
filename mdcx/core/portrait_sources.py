import asyncio
import json
import re
import time
from dataclasses import dataclass
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import quote, urljoin, urlsplit

import aiofiles
from parsel import Selector

from ..config.models import Config
from ..config.resources import Resources
from ..models.log_buffer import LogBuffer
from ..web_async import AsyncWebClient

KRONE = "https://krone-web.jp/model/"
LIGHT = "https://lightpro.jp/talent/"


def _key(name: str) -> str:
    return "".join(name.split()).casefold()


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


@dataclass(slots=True)
class PortraitSources:
    """头像源、别名及缓存路径均由当前批次提供。"""

    config: Config
    resources: Resources
    client: AsyncWebClient

    def aliases(self, name: str) -> list[str]:
        data = self.resources.get_actor_data(name)
        return list(dict.fromkeys(_key(x) for x in [name, data["jp"], *data["keyword"]] if x))

    def _repo(self) -> str:
        return str(self.config.gfriends_github).rstrip("/").replace("github.com/", "raw.githubusercontent.com/")

    async def _gfriends(self) -> dict[str, str]:
        root = f"{self._repo()}/master"
        try:
            async with asyncio.timeout(15):
                tree, _ = await self.client.get_json(f"{root}/Filetree.json")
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
                async with aiofiles.open(self.resources.u("gfriends.json"), encoding="utf-8") as f:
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

    async def load_index(self, source: str) -> dict[str, str]:
        if source == "Gfriends":
            path = self.resources.u("nfo-gfriends.json")
            prefix = f"{self._repo()}/master/Content/"
        else:
            path = self.resources.u(f"nfo-{urlsplit(source).hostname}.json")
            prefix = f"https://{urlsplit(source).netloc}/"
        cached, fresh = await asyncio.to_thread(_read_cache, path, prefix)
        if cached and fresh:
            return cached
        index = {}
        try:
            if source == "Gfriends":
                index = await self._gfriends()
            else:
                async with asyncio.timeout(12):
                    html, error = await self.client.get_text(source)
                if html:
                    index = _directory(source, html)
                elif error and "等待页" in error:
                    LogBuffer.log().write(f"\n 头像来源 {source} 返回等待页")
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

    def trusted_portrait(self, url: str) -> bool:
        # NFO 文件可能来自外部，不能按其中的任意地址发起请求。
        return url.startswith("https://") and url.startswith(
            (
                f"{self._repo()}/master/Content/",
                "https://krone-web.jp/wp-content/uploads/",
                "https://lightpro.jp/img/talent/",
                "https://www.javdatabase.com/idolimages/thumb/",
            )
        )
