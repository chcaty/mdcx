from concurrent.futures import Future
from pathlib import Path
from unittest.mock import Mock

import pytest
from PyQt5.QtWidgets import QTreeWidgetItem

from mdcx.config.models import Config
from mdcx.controllers.main_window.results import ResultPresenter
from mdcx.image import Preview
from mdcx.models.types import ShowData


def result(number):
    entry = ShowData.empty()
    entry.show_name = "1-1.same"
    entry.data.number = number
    entry.other.poster_path = Path(number + "-poster.jpg")
    return entry


def test_tree_selection_uses_record_not_display_name():
    ui = Mock()
    ui.treeWidget_number.selectedItems.return_value = []
    presenter = ResultPresenter(ui, Mock(), Mock())
    parent = QTreeWidgetItem()
    a, b = map(result, ["OAE-320", "T38-069"])
    assert presenter.append(parent, a, "")
    ui.treeWidget_number.selectedItems.return_value = [parent.child(0)]
    assert not presenter.append(parent, b, "")
    assert presenter.selected() is a
    ui.treeWidget_number.selectedItems.return_value = [parent.child(1)]
    assert presenter.selected() is b
    b.data.title = "a" * 28 + "\nsecond"
    presenter.details(b.data, Config())
    ui.label_number.setText.assert_called_once_with("T38-069")
    ui.label_title.setText.assert_called_once_with("a" * 25 + "……")
    ui.label_title.setToolTip.assert_called_once_with("a" * 28)


@pytest.mark.asyncio
async def test_late_signal_cannot_replace_selected_image():
    queued = []
    jobs = []

    def submit(coro):
        future = Future()
        jobs.append((coro, future))
        return future

    def read(path, **kwargs):
        return Preview(None, str(path))

    ui = Mock()
    presenter = ResultPresenter(ui, submit, lambda *args: queued.append(args), read)
    for number in ["OAE-320", "T38-069"]:
        presenter.refresh(result(number))
        await jobs[-1][0]
    assert jobs[0][1].cancelled()
    presenter.display(*queued[1])
    presenter.display(*queued[0])
    ui.label_poster.setText.assert_called_with("T38-069-poster.jpg")
    ui.checkBox_cover.isChecked.return_value = False
    presenter.refresh(None)
    presenter.display(*queued[1])
    ui.label_poster.setText.assert_called_with("封面图")
