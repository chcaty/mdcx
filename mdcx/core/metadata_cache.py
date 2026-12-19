"""单批次内按请求合并并发查找，缓存与文件无关的元数据副本。"""

import asyncio
from collections import OrderedDict
from collections.abc import Awaitable, Callable
from copy import deepcopy
from typing import TYPE_CHECKING
from weakref import WeakValueDictionary

from ..config.enums import Website
from ..models.types import CrawlersResult, CrawlTask

if TYPE_CHECKING:
    from ..config.models import Config


# 这些来源会使用文件名、路径或文件哈希，单凭番号无法确定对应作品。
_FILE_DEPENDENT = {
    Website.CABLEAV,
    Website.CNMDB,
    Website.HDOUBAN,
    Website.HSCANGKU,
    Website.JAVDAY,
    Website.MADOUQU,
    Website.MDTV,
    Website.THEPORNDB,
}


class MetadataCache:
    def __init__(self, capacity: int):
        self.capacity = capacity
        self._cache: OrderedDict[tuple, CrawlersResult] = OrderedDict()
        self._locks: WeakValueDictionary[tuple, asyncio.Lock] = WeakValueDictionary()

    def clear(self) -> None:
        self._cache.clear()

    async def resolve(
        self,
        config: "Config",
        task: CrawlTask,
        source: Website | set[Website],
        fetch: Callable[[], Awaitable[CrawlersResult | None]],
    ) -> CrawlersResult | None:
        sites = {source} if isinstance(source, Website) else source
        if (
            not self.capacity
            or not task.number
            or task.appoint_url
            or task.appoint_number
            or task.mosaic == "国产"
            or "." in task.number
            or sites.intersection(_FILE_DEPENDENT)
        ):
            return await fetch()

        # 缓存仅在当前批次内有效。语言、优先级、分类或专用路径分流不同，不能复用。
        order = tuple((field, cfg.language, tuple(cfg.site_prority)) for field, cfg in config.field_configs.items())
        route = source if isinstance(source, Website) else frozenset(source)
        mode = (config.scrape_like, config.main_mode, tuple(config.download_files))
        key = (task.number, task.short_number, task.mosaic, route, order, mode)
        async with self._locks.setdefault(key, asyncio.Lock()):
            if key in self._cache:
                self._cache.move_to_end(key)
                result = deepcopy(self._cache[key])
                result.site_log = f"\n 🌐 [website] {task.number} 命中本批次元数据缓存"
                return result
            result = await fetch()
            if result is not None and result.title:
                # 后续每份文件会独立更新演员、字幕、清晰度、图片路径等可变字段。
                self._cache[key] = deepcopy(result)
                if len(self._cache) > self.capacity:
                    self._cache.popitem(last=False)
            return result
