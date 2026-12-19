from pathlib import Path
from unittest.mock import Mock

import pytest
from PyQt5.QtCore import QEvent
from PyQt5.QtWidgets import QApplication, QMainWindow, QTreeWidgetItem

from mdcx.config.manager import manager
from mdcx.config.models import Config
from mdcx.controllers.main_window import main_window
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
