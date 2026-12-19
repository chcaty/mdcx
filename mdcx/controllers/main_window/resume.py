from pathlib import Path

from PyQt5.QtWidgets import QMessageBox

from ...config.enums import Switch
from ...config.manager import manager
from ...config.resources import resources
from ...core.commands import ScrapeService
from ...models.flags import Flags
from ...signals import signal
from ...utils.path import is_descendant


def get_remain_list(service: ScrapeService) -> bool:
    """This function is intended to be sync."""
    remain_list_path = resources.u("remain.txt")
    if not remain_list_path.is_file():
        return False
    remains = remain_list_path.read_text(encoding="utf-8").strip()
    remains = [p for path in remains.split("\n") if path.strip() and (p := Path(path.strip())).suffix]
    Flags.remain_list = remains
    if not len(Flags.remain_list) or Switch.REMAIN_TASK not in manager.config.switch_on:
        return False
    box = QMessageBox(QMessageBox.Information, "继续刮削", "上次刮削未完成，是否继续刮削剩余任务？")
    box.setStandardButtons(QMessageBox.Yes | QMessageBox.No | QMessageBox.Cancel)
    box.button(QMessageBox.Yes).setText("继续刮削剩余任务")
    box.button(QMessageBox.No).setText("从头刮削")
    box.button(QMessageBox.Cancel).setText("取消")
    box.setDefaultButton(QMessageBox.No)
    reply = box.exec()
    if reply == QMessageBox.Cancel:
        return True  # 不刮削
    if reply == QMessageBox.No:
        return False  # 从头刮削

    movie_path = manager.config.media_path
    if movie_path == "":
        movie_path = manager.data_folder
    movie_path = Path(movie_path)

    p = Flags.remain_list[0]
    if not is_descendant(p, movie_path):
        box = QMessageBox(
            QMessageBox.Warning,
            "提醒",
            f"很重要！！请注意：\n当前待刮削目录：{movie_path}\n剩余任务文件路径：{p.resolve()}\n"
            "文件不在当前待刮削目录中, 可能是使用其他配置扫描的！\n"
            "请确认成功输出目录和失败目录是否正确！如果配置不正确，继续刮削可能会导致文件被移动到新配置的输出位置！\n是否继续刮削？",
        )
        box.setStandardButtons(QMessageBox.Yes | QMessageBox.No)
        box.button(QMessageBox.Yes).setText("继续")
        box.button(QMessageBox.No).setText("取消")
        box.setDefaultButton(QMessageBox.No)
        reply = box.exec()
        if reply == QMessageBox.No:
            return True
    signal.show_log_text(f"🍯 🍯 🍯 NOTE: 继续刮削未完成任务！！！ 剩余未刮削文件数量（{len(Flags.remain_list)})")
    service.start(Flags.remain_list)
    return True
