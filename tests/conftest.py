"""在收集测试、导入全局配置管理器之前隔离测试配置。"""

from pathlib import Path
from tempfile import TemporaryDirectory

import pytest

from mdcx import consts


def pytest_configure(config: pytest.Config) -> None:
    folder = TemporaryDirectory(prefix="mdcx-tests-")
    config.add_cleanup(folder.cleanup)
    patch = pytest.MonkeyPatch()
    config.add_cleanup(patch.undo)
    root = Path(folder.name)
    marker = root / "MDCx.config"
    marker.write_text(str(root / "config.json"), encoding="utf-8")
    patch.setattr(consts, "MARK_FILE", marker)
