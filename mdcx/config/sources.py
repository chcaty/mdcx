"""自动刮削取分类站点和字段来源的交集。专用番号的直连规则在 FileScraper 中。"""

from ..gen.field_enums import CrawlerResultFields as F
from .enums import Language
from .enums import Website as W

DEFAULT_SITE_GROUPS = {
    "website_youma": {
        W.JAVBUS,
        W.AVWHO,
        W.JAVCODEWIKI,
        W.VOICEAVI,
        W.KOYOICHI,
        W.OFFICIAL,
        W.IQQTV,
        W.JAV321,
        W.JAVDATABASE,
        W.XCITY,
        W.DAHLIA,
        W.FANTASTICA,
    },
    "website_wuma": {W.JAVBUS, W.IQQTV, W.JAV321},
    "website_suren": {W.JAVBUS, W.IQQTV, W.JAV321},
    "website_fc2": {W.FC2},
    "website_oumei": {W.JAVBUS, W.THEPORNDB},
    "website_guochan": {W.HSCANGKU},
}

# DMM、JavDB 等仅在用户自行启用相应分类来源时参与。
_OPTIONAL = [W.DMM, W.JAVDB, W.THEPORNDB]
_STUDIOS = [W.DAHLIA, W.FANTASTICA, W.OFFICIAL]
_TITLE = [W.JAVBUS, W.AVWHO, *_STUDIOS, W.XCITY, W.IQQTV, W.JAV321, W.FC2, W.HSCANGKU, *_OPTIONAL]
_PLOT = [*_STUDIOS, W.VOICEAVI, W.AVWHO, W.XCITY, W.IQQTV, W.JAV321, W.FC2, *_OPTIONAL, W.KOYOICHI]
_CAST = [
    W.JAVCODEWIKI,
    W.JAVBUS,
    W.AVWHO,
    *_STUDIOS,
    W.XCITY,
    W.IQQTV,
    W.JAV321,
    W.FC2,
    W.HSCANGKU,
    *_OPTIONAL,
    W.JAVDATABASE,
]
_CATALOG = [W.JAVBUS, *_STUDIOS, W.XCITY, W.IQQTV, W.JAV321, W.FC2, *_OPTIONAL]
_DETAILS = [W.JAVBUS, W.JAVCODEWIKI, *_STUDIOS, W.AVWHO, W.XCITY, W.JAV321]
_IMAGES = [W.JAVBUS, W.AVWHO, *_STUDIOS, W.XCITY, W.JAV321, W.FC2]

DEFAULT_FIELD_SITES = {
    F.TITLE: [*_TITLE, W.JAVDATABASE],
    F.ORIGINALTITLE: _TITLE,
    F.OUTLINE: _PLOT,
    F.ORIGINALPLOT: _PLOT,
    F.ACTORS: _CAST,
    F.ALL_ACTORS: [W.JAVCODEWIKI, W.JAVBUS, W.AVWHO, W.JAVDB, W.THEPORNDB, W.JAVDATABASE],
    F.TAGS: [W.JAVBUS, W.FANTASTICA, W.OFFICIAL, W.XCITY, W.IQQTV, W.JAV321, W.FC2, W.HSCANGKU, *_OPTIONAL],
    F.DIRECTORS: [W.JAVBUS, W.OFFICIAL, W.DAHLIA, W.AVWHO, W.XCITY, *_OPTIONAL],
    F.SERIES: _CATALOG,
    F.STUDIO: [*_DETAILS, W.IQQTV, W.FC2, *_OPTIONAL, W.JAVDATABASE],
    F.PUBLISHER: _CATALOG,
    F.THUMB: [*_IMAGES, W.IQQTV, W.HSCANGKU, *_OPTIONAL],
    F.POSTER: [*_IMAGES, *_OPTIONAL, W.JAVDATABASE],
    F.EXTRAFANART: _CATALOG,
    F.TRAILER: [W.DAHLIA, W.OFFICIAL, *_OPTIONAL],
    F.RELEASE: [*_DETAILS, W.IQQTV, W.FC2, *_OPTIONAL, W.JAVDATABASE],
    F.RUNTIME: [*_DETAILS, *_OPTIONAL, W.JAVDATABASE],
    F.SCORE: [W.JAV321, *_OPTIONAL],
    F.WANTED: [W.JAVDB],
}

DEFAULT_FIELD_LANGUAGES = {
    F.TITLE: Language.JP,
    F.OUTLINE: Language.JP,
    F.ACTORS: Language.JP,
    F.ALL_ACTORS: Language.JP,
    F.TAGS: Language.ZH_CN,
    F.DIRECTORS: Language.JP,
    F.SERIES: Language.JP,
    F.STUDIO: Language.JP,
    F.PUBLISHER: Language.JP,
}

# 上一版本的默认配置快照。只迁移完整匹配的分类和优先级，顺序变化视为用户自定义。
PREVIOUS_SITE_GROUPS = {
    "website_youma": (
        "avsex avwho dmm faleno fantastica giga iqqtv jav321 javbus javcodewiki "
        "javdatabase javday javdb love6 lulubar mgstage mywife official prestige voiceavi"
    ).split(),
    "website_wuma": "7mmtv airav freejavbt hdouban iqqtv jav321 javbus javdb".split(),
    "website_suren": "7mmtv avsex freejavbt jav321 javbus javdb mgstage".split(),
    "website_fc2": "7mmtv airav fc2 fc2club fc2hub freejavbt hdouban javdb".split(),
    "website_oumei": "hdouban javbus javdb theporndb".split(),
    "website_guochan": "cnmdb hdouban javday madouqu mdtv".split(),
}

PREVIOUS_FIELD_SITES = {
    F.TITLE: "javbus avwho dmm javdb official theporndb javdatabase".split(),
    F.ORIGINALTITLE: "javbus avwho dmm javdb official theporndb".split(),
    F.OUTLINE: "avwho voiceavi dmm official javbus javdb theporndb".split(),
    F.ORIGINALPLOT: "avwho voiceavi dmm official javbus javdb theporndb".split(),
    F.ACTORS: "javdb javcodewiki javbus avwho official dmm theporndb javdatabase".split(),
    F.ALL_ACTORS: "javdb javcodewiki javbus avwho theporndb javdatabase".split(),
    F.TAGS: "javbus official dmm javdb theporndb".split(),
    F.DIRECTORS: "javbus official dmm javdb avwho theporndb".split(),
    F.SERIES: "javbus official dmm javdb theporndb".split(),
    F.STUDIO: "javbus javcodewiki official dmm avwho javdb theporndb javdatabase".split(),
    F.PUBLISHER: "javbus official dmm javdb theporndb".split(),
    F.THUMB: "javbus avwho dmm theporndb javdb".split(),
    F.POSTER: "javbus avwho dmm theporndb javdb".split(),
    F.EXTRAFANART: "javbus dmm theporndb javdb".split(),
    F.TRAILER: "javbus official dmm javdb theporndb".split(),
    F.RELEASE: "javbus javcodewiki dmm avwho official javdb theporndb javdatabase".split(),
    F.RUNTIME: "javbus javcodewiki dmm avwho official javdb theporndb javdatabase".split(),
    F.SCORE: "javbus dmm javdb theporndb".split(),
    F.WANTED: "javbus dmm javdb".split(),
}
