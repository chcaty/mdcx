from collections.abc import Callable

from ..config.models import Website
from . import (
    airav,
    airav_cc,
    avsox,
    fantastica,
    freejavbt,
    getchu,
    getchu_dmm,
    giga,
    hscangku,
    iqqtv_new,
    javbus,
    javlibrary_new,
    mgstage,
    mywife,
    theporndb,
)
from .avsex import AvsexCrawler
from .avwho import AvWhoCrawler
from .base import get_crawler, register_crawler
from .base.compat import get_v1_crawler, register_v1_crawler
from .cableav import CableavCrawler
from .cnmdb import CnmdbCrawler
from .dahlia import DahliaCrawler
from .dmm_new import DmmCrawler
from .faleno import FalenoCrawler
from .fc2 import Fc2Crawler
from .fc2club import Fc2clubCrawler
from .fc2hub import Fc2hubCrawler
from .fc2ppvdb import Fc2ppvdbCrawler
from .hdouban import HdoubanCrawler
from .jav321 import Jav321Crawler
from .javcodewiki import JavCodeWikiCrawler
from .javdatabase import JavDatabaseCrawler
from .javday import JavDayCrawler
from .javdb_new import JavdbCrawler
from .kin8 import Kin8Crawler
from .love6 import Love6Crawler
from .lulubar import LulubarCrawler
from .madouqu import MadouquCrawler
from .mdtv import MdtvCrawler
from .mmtv import MmtvCrawler
from .official import OfficialCrawler
from .prestige import PrestigeCrawler
from .voiceavi import VoiceAviCrawler
from .xcity import XcityCrawler

CRAWLER_FUNCS: list[tuple[Website, Callable]] = [
    (Website.AIRAV_CC, airav_cc.main),  # lang
    (Website.AIRAV, airav.main),  # lang
    (Website.AVSOX, avsox.main),
    (Website.FANTASTICA, fantastica.main),
    (Website.FREEJAVBT, freejavbt.main),
    (Website.GETCHU_DMM, getchu_dmm.main),
    (Website.GETCHU, getchu.main),
    (Website.GIGA, giga.main),
    (Website.HSCANGKU, hscangku.main),
    (Website.IQQTV, iqqtv_new.main),  # lang
    (Website.JAVBUS, javbus.main),
    (Website.JAVLIBRARY, javlibrary_new.main),  # lang
    (Website.MGSTAGE, mgstage.main),
    (Website.MYWIFE, mywife.main),
    (Website.THEPORNDB, theporndb.main),
]


register_crawler(AvWhoCrawler)
register_crawler(DmmCrawler)
register_crawler(JavCodeWikiCrawler)
register_crawler(JavdbCrawler)
register_crawler(JavDatabaseCrawler)
register_crawler(VoiceAviCrawler)
register_crawler(AvsexCrawler)
register_crawler(CableavCrawler)
register_crawler(CnmdbCrawler)
register_crawler(DahliaCrawler)
register_crawler(FalenoCrawler)
register_crawler(Fc2Crawler)
register_crawler(Fc2clubCrawler)
register_crawler(Fc2hubCrawler)
register_crawler(Fc2ppvdbCrawler)
register_crawler(HdoubanCrawler)
register_crawler(Jav321Crawler)
register_crawler(JavDayCrawler)
register_crawler(Kin8Crawler)
register_crawler(Love6Crawler)
register_crawler(LulubarCrawler)
register_crawler(MadouquCrawler)
register_crawler(MdtvCrawler)
register_crawler(MmtvCrawler)
register_crawler(PrestigeCrawler)
register_crawler(XcityCrawler)
register_crawler(OfficialCrawler)
for site, func in CRAWLER_FUNCS:
    register_v1_crawler(site, func)


def get_crawler_compat(site: Website):
    c = get_crawler(site)
    if c is not None:
        return c
    return get_v1_crawler(site)
