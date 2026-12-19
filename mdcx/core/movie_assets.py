"""图片与 NFO 的生产适配器。并发、取消和提交顺序由 FilePipeline 决定。"""

from dataclasses import dataclass

from ..base.file import (
    copy_trailer_to_theme_videos,
    pic_some_deal,
)
from ..base.image import extrafanart_copy2, extrafanart_extras_copy
from ..config.models import Config
from ..models.types import FileInfo
from .actor_thumbs import ActorThumbs
from .artwork_context import ArtworkContext
from .image import add_mark
from .nfo import write_nfo
from .nfo_cast import missing_nfo_fields, prepare_actor_thumbs
from .nfo_reader import get_nfo_data
from .pipeline import Movie, Output, Result
from .stills import extrafanart_download
from .trailers import trailer_download
from .web import (
    fanart_download,
    poster_download,
    thumb_download,
    verify_main_images,
)


@dataclass(slots=True)
class MovieSidecars:
    actors: ActorThumbs
    config: Config

    async def read(self, file: FileInfo) -> Result:
        return await get_nfo_data(file.file_path, file.number, config=self.config)

    async def portraits(self, movie: Movie, out: Output) -> dict[str, str]:
        return await prepare_actor_thumbs(
            movie.data, out.paths.folder, self.actors, movie.file.folder_path, config=self.config
        )

    async def write(self, movie: Movie, out: Output, photos: dict[str, str] | None) -> bool:
        if photos is not None:
            out.other.missing.extend(missing_nfo_fields(movie.data, photos, config=self.config))
        return await write_nfo(
            movie.file,
            movie.data,
            out.paths.nfo,
            out.paths.folder,
            movie.update_nfo,
            prepared_thumbs=photos,
            config=self.config,
        )


async def download_artwork(movie: Movie, out: Output, shared_folder: bool, *, context: ArtworkContext) -> bool:
    file, data, paths, other = movie.file, movie.data, out.paths, out.other
    if not await thumb_download(data, other, file.cd_part, paths.folder, paths.thumb, movie.covers, context=context):
        return False
    await fanart_download(data.number, other, file.cd_part, paths.fanart, context=context)
    if not await poster_download(data, other, file.cd_part, paths.folder, paths.poster, context=context):
        return False
    await pic_some_deal(data.number, paths.thumb, paths.fanart)
    await add_mark(other, file, data.mosaic)
    if not await verify_main_images(other, paths.thumb, paths.poster, paths.fanart, context=context):
        return False
    if shared_folder:
        if await extrafanart_download(data.extrafanart, data.extrafanart_from, paths.folder, context=context) is False:
            other.missing.append("剧照")
        await extrafanart_copy2(paths.folder)
        await extrafanart_extras_copy(paths.folder)
    # 带分集文件名的预告片按文件处理。
    await trailer_download(data, paths.folder, file.folder_path, paths.stem, context=context)
    await copy_trailer_to_theme_videos(paths.folder, paths.stem)
    return True
