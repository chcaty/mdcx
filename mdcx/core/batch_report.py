import time
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

import aiofiles.os

from ..models.flags import _Flags
from ..models.log_buffer import LogBuffer
from ..models.types import FileInfo, ShowData
from ..utils import get_current_time, get_used_time, split_path
from .batch_files import BatchFiles
from .pipeline import Result

if TYPE_CHECKING:
    from ..server.signals import ServerSignals
    from ..signals import Signals


@dataclass(slots=True)
class BatchReport:
    flags: _Flags
    events: "Signals | ServerSignals"
    files: BatchFiles

    def summary(self, task_count: int) -> None:
        end_time = time.time()
        used_time = str(round((end_time - self.flags.start_time), 2))
        average_time = str(round((end_time - self.flags.start_time) / task_count, 2)) if task_count else used_time
        self.events.exec_set_processbar.emit(0)
        self.events.set_label_file_path.emit(f"🎉 恭喜！全部刮削完成！共 {task_count} 个文件！用时 {used_time} 秒")
        self.events.show_traceback_log(
            f"🎉 All finished!!! Total {task_count} , Success {self.flags.succ_count} , Failed {self.flags.fail_count} "
        )
        self.events.show_log_text(
            f" 🎉🎉🎉 All finished!!! Total {task_count} , Success {self.flags.succ_count} , Failed {self.flags.fail_count} "
        )
        self.events.show_log_text("================================================================================")
        if self.flags.failed_list:
            self.events.show_log_text("    *** Failed results ****")
            for i in range(len(self.flags.failed_list)):
                fail_path, fail_reson = self.flags.failed_list[i]
                self.events.show_log_text(f" 🔴 {i + 1} {fail_path}\n    {fail_reson}")
                self.events.show_log_text(
                    "================================================================================"
                )
        self.events.show_log_text(
            " ⏰ Start time".ljust(15)
            + ": "
            + time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(self.flags.start_time))
        )
        self.events.show_log_text(
            " 🏁 End time".ljust(15) + ": " + time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(end_time))
        )
        self.events.show_log_text(" ⏱ Used time".ljust(15) + f": {used_time}S")
        self.events.show_log_text(" 📺 Movies num".ljust(15) + f": {task_count}")
        self.events.show_log_text(" 🍕 Per time".ljust(15) + f": {average_time}S")
        self.events.show_log_text("================================================================================")
        self.events.show_scrape_info(f"🎉 刮削完成 {task_count}/{task_count}")

    async def record(
        self, file_info: FileInfo, file_path: Path, number: str, result: Result, *, move_failed: bool = True
    ) -> None:
        json_data, other = result
        file_show_name = file_info.file_show_name
        folder_old_path = file_info.folder_path
        show_data = ShowData.empty()
        show_data.file_info = file_info
        if json_data and other:
            show_data.data = json_data
            show_data.other = other
            self.flags.succ_count += 1
            show_data.show_name = (
                str(self.flags.count_claw)
                + "-"
                + str(self.flags.succ_count)
                + "."
                + file_show_name.replace(number, file_info.number)
                + ("-" if file_info.definition else "")
                + file_info.definition
            )
            if other.missing:
                show_data.show_name += f"  [缺项：{'、'.join(other.missing)}]"
                self.events.show_log_text(f" 🟠 {number} 文件已处理，缺项：{'、'.join(other.missing)}")
            self.events.show_list_name("succ", show_data, number)
        else:
            self.flags.fail_count += 1
            show_data.show_name = (
                str(self.flags.count_claw)
                + "-"
                + str(self.flags.fail_count)
                + "."
                + file_show_name.replace(number, file_info.number)
                + ("-" if file_info.definition else "")
                + file_info.definition
            )
            # 错误缓冲按任务隔离，切换到 GUI 线程前取得本条结果的错误。
            show_data.data.number = number
            show_data.data.title = LogBuffer.error().get()
            if e := show_data.data.title:
                LogBuffer.log().write(f"\n 🔴 [Failed] Reason: {e}")
                if "WinError 5" in e:
                    LogBuffer.log().write(
                        "\n 🔴 该问题为权限问题：请尝试以管理员身份运行，同时关闭其他正在运行的Python脚本！"
                    )
            try:
                fail_file_path = await self.files.failed(file_path, folder_old_path) if move_failed else file_path
                show_data.file_info.file_path = fail_file_path
            finally:
                self.events.show_list_name("fail", show_data, number)
            self.flags.failed_list.append((fail_file_path, LogBuffer.error().get()))
            await self._failed_file_info_show(str(self.flags.fail_count), fail_file_path, LogBuffer.error().get())
            self.events.view_failed_list_settext.emit(f"失败 {self.flags.fail_count}")

    def progress(self, file_path: Path, start_time: float, count_all: int) -> None:
        self.flags.scrape_done += 1
        count = self.flags.scrape_done
        progress_value = count / count_all * 100
        progress_percentage = f"{progress_value:.2f}%"
        used_time = get_used_time(start_time)
        scrape_info_begin = f"{count:d}/{count_all:d} ({progress_percentage}) round({self.flags.count_claw}) {split_path(file_path)[1]}    新的刮削线程"
        scrape_info_begin = "\n\n\n" + "👇" * 50 + "\n" + scrape_info_begin
        scrape_info_after = (
            f"\n 🕷 {get_current_time()} {count}/{count_all} {split_path(file_path)[1]} 刮削完成！用时 {used_time} 秒！"
        )
        self.events.show_log_text(scrape_info_begin + LogBuffer.log().get() + scrape_info_after)
        remain_count = self.flags.scrape_started - count
        if self.flags.scrape_started == count_all:
            self.events.show_log_text(f" 🕷 剩余正在刮削的线程：{remain_count}")
        self.events.label_result.emit(
            f" 刮削中：{remain_count} 成功：{self.flags.succ_count} 失败：{self.flags.fail_count}"
        )
        self.events.show_scrape_info(f"🔎 已刮削 {count}/{count_all}")

    async def _failed_file_info_show(self, count: str, p: Path, error_info: str) -> None:
        info_str = f"{'🔴 ' + count + '.':<3} {p} \n    所在目录: {p.parent} \n    失败原因: {error_info} \n"
        if await aiofiles.os.path.islink(p):
            info_str = f"{'🔴 ' + count + '.':<3} {p} \n    指向文件: {p.resolve()} \n    失败原因: {error_info} \n"
        self.events.logs_failed_show.emit(info_str)
