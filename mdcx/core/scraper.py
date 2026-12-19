import asyncio
import time
import traceback
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING
from weakref import WeakValueDictionary

from ..config.enums import Switch
from ..config.models import Config
from ..models.enums import FileMode
from ..models.flags import _Flags
from ..models.log_buffer import LogBuffer
from ..models.types import FileInfo
from ..utils import get_current_time, get_real_time
from .batch_files import BatchFiles
from .batch_report import BatchReport
from .commands import Override, ScrapeRequest
from .pipeline import FilePipeline, Result

if TYPE_CHECKING:
    from ..server.signals import ServerSignals
    from ..signals import Signals


class StopScrape(Exception): ...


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
    report: BatchReport = field(init=False)
    _file_locks: WeakValueDictionary[str, asyncio.Lock] = field(default_factory=WeakValueDictionary, init=False)

    def __post_init__(self):
        self.report = BatchReport(self.flags, self.events, self.files)

    async def run(self) -> None:
        try:
            exit_requested = await self._run()
        finally:
            await self.close()
        if exit_requested:
            self.events.exec_exit_app.emit()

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

            self.flags.next_start_time = time.time()

            # 创建信号量来限制并发数量
            semaphore = asyncio.Semaphore(thread_number)

            async def limited_scrape_exec_thread(task):
                async with semaphore:
                    await self.process_one_file(task)

            # 异步并发
            tasks = [asyncio.create_task(limited_scrape_exec_thread(item)) for item in task_list]
            try:
                await asyncio.gather(*tasks)
            finally:
                for job in tasks:
                    if not job.done():
                        job.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)
            self.events.label_result.emit(f" 刮削中：0 成功：{self.flags.succ_count} 失败：{self.flags.fail_count}")
            await self.files.flush()  # 保存成功列表
            if self.events.stop:
                return False

        self.events.show_log_text("================================================================================")
        await self.files.clean(movie_path, file_mode)
        self.report.summary(task_count)

        await self.after_batch()
        self.events.reset_buttons_status.emit()
        if self.flags.again_dic:
            self.retry()
        if Switch.AUTO_EXIT in self.config.switch_on:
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
        # 获取顺序
        file_path, count, count_all = task
        self.flags.counting_order += 1
        count = self.flags.counting_order

        # 名字缩写
        show_name = file_path.name
        if len(show_name) > 40:
            show_name = show_name[:40] + "..."

        # 处理间歇任务
        while (
            self.config.main_mode != 4
            and Switch.REST_SCRAPE in self.config.switch_on
            and count - self.flags.rest_now_begin_count > self.config.rest_count
        ):
            self._check_stop(show_name)
            await asyncio.sleep(1)

        # 非第一个加延时
        self.flags.scrape_starting += 1
        count = self.flags.scrape_starting
        thread_time = self.config.thread_time
        if count == 1 or thread_time == 0 or self.config.main_mode == 4:
            self.flags.next_start_time = time.time()
            self.events.show_log_text(
                f" 🕷 {get_current_time()} 开始刮削：{self.flags.scrape_starting}/{count_all} {show_name}"
            )
            thread_time = 0
        else:
            self.flags.next_start_time += thread_time

        # 计算本线程开始剩余时间, 休眠并定时检查是否手动停止
        remain_time = int(self.flags.next_start_time - time.time())
        if remain_time > 0:
            self.events.show_log_text(
                f" ⏱ {get_current_time()}（{remain_time}）秒后开始刮削：{count}/{count_all} {show_name}"
            )
            for i in range(remain_time):
                self._check_stop(show_name)
                await asyncio.sleep(1)

        self.flags.scrape_started += 1
        if count > 1 and thread_time != 0:
            self.events.show_log_text(
                f" 🕷 {get_current_time()} 开始刮削：{self.flags.scrape_started}/{count_all} {show_name}"
            )

        start_time = time.time()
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
                json_data, other = await self._process_one_file(file_info, file_mode)
            if json_data and other and self.config.main_mode == 4:
                number = json_data.number
        except Exception as e:
            self._check_stop(show_name)
            self.events.show_traceback_log(traceback.format_exc())
            self.events.show_log_text(traceback.format_exc())
            LogBuffer.error().write("scrape file error: " + str(e))
            LogBuffer.log().write("\n" + traceback.format_exc())

        # 显示刮削数据
        try:
            await self.report.record(file_info, file_path, number, (json_data, other))
        except Exception as e:
            self._check_stop(show_name)
            self.events.show_traceback_log(traceback.format_exc())
            self.events.show_log_text(traceback.format_exc())
            self.events.show_log_text(str(e))

        # 显示刮削结果
        try:
            self.report.progress(file_path, start_time, count_all)
            count = self.flags.scrape_done
        except Exception as e:
            self._check_stop(show_name)
            self.events.show_traceback_log(traceback.format_exc())
            self.events.show_log_text(traceback.format_exc())
            self.events.show_log_text(str(e))

        # 更新剩余任务
        try:
            try:
                self.flags.remain_list.remove(file_path)
                self.flags.can_save_remain = True
            except Exception as e1:
                self.events.show_log_text(f"remove:  {file_path}\n {str(e1)}\n {traceback.format_exc()}")
        except Exception as e:
            self._check_stop(show_name)
            self.events.show_traceback_log(traceback.format_exc())
            self.events.show_log_text(traceback.format_exc())
            self.events.show_log_text(str(e))

        # 处理间歇刮削
        try:
            if self.config.main_mode != 4 and Switch.REST_SCRAPE in self.config.switch_on:
                time_note = f" 🏖 已累计刮削 {count}/{count_all}，已连续刮削 {count - self.flags.rest_now_begin_count}/{self.config.rest_count}..."
                self.events.show_log_text(time_note)
                if count - self.flags.rest_now_begin_count >= self.config.rest_count:
                    if self.flags.scrape_starting > count:
                        time_note = f" 🏖 当前还存在 {self.flags.scrape_starting - count} 个已经在刮削的任务，等待这些任务结束将进入休息状态...\n"
                        self.events.show_log_text(time_note)
                        await self.flags.sleep_end.wait()  # 等待休眠结束
                    elif self.flags.sleep_end.is_set() and count < count_all:
                        self.flags.sleep_end.clear()  # 开始休眠
                        self.flags.rest_next_begin_time = time.time()  # 下一轮倒计时开始时间
                        time_note = f'\n ⏸ 休息 {self.flags.rest_time_convert} 秒，将在 <font color="red">{get_real_time(self.flags.rest_next_begin_time + self.flags.rest_time_convert)}</font> 继续刮削剩余的 {count_all - count} 个任务...\n'
                        self.events.show_log_text(time_note)
                        while (
                            Switch.REST_SCRAPE in self.config.switch_on
                            and time.time() - self.flags.rest_next_begin_time < self.flags.rest_time_convert
                        ):
                            if self.flags.scrape_starting > count:  # 如果突然调大了文件数量，这时跳出休眠
                                break
                            await asyncio.sleep(1)
                        self.flags.rest_now_begin_count = count
                        self.flags.sleep_end.set()  # 休眠结束，下一轮开始
                        self.flags.next_start_time = time.time() - self.config.thread_time
                    else:
                        await self.flags.sleep_end.wait()
        except Exception as e:
            self._check_stop(show_name)
            self.events.show_traceback_log(traceback.format_exc())
            self.events.show_log_text(traceback.format_exc())
            self.events.show_log_text(str(e))

    async def _process_one_file(self, file_info: FileInfo, file_mode: FileMode) -> Result:
        return await self.pipeline.run(file_info, file_mode)

    def _check_stop(self, show_name: str) -> None:
        if self.events.stop:
            self.flags.now_kill += 1
            self.events.show_log_text(
                f" 🕷 {get_current_time()} 已停止刮削：{self.flags.now_kill}/{self.flags.total_kills} {show_name}"
            )
            self.events.set_label_file_path.emit(
                f"⛔️ 正在停止刮削...\n   正在停止已在运行的任务线程（{self.flags.now_kill}/{self.flags.total_kills}）..."
            )
            raise StopScrape("手动停止刮削")
