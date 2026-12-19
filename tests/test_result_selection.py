from pathlib import Path
from unittest.mock import Mock

import pytest
from PyQt5.QtCore import QEvent
from PyQt5.QtGui import QColor, QImage
from PyQt5.QtWidgets import QApplication, QMainWindow, QTreeWidgetItem

from mdcx.config.manager import manager
from mdcx.config.models import Config
from mdcx.controllers.main_window import main_window
from mdcx.controllers.main_window.results import ResultPresenter
from mdcx.image import read_preview
from mdcx.models.types import ShowData


@pytest.fixture(scope="session")
def qt_app():
    return QApplication.instance() or QApplication(["mdcx-test", "-platform", "offscreen"])


@pytest.fixture
def window(monkeypatch, qt_app):
    # 使用真实控件和信号，跳过启动时的联网、读取用户配置及自动刮削。
    monkeypatch.setattr(manager, "config", Config())
    w = main_window.MyMAinWindow.__new__(main_window.MyMAinWindow)
    QMainWindow.__init__(w)
    w.Ui = main_window.Ui_MDCx()
    w.Ui.setupUi(w)
    w.results = ResultPresenter(w.Ui, main_window.executor.submit, w.set_pic_pixmap.emit)
    w.Ui.widget_nfo.hide()
    w.Ui.checkBox_cover.setChecked(False)
    w.item_succ = QTreeWidgetItem(w.Ui.treeWidget_number, ["成功"])
    w.item_fail = QTreeWidgetItem(w.Ui.treeWidget_number, ["失败"])
    w.Init_Singal()
    w.set_main_info(None)
    yield w
    w.deleteLater()
    qt_app.sendPostedEvents(None, QEvent.DeferredDelete)


def result(number, name=None):
    data = ShowData.empty()
    data.show_name = name or number
    data.data.number = number
    data.data.title = f"Title {number}"
    data.file_info.file_path = Path(f"{number}.mp4")
    return data


def test_batch_tracks_latest_until_user_selects_a_result(window):
    tree = window.Ui.treeWidget_number
    first = result("OAE-320")
    second = result("T38-069")
    window.show_list_name("succ", first)
    window.show_list_name("succ", second)
    assert window.show_data is second
    tree.setCurrentItem(window.item_succ.child(0))
    window.show_list_name("succ", result("SNOS-157"))
    assert window.show_data is first
    assert window.Ui.label_number.text() == "OAE-320"
    assert window.file_main_open_path == first.file_info.file_path
    tree.setCurrentItem(window.item_succ)
    window.show_list_name("succ", second)
    assert window.show_data is second


def test_duplicate_display_names_keep_details_and_nfo_bound_to_row(window, monkeypatch):
    first = result("OAE-320", "1-1.same")
    first.data.runtime = "110"
    second = result("T38-069", "1-1.same")
    tree = window.Ui.treeWidget_number
    window.show_list_name("succ", first)
    window.show_list_name("fail", second)
    window.Ui.widget_nfo.show()
    tree.setCurrentItem(window.item_succ.child(0))
    assert window.Ui.lineEdit_nfo_number.text() == "OAE-320"
    assert window.Ui.label_runtime.toolTip() == "110 分钟"
    window.Ui.lineEdit_nfo_title.setText("Edited")
    window.show_list_name("succ", result("SNOS-157", "1-1.same"))
    write = Mock(return_value=object())
    monkeypatch.setattr(main_window, "write_nfo", write)
    monkeypatch.setattr(main_window, "executor", Mock(run=Mock(return_value=True)))
    window.save_nfo_info()
    assert write.call_args.args[2] == Path("OAE-320.nfo")
    assert first.data.title == "Edited" and second.data.title == "Title T38-069"
    tree.setCurrentItem(window.item_fail.child(0))
    assert window.Ui.lineEdit_nfo_number.text() == "T38-069"
    assert window.Ui.label_runtime.toolTip() == ""
    assert window.file_main_open_path == second.file_info.file_path
    window.set_main_info(ShowData.empty())
    assert window.show_data is None and not tree.selectedItems()
    assert window.Ui.widget_nfo.isHidden()
    window.save_nfo_info()
    write.assert_called_once()


def test_queued_previews_cannot_overwrite_selection_or_disabled_cover(window, qt_app, tmp_path):
    image = QImage(260, 360, QImage.Format_RGB32)
    image.fill(QColor("red"))
    path = tmp_path / "poster.png"
    assert image.save(str(path))
    first = result("OAE-320")
    first.other.poster_path = path
    second = result("T38-069")
    second.other.fanart_path = path
    window.Ui.checkBox_cover.setChecked(True)
    window.show_list_name("succ", first)
    # 后台已完成，故意推迟 Qt 处理已入队的信号，直到用户切换条目。
    window.results.pending.result(timeout=5)
    window.show_list_name("succ", second)
    window.results.pending.result(timeout=5)
    qt_app.processEvents()
    assert window.Ui.label_poster.text() == "暂无封面图"
    assert window.Ui.label_thumb.pixmap() is not None
    assert window.Ui.label_poster_size.text().count("260*360") == 1
    window.Ui.treeWidget_number.setCurrentItem(window.item_succ.child(0))
    assert window.Ui.label_thumb.pixmap() is None
    assert not window.Ui.label_poster_size.text()
    window.results.pending.result(timeout=5)
    window.Ui.checkBox_cover.setChecked(False)
    qt_app.processEvents()
    assert window.Ui.label_poster.text() == "封面图"
    assert not window.Ui.label_poster_size.text()
    window.Ui.checkBox_cover.setChecked(True)
    window.results.pending.result(timeout=5)
    qt_app.processEvents()
    assert window.Ui.label_poster.pixmap() is not None
    assert window.Ui.label_thumb.text() == "暂无缩略图"
    window.set_main_info(None)
    assert window.Ui.label_poster.pixmap() is None


def test_preview_never_removes_an_unreadable_file(tmp_path):
    path = tmp_path / "incomplete.jpg"
    path.write_bytes(b"incomplete")
    preview = read_preview(path, poster=True, source="test")
    assert preview.image is None
    assert path.read_bytes() == b"incomplete"
