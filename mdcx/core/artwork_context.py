from dataclasses import dataclass

from ..config.computed import Computed
from ..config.models import Config
from ..models.flags import _Flags


@dataclass(frozen=True, slots=True)
class ArtworkContext:
    config: Config
    computed: Computed
    flags: _Flags

    @classmethod
    def current(cls) -> "ArtworkContext":
        """兼容直接调用单个图片函数的工具。"""
        from ..config.manager import manager
        from ..models.flags import Flags

        return cls(manager.config, manager.computed, Flags)
