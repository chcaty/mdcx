"""采集、整理字段和视频属性。仅在要写新 NFO 时处理翻译和名称映射。"""

from dataclasses import dataclass

from ..config.models import Config
from ..models.enums import FileMode
from ..models.log_buffer import LogBuffer
from ..models.types import CrawlersResult, FileInfo
from .file_crawler import FileScraper
from .nfo_reader import restore_missing_outline
from .pipeline import Movie
from .translate import translate_actor, translate_info, translate_title_outline
from .utils import (
    add_definition_tag,
    deal_some_field,
    get_video_size,
    replace_special_word,
    replace_word,
    show_movie_info,
    show_result,
)


@dataclass(slots=True)
class MovieMetadata:
    source: FileScraper
    config: Config

    async def fetch(self, file: FileInfo, mode: FileMode, update: bool) -> Movie | None:
        task = file.crawl_task()
        data = await self.source.run(task, mode)
        if data is None:
            return None
        covers = self.source.thumb_candidates(task, data) if data.thumb_fallback_sites else None
        data.letters = file.letters
        if update and mode != FileMode.Single:
            await restore_missing_outline(data, file.file_path, config=self.config)
        file.mosaic = data.mosaic
        return Movie(file, data, file.number, update, True, covers)

    def display_local(self, file: FileInfo, data: CrawlersResult, started: float) -> None:
        show_result(data, started)
        show_movie_info(file, data)
        LogBuffer.log().write(f"\n 🙉 [Movie] {file.file_path}")

    async def prepare(self, movie: Movie, started: float) -> None:
        file, data = movie.file, movie.data
        show_result(data, started)
        if movie.update_nfo:
            deal_some_field(data)
            replace_special_word(data)
            await translate_title_outline(data, file.cd_part, movie.number)
            deal_some_field(data)
            await translate_actor(data)
            translate_info(data, file.has_sub)
            replace_word(data)
        file.definition, file.codec = await get_video_size(file.file_path)
        add_definition_tag(data, file.definition, file.codec)
        show_movie_info(file, data)
