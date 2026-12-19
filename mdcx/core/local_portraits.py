"""Store actor images beside the movie and produce paths as seen by Jellyfin."""

import os
import re
from io import BytesIO
from pathlib import Path, PurePosixPath, PureWindowsPath
from uuid import uuid4

from PIL import Image

EXTENSIONS = (".jpg", ".jpeg", ".png", ".webp")
MAX_BYTES = 16 * 1024 * 1024
FORMATS = ("JPEG", "PNG", "WEBP")


def jellyfin_path(path: Path, local_root: str, server_root: str) -> str:
    # Jellyfin stores the value verbatim. A relative path is not resolved against the movie.
    absolute = Path(os.path.abspath(path))
    if not local_root and not server_root:
        return str(absolute)
    target = PureWindowsPath(server_root)
    if not target.is_absolute():
        target = PurePosixPath(server_root)
    if not Path(local_root).is_absolute() or not target.is_absolute() or ".." in target.parts:
        raise ValueError("头像路径映射需要两端的绝对根目录")
    relative = absolute.relative_to(os.path.abspath(local_root))
    return str(target.joinpath(*relative.parts))


def _safe_name(name: str) -> bool:
    return bool(
        name
        and name == name.strip(" .")
        and not re.search(r'[<>:"/\\|?*\x00-\x1f]', name)
        and not re.match(r"^(?:CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\.|$)", name, re.I)
        and len(name.encode()) <= 240
    )


def _check_image(image: Image.Image) -> None:
    if image.width * image.height > 24_000_000:
        raise ValueError("头像格式或尺寸无效")
    image.load()


def existing_portrait(folder: Path, name: str) -> Path | None:
    if not _safe_name(name) or folder.is_symlink() or folder.is_junction():
        raise ValueError("不安全的头像文件名或目录")
    for ext in EXTENSIONS:
        path = folder / (name + ext)
        if path.is_symlink():
            raise ValueError("跳过头像符号链接")
        if path.is_file() and path.stat().st_size <= MAX_BYTES:
            try:
                with Image.open(path, formats=FORMATS) as image:
                    _check_image(image)
                return path
            except (OSError, ValueError, Image.DecompressionBombError):
                continue
    return None


def save_portrait(folder: Path, name: str, content: bytes) -> Path:
    if not content or len(content) > MAX_BYTES:
        raise ValueError("头像为空或超过大小限制")
    with Image.open(BytesIO(content), formats=FORMATS) as image:
        _check_image(image)
        existing = existing_portrait(folder, name)
        if existing:
            return existing
        target = folder / (name + ".jpg")
        folder.mkdir(exist_ok=True)
        # Use the same umask as the NFO. Private 0600 temporary files can be
        # unreadable when Jellyfin runs as a different local user.
        pending = folder / f".{uuid4().hex}.tmp"
        temp = pending.open("xb")
        try:
            with temp:
                if image.format == "JPEG":
                    temp.write(content)
                else:
                    image.convert("RGB").save(temp, "JPEG", quality=92)
            pending.replace(target)
        finally:
            pending.unlink(missing_ok=True)
        return target
