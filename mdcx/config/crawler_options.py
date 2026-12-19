"""站点实例只接收该站需要的配置，不持有完整的用户配置或其他站点凭据。"""

from dataclasses import dataclass, field
from types import MappingProxyType
from typing import TYPE_CHECKING

from ..manual import ManualConfig
from ..runtime import current_runtime
from .enums import FieldRule, Switch, Website

if TYPE_CHECKING:
    from .models import Config


OFFICIAL_SITES = MappingProxyType(
    {prefix: url for url, prefixes in ManualConfig.OFFICIAL.items() for prefix in prefixes.upper().split("|")}
)


@dataclass(frozen=True, slots=True)
class CrawlerOptions:
    cookie: str = field(default="", repr=False)
    api_token: str = field(default="", repr=False)
    use_file_hash: bool = True
    seller_as_actor: bool = False

    @classmethod
    def for_site(cls, config: "Config", site: Website) -> "CrawlerOptions":
        if site == Website.JAVBUS:
            return cls(cookie=config.javbus)
        if site == Website.JAVDB:
            return cls(cookie=config.javdb)
        if site == Website.THEPORNDB:
            return cls(
                api_token=config.theporndb_api_token, use_file_hash=Switch.THEPORNDB_NO_HASH not in config.switch_on
            )
        if site in (Website.FC2, Website.FC2HUB, Website.FC2CLUB, Website.FC2PPVDB):
            return cls(seller_as_actor=FieldRule.FC2_SELLER in config.fields_rule)
        return cls()

    @classmethod
    def standalone(cls, site: Website) -> "CrawlerOptions":
        """兼容直接构造单个爬虫的调用方，批次和命令行使用显式注入。"""

        return cls.for_site(current_runtime().config, site)
