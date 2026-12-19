from mdcx.config.enums import Website
from mdcx.crawlers.base import GenericBaseCrawler, crawler_registry, get_crawler
from mdcx.web_async import AsyncWebClient


def test_crawler_classes():
    """测试所有注册的爬虫类可正常初始化."""
    async_client = AsyncWebClient(timeout=1)
    assert set(crawler_registry) == set(Website)
    for site in Website:
        crawler_class = get_crawler(site)
        assert crawler_class is not None, f"未找到 {site} 的爬虫"
        assert issubclass(crawler_class, GenericBaseCrawler)
        assert crawler_class.site() == site, f"{crawler_class} 的 site 方法返回值不正确"
        crawler_class(client=async_client)
