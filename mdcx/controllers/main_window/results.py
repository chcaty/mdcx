"""刮削列表的记录绑定、详情展示和异步图片预览。"""

import asyncio
from collections.abc import Callable, Coroutine
from concurrent.futures import Future
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from PyQt5.QtCore import Qt
from PyQt5.QtGui import QPixmap
from PyQt5.QtWidgets import QLabel, QTreeWidgetItem

from ...config.enums import NfoInclude
from ...config.models import Config
from ...image import Preview, read_preview
from ...models.types import CrawlersResult, ShowData

if TYPE_CHECKING:
    from ...views.MDCx import Ui_MDCx


def _label(label: QLabel, value: str, limit: int | None = None, *, trim: int = 1, fallback: str = "") -> None:
    label.setToolTip(value)
    text = value or fallback
    if limit is not None and len(text) > limit:
        text = text[: limit - trim] + "……"
    label.setText(text)


@dataclass(slots=True)
class ResultPresenter:
    ui: "Ui_MDCx"
    submit: Callable[[Coroutine[Any, Any, None]], Future[None]]
    emit: Callable[[int, Preview, Preview], None]
    read: Callable[..., Preview] = read_preview
    _version: int = field(default=0, init=False)
    pending: Future[None] | None = field(default=None, init=False)

    def selected(self) -> ShowData | None:
        items = self.ui.treeWidget_number.selectedItems()
        return items[0].data(0, Qt.UserRole) if items else None

    def append(self, parent: QTreeWidgetItem, result: ShowData, number: str) -> bool:
        if not result.data.number:
            result.data.number = number
        node = QTreeWidgetItem([result.show_name])
        node.setData(0, Qt.UserRole, result)
        parent.addChild(node)
        return self.selected() is None and self.ui.widget_nfo.isHidden()

    def details(self, data: CrawlersResult, config: Config) -> None:
        ui = self.ui
        _label(ui.label_number, data.number, 11)
        actor = data.all_actor if data.all_actor and NfoInclude.ACTOR_ALL in config.nfo_include_new else data.actor
        _label(ui.label_actor, str(actor), 10, fallback=config.actor_no_name if data.number else "")
        _label(ui.label_title, data.title.split("\n")[0].strip(" :"), 27, trim=2)
        _label(ui.label_outline, str(data.outline), 38, trim=2)
        _label(ui.label_tag, str(data.tag).strip(" [',']").replace("'", ""), 76)
        _label(ui.label_release, str(data.release))
        _label(ui.label_runtime, f"{data.runtime} 分钟" if data.runtime else "")
        _label(ui.label_director, str(data.director))
        _label(ui.label_series, str(data.series), 32)
        _label(ui.label_studio, data.studio)
        _label(ui.label_publish, data.publisher)
        ui.label_poster.setToolTip("点击裁剪图片")
        ui.label_thumb.setToolTip("点击裁剪图片")

    def refresh(self, result: ShowData | None) -> None:
        self._version += 1
        if self.pending is not None:
            self.pending.cancel()
            self.pending = None
        ui = self.ui
        enabled = ui.checkBox_cover.isChecked()
        ui.label_poster.setText("暂无封面图" if enabled else "封面图")
        ui.label_thumb.setText("暂无缩略图" if enabled else "缩略图")
        ui.label_poster.resize(156, 220)
        ui.label_thumb.resize(328, 220)
        ui.label_poster_size.clear()
        ui.label_thumb_size.clear()
        if enabled and result is not None:
            other = result.other
            if other.poster_path or other.thumb_path or other.fanart_path:
                self.pending = self.submit(self._load(self._version, result))

    async def _load(self, version: int, result: ShowData) -> None:
        other, data = result.other, result.data
        poster = await asyncio.to_thread(self.read, other.poster_path, poster=True, source=data.poster_from)
        thumb = await asyncio.to_thread(
            self.read, other.thumb_path, poster=False, source=data.thumb_from, fallback=other.fanart_path
        )
        self.emit(version, poster, thumb)

    def display(self, version: int, poster: Preview, thumb: Preview) -> None:
        # 取消任务无法撤回已排队的 Qt 信号，应用图片前仍需在主线程检查。
        if version != self._version:
            return
        descriptions = []
        for label, preview in ((self.ui.label_poster, poster), (self.ui.label_thumb, thumb)):
            if preview.image is None:
                label.setText(preview.text)
            else:
                pixmap = QPixmap.fromImage(preview.image)
                label.resize(pixmap.size())
                label.setPixmap(pixmap)
                descriptions.append(preview.text)
        self.ui.label_poster_size.setText(" ".join(descriptions))
