import asyncio
import time
import traceback
from collections.abc import Awaitable, Callable
from contextlib import AbstractContextManager, AsyncExitStack, nullcontext
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING
from weakref import WeakValueDictionary

from ..base.path_claims import PathBusy
from ..config.enums import Switch
from ..config.models import Config
from ..models.enums import FileMode
from ..models.flags import _Flags
from ..models.log_buffer import LogBuffer
from ..models.types import FileInfo
from ..runtime import BatchRuntime
from ..utils import get_current_time, get_real_time
from .batch_files import BatchFiles
from .batch_report import BatchReport
from .commands import Override, ScrapeRequest
from .control import BatchControl
from .pipeline import FilePipeline, Result

if TYPE_CHECKING:
    from ..server.signals import ServerSignals
    from ..signals import Signals


@dataclass
class Scraper:
    request: ScrapeRequest
    pipeline: FilePipeline
    config: Config
    flags: _Flags
    events: "Signals | ServerSignals"
    files: BatchFiles
    after_batch: Callable[[], Awaitable[None]]
    retry: Callable[[], None]
    close: Callable[[], Awaitable[None]]
    control: BatchControl = field(default_factory=BatchControl)
    runtime: BatchRuntime | None = None
    protect: Callable[[Path], AbstractContextManager] = nullcontext
    report: BatchReport = field(init=False)
    _file_locks: WeakValueDictionary[str, asyncio.Lock] = field(default_factory=WeakValueDictionary, init=False)

    def __post_init__(self):
        self.report = BatchReport(self.flags, self.events, self.files)
        self.flags.rest_time_convert = int(self.config.rest_time.total_seconds())

    async def run(self) -> None:
        self.control.attach()
        scope = self.runtime.activate() if self.runtime is not None else nullcontext()
        with scope:
            async with AsyncExitStack() as cleanup:
                cleanup.callback(self.events.reset_buttons_status.emit)
                cleanup.push_async_callback(self.close)
                if self.runtime is not None:
                    cleanup.push_async_callback(asyncio.to_thread, self.files.history.save_remaining)
                    cleanup.push_async_callback(self.files.flush)
                cleanup.callback(self.control.detach)
                await self.control.checkpoint()
                if self.runtime is not None:
                    await asyncio.to_thread(self.files.history.load)
                try:
                    exit_requested = await self._run()
                except asyncio.CancelledError:
                    self.events.show_scrape_info("⛔️ 已手动停止！")
                    self.events.show_log_text(
                        f"已停止当前批次，完成 {self.flags.scrape_done}/{self.flags.total_count} 个文件"
                    )
                    raise
        if self.flags.again_dic:
            self.retry()
        elif exit_requested:
            self.events.exec_exit_app.emit()

    async def _schedule(self, tasks: list[tuple[Path, int, int]], concurrency: int) -> None:
        semaphore = asyncio.Semaphore(max(1, concurrency))

        async def limited(item: tuple[Path, int, int]) -> None:
            async with semaphore:
                await self.process_one_file(item)

        rest = Switch.REST_SCRAPE in self.config.switch_on and self.config.main_mode != 4
        size = max(1, self.config.rest_count) if rest else len(tasks)
        for start in range(0, len(tasks), size):
            if start:
                delay = self.flags.rest_time_convert
                self.events.show_log_text(
                    f" ⏸ 已完成 {start} 个文件，休息 {delay} 秒，将在 {get_real_time(time.time() + delay)} 继续"
                )
                await asyncio.sleep(delay)
            await self.control.checkpoint()
            self.flags.next_start_time = 0
            jobs = [asyncio.create_task(limited(item)) for item in tasks[start : start + size]]
            try:
                await asyncio.gather(*jobs)
            finally:
                for job in jobs:
                    if not job.done():
                        job.cancel()
                await asyncio.gather(*jobs, return_exceptions=True)

    async def _run(self) -> bool:
        self.flags.reset()
        file_mode = self.request.mode
        self.flags.scrape_start_time = time.time()  # 开始刮削时间
        self.flags.file_mode = file_mode  # 刮削模式（工具单文件或主界面/日志点开始正常刮削）

        self.events.show_scrape_info("🔎 正在刮削中...")

        self.events.set_main_info()  # 清空主界面显示信息
        thread_number = self.config.thread_number  # 线程数量
        thread_time = self.config.thread_time  # 线程延时
        self.events.label_result.emit(f" 刮削中：{0} 成功：{self.flags.succ_count} 失败：{self.flags.fail_count}")
        self.events.logs_failed_settext.emit("\n\n\n")

        # 日志页面显示开始时间
        self.flags.start_time = time.time()
        if file_mode == FileMode.Single:
            self.events.show_log_text("🍯 🍯 🍯 NOTE: 当前是单文件刮削模式！")
        elif file_mode == FileMode.Again:
            self.events.show_log_text(
                f"🍯 🍯 🍯 NOTE: 开始重新刮削！！！ 刮削文件数量（{len(self.request.paths or ())})"
            )
            n = 0
            for each_f, each_i in self.request.overrides.items():
                n += 1
                if each_i[0]:
                    self.events.show_log_text(f"{n} 🖥 File path: {each_f}\n 🚘 File number: {each_i[0]}")
                else:
                    self.events.show_log_text(f"{n} 🖥 File path: {each_f}\n 🌐 File url: {each_i[1]}")

        self.events.show_log_text("\n ⏰ Start time: " + time.strftime("%Y-%m-%d %H:%M:%S", time.localtime()))
        movie_path, movie_list = await self.files.discover(self.request)
        self.flags.remain_list = movie_list
        self.flags.can_save_remain = True

        task_count = len(movie_list)
        self.flags.total_count = task_count

        task_list = []
        for i, each in enumerate(movie_list, 1):
            task_list.append((each, i, task_count))

        if task_count:
            self.flags.count_claw += 1
            if self.config.main_mode == 4:
                self.events.show_log_text(f" 🕷 当前为读取模式，并发数（{thread_number}），线程延时（0）秒...")
            else:
                if task_count < thread_number:
                    thread_number = task_count
                self.events.show_log_text(f" 🕷 开启异步并发，并发数（{thread_number}），线程延时（{thread_time}）秒...")
            if Switch.REST_SCRAPE in self.config.switch_on and self.config.main_mode != 4:
                self.events.show_log_text(
                    f'<font color="brown"> 🍯 间歇刮削 已启用，连续刮削 {self.config.rest_count} 个文件后，将自动休息 {self.flags.rest_time_convert} 秒...</font>'
                )

            await self._schedule(task_list, thread_number)
            self.events.label_result.emit(f" 刮削中：0 成功：{self.flags.succ_count} 失败：{self.flags.fail_count}")
            await self.files.flush()  # 保存成功列表

        self.events.show_log_text("================================================================================")
        await self.files.clean(movie_path, file_mode)
        self.report.summary(task_count)

        await self.after_batch()
        if not self.flags.again_dic and Switch.AUTO_EXIT in self.config.switch_on:
            self.events.show_log_text("\n\n 🍔 已启用「刮削后自动退出软件」！")
            count = 5
            for i in range(count):
                self.events.show_log_text(f" {count - i} 秒后将自动退出！")
                await asyncio.sleep(1)
            return True
        return False

    async def process_one_file(self, task: tuple[Path, int, int]) -> None:
        try:
            await self._process(task)
        finally:
            LogBuffer.clear_task()

    async def _process(self, task: tuple[Path, int, int]) -> None:
        file_path, _, count_all = task
        show_name = file_path.name if len(file_path.name) <= 40 else file_path.name[:40] + "..."
        await self.control.checkpoint()
        interval = self.config.thread_time if self.config.main_mode != 4 else 0
        now = time.monotonic()
        start = max(now, self.flags.next_start_time)
        self.flags.next_start_time = start + interval
        if start > now:
            await asyncio.sleep(start - now)
            await self.control.checkpoint()
        self.flags.scrape_started += 1
        self.events.show_log_text(
            f" 🕷 {get_current_time()} 开始刮削：{self.flags.scrape_started}/{count_all} {show_name}"
        )

        start_time = time.time()
        try:
            with self.protect(file_path):
                await self._scrape_file(file_path, count_all)
        except PathBusy as exc:
            LogBuffer.error().write(str(exc))
            info = FileInfo.empty()
            info.file_path = file_path
            info.folder_path = file_path.parent
            info.file_show_name = info.number = file_path.stem
            await self.report.record(info, file_path, info.number, (None, None), move_failed=False)

        # 显示刮削结果
        try:
            self.report.progress(file_path, start_time, count_all)
        except Exception as e:
            self.events.show_traceback_log(traceback.format_exc())
            self.events.show_log_text(traceback.format_exc())
            self.events.show_log_text(str(e))

        if file_path in self.flags.remain_list:
            self.flags.remain_list.remove(file_path)
            self.flags.can_save_remain = True

    async def _scrape_file(self, file_path: Path, count_all: int) -> None:
        file_mode = self.request.mode

        # 获取文件基础信息
        file_info = await self.files.identify(file_path, self.request.overrides.get(file_path, Override()))
        number = file_info.number
        file_show_path = file_info.file_show_path

        # 显示刮削信息
        progress_value = self.flags.scrape_started / count_all * 100
        progress_percentage = f"{progress_value:.2f}%"
        self.events.exec_set_processbar.emit(int(progress_value))
        self.events.set_label_file_path.emit(
            f"正在刮削： {self.flags.scrape_started}/{count_all} {progress_percentage} \n {file_show_path}"
        )
        self.events.label_result.emit(
            f" 刮削中：{self.flags.scrape_started - self.flags.succ_count - self.flags.fail_count} 成功：{self.flags.succ_count} 失败：{self.flags.fail_count}"
        )
        LogBuffer.log().write("\n" + "👆" * 50)
        LogBuffer.log().write("\n 🙈 [file] " + str(file_info.file_path))
        LogBuffer.log().write("\n 🚘 [number] " + number)

        # 如果指定了单一网站，进行提示
        website_single = self.config.website_single
        if self.config.scrape_like == "single" and file_mode != FileMode.Single and self.config.main_mode != 4:
            LogBuffer.log().write(
                f"\n 😸 [Note] You specified 「 {website_single} 」, some videos may not have results! "
            )

        # 获取刮削数据
        json_data = None
        other = None
        try:
            # 同番号的分集可能共用图片和输出目录。串行写入，失败或取消时自动释放。
            async with self._file_locks.setdefault(number, asyncio.Lock()):
                await self.control.checkpoint()
                json_data, other = await self._process_one_file(file_info, file_mode)
            if json_data and other and self.config.main_mode == 4:
                number = json_data.number
        except PathBusy:
            raise
        except Exception as e:
            self.events.show_traceback_log(traceback.format_exc())
            self.events.show_log_text(traceback.format_exc())
            LogBuffer.error().write("scrape file error: " + str(e))
            LogBuffer.log().write("\n" + traceback.format_exc())

        # 显示刮削数据
        try:
            await self.report.record(file_info, file_path, number, (json_data, other))
        except Exception as e:
            self.events.show_traceback_log(traceback.format_exc())
            self.events.show_log_text(traceback.format_exc())
            self.events.show_log_text(str(e))

    async def _process_one_file(self, file_info: FileInfo, file_mode: FileMode) -> Result:
        return await self.pipeline.run(file_info, file_mode)
