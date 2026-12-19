import re
from asyncio import AbstractEventLoop
from collections.abc import Callable

import httpx

from ..llm import LLMClient
from ..manual import ManualConfig
from ..signals import signal
from ..utils import executor, get_random_headers
from ..web_async import AsyncWebClient
from .crawler_options import OFFICIAL_SITES
from .enums import CleanAction
from .models import Config


class Computed:
    def __init__(
        self,
        config: Config,
        *,
        loop: AbstractEventLoop | None = executor._loop,
        log: Callable[[str], None] | None = None,
    ):
        self.can_clean = CleanAction.I_KNOW in config.clean_enable and CleanAction.I_AGREE in config.clean_enable

        self.random_headers = get_random_headers()

        proxy = config.proxy if config.use_proxy else None
        self.llm_client = LLMClient(
            api_key=config.translate_config.llm_key,
            base_url=config.translate_config.llm_url.unicode_string(),
            proxy=proxy,
            timeout=httpx.Timeout(config.timeout, read=config.translate_config.llm_read_timeout),
            rate=(max(config.translate_config.llm_max_req_sec, 1), max(1, 1 / config.translate_config.llm_max_req_sec)),
        )

        self.async_client = AsyncWebClient(
            loop=loop,
            proxy=proxy,
            retry=config.retry,
            timeout=config.timeout,
            log_fn=log if log is not None else signal.add_log,
        )

        self.official_websites = dict(OFFICIAL_SITES)

        self.escape_string_list = list(dict.fromkeys(k for k in config.string + ManualConfig.REPL_LIST if k.strip()))

        # 生成 Google 关键词列表 迁移自 ConfigV1.init
        temp_list = re.split(r"[,，]", ",".join(config.google_used))
        self.google_keyused = [each for each in temp_list if each.strip()]  # 去空
        temp_list = re.split(r"[,，]", ",".join(config.google_exclude))
        self.google_keyword = [each for each in temp_list if each.strip()]  # 去空

    async def close(self) -> None:
        try:
            await self.async_client.curl_session.close()
        finally:
            await self.llm_client.client.close()
