"""单站请求的限流、超时和身份校验。"""

import asyncio
import os
import re
from collections import defaultdict
from collections.abc import Awaitable, Callable
from dataclasses import replace
from typing import TYPE_CHECKING

from aiolimiter import AsyncLimiter

from ..config.enums import Website
from ..models.types import CrawlerInput, CrawlerResponse
from ..number import numbers_match, split_number

if TYPE_CHECKING:
    from ..crawler import CrawlerProviderProtocol


type SiteRequest = Callable[[CrawlerInput, Website], Awaitable[CrawlerResponse]]


class SiteRequests:
    def __init__(self, crawler_provider: "CrawlerProviderProtocol", *, concurrency: int, interval: float):
        self.crawler_provider = crawler_provider
        self._slots = defaultdict(lambda: asyncio.Semaphore(concurrency))
        self._rates = defaultdict(lambda: AsyncLimiter(1, interval))

    async def __call__(self, task_input: CrawlerInput, website: Website, timeout: float | None = 30) -> CrawlerResponse:
        """
        调用指定网站的爬虫函数

        Args:
            task_input (CrawlerInput): 包含爬虫所需的输入数据
            website (str): 网站名称
            timeout (float | None): 请求超时时间，默认为30秒

        Raises:
            asyncio.TimeoutError: 如果请求超时
            Exception: 爬虫函数抛出的异常
        """

        # 259LUXU-1111， mgstage 和 avsex 之外使用 LUXU-1111（素人番号时，short_number有值，不带前缀数字；反之，short_number为空)

        # 排队时间不计入单站请求超时，且不会占用其他站点的配额。
        async with self._slots[website]:
            await self._rates[website].acquire()
            crawler = await self.crawler_provider.get(website)
            if os.getenv("DEBUG"):
                timeout = None
            request = task_input.for_site(website)
            expected = request.number
            response = await asyncio.wait_for(crawler.run(request), timeout=timeout)
            # 进入字段合并或缓存前拦截整条冲突数据，避免演员、简介和备用图片串片。
            # 手工指定详情网址时允许纠正原文件名。特殊格式由对应站点核对。
            if response.data is not None and expected and not task_input.appoint_url:
                actual = response.data.number
                base = re.sub(r"(?<=\d)[A-Za-z]$", "", expected)
                if actual and split_number(base) and not numbers_match(expected, actual):
                    error = ValueError(f"{website} 返回番号不符，预期 {expected}，实际 {actual}")
                    return CrawlerResponse(debug_info=replace(response.debug_info, error=error))
            return response
