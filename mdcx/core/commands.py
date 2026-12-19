"""桌面端、工具及 HTTP 入口共用的刮削请求。"""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType
from typing import NamedTuple

from ..models.enums import FileMode


class Override(NamedTuple):
    number: str = ""
    url: str = ""
    website: str = ""


@dataclass(frozen=True, slots=True)
class ScrapeRequest:
    mode: FileMode = FileMode.Default
    paths: tuple[Path, ...] | None = None
    overrides: Mapping[Path, Override] = field(default_factory=dict)

    def __post_init__(self):
        object.__setattr__(self, "overrides", MappingProxyType(dict(self.overrides)))


class UnsupportedSite(ValueError):
    pass


@dataclass(slots=True)
class ScrapeService:
    launch: Callable[[ScrapeRequest], None]
    resolve_url: Callable[[str], tuple[str | None, str]]
    pending: dict[Path, tuple[str, str, str]]

    def start(self, paths: Sequence[Path] | None = None) -> None:
        self.launch(ScrapeRequest(paths=None if paths is None else tuple(paths)))

    def single(self, path: Path, url: str) -> None:
        website, normalized = self.resolve_url(url.strip())
        if not website:
            raise UnsupportedSite("Unsupported URL")
        self.launch(ScrapeRequest(FileMode.Single, (path,), {path: Override(url=normalized, website=website)}))

    def retry(self) -> None:
        if not self.pending:
            return
        overrides = {path: Override(*value) for path, value in self.pending.items()}
        self.pending.clear()
        try:
            self.launch(ScrapeRequest(FileMode.Again, tuple(overrides), overrides))
        except Exception:
            for path, value in overrides.items():
                self.pending.setdefault(path, value)
            raise
