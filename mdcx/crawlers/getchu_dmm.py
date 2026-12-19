from ..config.enums import Website
from .getchu import GetchuCrawler


class GetchuDmmCrawler(GetchuCrawler):
    """沿用组合来源的配置键，商品与 DL 链接使用相同的 Getchu 解析流程。"""

    @classmethod
    def site(cls) -> Website:
        return Website.GETCHU_DMM
