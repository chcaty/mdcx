"""只协调对同一物理路径的写入，不共享批次的缓存或结果。"""

from collections.abc import Iterator
from contextlib import contextmanager
from hashlib import sha256
from os.path import normcase
from pathlib import Path
from tempfile import gettempdir
from weakref import WeakValueDictionary

from filelock import FileLock, Timeout


def path_lock(path: Path) -> FileLock:
    # 锁放在本机临时目录，避免影响媒体库扫描及只读输入目录。
    key = sha256(normcase(str(path.resolve())).encode("utf-8", errors="surrogatepass")).hexdigest()
    folder = Path(gettempdir()) / "mdcx-path-locks"
    folder.mkdir(exist_ok=True)
    return FileLock(folder / f"{key}.lock", thread_local=False)


class PathBusy(Exception):
    """另一个批次正在处理此路径，保留输入文件供稍后重试。"""


class PathClaims:
    def __init__(self):
        # 同一批次的分集允许重入，沿用原来的番号锁与图片复用策略。
        self._held: WeakValueDictionary[Path, FileLock] = WeakValueDictionary()

    @contextmanager
    def hold(self, path: Path) -> Iterator[None]:
        key = path.resolve()
        lock = self._held.get(key)
        if lock is None:
            lock = path_lock(key)
            self._held[key] = lock
        try:
            lock.acquire(timeout=0)
        except (Timeout, OSError) as exc:
            raise PathBusy(f"无法独占文件，保留原文件并跳过本次处理：{path}") from exc
        try:
            yield
        finally:
            lock.release()
