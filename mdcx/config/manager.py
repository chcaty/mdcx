import json
import os
import os.path
from collections.abc import Callable
from pathlib import Path

from ..consts import MAIN_PATH, MARK_FILE
from .computed import Computed
from .models import Config
from .v1 import ConfigV1, load_v1


class ConfigManager:
    def __init__(
        self,
        *,
        mark_file: Path | None = None,
        default_path: Path | None = None,
        compute: Callable[[Config], Computed] = Computed,
    ):
        self._mark_file = mark_file if mark_file is not None else MARK_FILE
        self._compute = compute
        self.last_migrations: list[str] = []
        if not self._mark_file.is_file():  # 标记文件不存在
            self.path = default_path if default_path is not None else MAIN_PATH / "config.json"
        else:
            self._path = Path(self.read_mark_file())
            self.data_folder, self.file = self._path.parent, self._path.name
        if not os.path.exists(self._path):  # 配置文件不存在, 写入默认值
            if self._path.suffix == ".ini":
                self.path = self._path.with_suffix(".json")
            self.reset()
        self.load()

    @property
    def path(self) -> Path:
        return self._path

    @path.setter
    def path(self, path: str | Path):
        p = Path(path)
        self.data_folder, self.file = p.parent, p.name
        self.write_mark_file(p)  # 更新标记文件路径
        self._path = p

    def apply(self, config: Config) -> None:
        """配置与由它派生的运行时参数同时切换。"""
        computed = self._compute(config)
        self.config, self.computed = config, computed

    @staticmethod
    def read_config(path: Path) -> tuple[Config, list[str]]:
        """读取并迁移一份配置，供新任务使用，不切换应用当前配置。"""
        data = json.loads(path.read_text(encoding="UTF-8"))
        migrations = Config.update(data)
        return Config.model_validate(data), migrations

    def load(self) -> list[str]:
        self.last_migrations = []
        if self._path.suffix == ".ini":  # handle v1 config
            return self.handle_v1()
        try:
            config, self.last_migrations = self.read_config(self._path)
            self.apply(config)
            return []
        except Exception as e:
            self.apply(Config())
            msg = f" 配置文件 {self._path} 验证失败. 错误信息: \n{str(e)}"
            return msg.splitlines()

    def handle_v1(self):
        v2path = self.path.with_suffix(".v2.json")
        v1path = self.path
        if os.path.exists(v2path):
            self.path = v2path
            return [f"[V1] {v1path} 是旧版配置文件, 对应的新版配置文件已存在, 改为加载新版配置: {v2path}"] + self.load()

        d, errors = load_v1(self.path)
        self.path = v2path
        errors = [
            f"[V1] {v1path} 是旧版配置文件, 将自动转换为新版配置并保存到 {v2path}",
            "[V1] 旧版配置文件不会被删除. 当保存配置时, 仅会写入新版配置文件, 后续会自动使用新版配置文件",
        ] + errors
        config_v1 = ConfigV1(**d)
        config_v1.init()
        self.apply(config_v1.to_pydantic_model())
        self.save()
        return errors

    def save(self):
        self._path.write_text(self.config.model_dump_json(indent=2), encoding="UTF-8")

    def reset(self):
        """写入默认配置"""
        self.write_default(self._path)

    @staticmethod
    def write_default(path: Path, *, exclusive: bool = False) -> None:
        with path.open("x" if exclusive else "w", encoding="UTF-8") as stream:
            stream.write(Config().model_dump_json(indent=2))

    def list_configs(self) -> list[str]:
        """列出配置文件夹中的所有配置文件名."""
        if not self._path.parent.exists():
            return []
        return [f.name for f in self._path.parent.iterdir() if f.suffix in (".json", ".ini")]

    def write_mark_file(self, path: str | Path):
        self._mark_file.parent.mkdir(parents=True, exist_ok=True)
        self._mark_file.write_text(str(path), encoding="UTF-8")

    def read_mark_file(self) -> str:
        return self._mark_file.read_text(encoding="UTF-8").strip()


manager = ConfigManager()


def get_new_str(a: str, wanted=False):
    return a
