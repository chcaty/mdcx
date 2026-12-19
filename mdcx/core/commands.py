"""桌面端、工具及 HTTP 入口共用的刮削请求。"""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from types import MappingProxyType
from typing import NamedTuple

from ..models.enums import FileMode
from ..models.flags import _Flags
from .control import BatchHandle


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
    launch: Callable[[ScrapeRequest], BatchHandle | None]
    resolve_url: Callable[[str], tuple[str | None, str]]
    pending: dict[Path, tuple[str, str, str]]

    current: BatchHandle | None = field(default=None, init=False)
    _idle: _Flags = field(default_factory=_Flags, init=False)

    @property
    def state(self) -> _Flags:
        return self.current.flags if self.current is not None else self._idle

    def save_remaining(self) -> None:
        if self.current is not None and not self.current.future.done():
            self.current.history.save_remaining()

    def _submit(self, request: ScrapeRequest) -> BatchHandle | None:
        handle = self.launch(request)
        self.current = handle
        return handle

    def start(self, paths: Sequence[Path] | None = None) -> BatchHandle | None:
        return self._submit(ScrapeRequest(paths=None if paths is None else tuple(paths)))

    def single(self, path: Path, url: str) -> BatchHandle | None:
        website, normalized = self.resolve_url(url.strip())
        if not website:
            raise UnsupportedSite("Unsupported URL")
        return self._submit(ScrapeRequest(FileMode.Single, (path,), {path: Override(url=normalized, website=website)}))

    def queue(self, path: Path, value: tuple[str, str, str]) -> None:
        if self.current is not None and not self.current.future.done():
            self.current.flags.again_dic[path] = value
        else:
            self.pending[path] = value
            self.retry()

    def retry(self) -> BatchHandle | None:
        if not self.pending:
            return
        overrides = {path: Override(*value) for path, value in self.pending.items()}
        self.pending.clear()
        try:
            return self._submit(ScrapeRequest(FileMode.Again, tuple(overrides), overrides))
        except Exception:
            for path, value in overrides.items():
                self.pending.setdefault(path, value)
            raise
