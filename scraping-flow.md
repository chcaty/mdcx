# MDCx 自动刮削流程

从主界面「开始」进入，以下按正常模式、字段优先、保存本地演员头像说明。先核对输入番号，再核对各来源返回的身份、落盘文件和界面记录。列表里的成功数只能说明文件处理结果，不能单独说明资料完整。

```mermaid
flowchart TD
    A[点击开始或恢复任务] --> B[扫描目录或使用指定文件列表]
    B --> C[限制文件并发，识别番号、分集、字幕及分类]
    C --> D{读取模式且有可用 NFO}
    D -->|是| E[读取本地资料，按配置决定是否更新]
    E -->|无需更新| R[记录文件结果]
    D -->|否且允许联网| F[按番号和路径分流，选择来源]
    F --> G[站点搜索或直达详情，分字段取值并合并]
    G --> H[尝试恢复缺失简介，按设置处理文字和演员名]
    E -->|更新| H
    H --> I[读取视频属性，计算目标目录和文件名]
    I -->|仅整理视频| P[按规则整理视频]
    I -->|正常或更新| J[处理旧文件，检查分集共享目录]
    J --> K[主图下载与回退，背景图、海报、水印]
    K --> L[剧照、可选预告片和主题视频]
    J --> M[按演员并发准备头像，保存到 .actors]
    M --> N[按配置写入或保留 NFO]
    L --> N
    N --> O[整理字幕和附属文件]
    O --> P
    P --> R
    R --> S[主界面按行绑定数据，异步加载本地预览]
    R --> T[批次统计、保存成功记录、清理空目录及释放资源]
```

## 1. 三个互相独立的设置

| 设置 | 决定什么 | 代码入口 |
|---|---|---|
| 任务入口 `FileMode` | 扫描目录、指定单文件，或按修正的番号和网址重刮 | [主窗口](mdcx/controllers/main_window/main_window.py) 的 `pushButton_start_scrape_clicked`、[任务入口](mdcx/core/commands.py) 的 `ScrapeService` |
| 主模式 `main_mode` | 1 正常刮削，2 仅整理视频，3 更新资料，4 优先读本地 NFO。读取模式是否补抓、重下或重写另有开关 | [单文件流程](mdcx/core/pipeline.py) 的 `FilePolicy` 和 `FilePipeline.run` |
| 来源策略 `scrape_like` | `info` 逐字段取值，`speed` 按顺序寻找可用整份结果，`single` 只请求指定网站 | [来源调度](mdcx/core/file_crawler.py) 的 `_get_site`、`_call_crawlers` 和 [分流策略](mdcx/core/source_policy.py) 的 `route` |

## 2. 一部影片的数据怎样流动

| 数据 | 产生位置 | 后续用途 |
|---|---|---|
| `FileInfo` | [文件识别](mdcx/core/file_info.py) 的 `get_file_info_v2` 和 [番号规则](mdcx/number.py) | 保存输入路径、番号、短番号、分集和字幕等文件信息。指定重刮番号会影响查询 |
| `CrawlTask` 和 `CrawlerInput` | [数据模型](mdcx/models/types.py) 的 `crawl_task` 与 `for_site` | 针对站点选择完整或短番号，并携带语言、指定 URL 等条件 |
| `CrawlerResponse` | [爬虫提供器](mdcx/crawler.py) 和 [新版爬虫基类](mdcx/crawlers/base/base.py) | 每个来源返回解析结果及调试信息，包含请求地址、错误和耗时 |
| `CrawlersResult` | [字段合并](mdcx/core/field_selection.py) | 保存最终字段、来源、备用图片和演员头像候选。之后可能经过文字处理和图片回退 |
| `OtherInfo` | [单文件流程](mdcx/core/pipeline.py) 和 [文件整理](mdcx/core/movie_output.py) | 记录本地输出和预览使用的路径，区分来源 URL 与实际文件 |
| `ShowData` | [结果归集](mdcx/core/batch_report.py) 的 `BatchReport.record` | 将文件、资料、输出路径绑定到同一条结果。界面选中时从树节点的 `Qt.UserRole` 取出 |

## 3. 哪些网站实际参与

[默认来源定义](mdcx/config/sources.py) 给出各分类启用的网站和每个字段的优先顺序。实际候选取两者交集，并受厂牌、专用番号、指定网址等条件影响。默认配置会按需调用，某站已返回非空字段后，该字段不再查询后续来源。未调用不表示站点故障。

- 文件层按配置控制并发。同一批次内，同番号文件串行处理，避免分集同时写共享图片和目录。
- 字段优先模式下，不同字段可以同时查找，同一字段依次回退。单片最多同时查 4 个站点，单站最多并发处理 3 部，任务启动至少间隔 0.25 秒。HTTP 客户端还有域名限速。
- 同一影片共享站点与有效语言相同的请求。普通自动任务还可在批次内缓存最多 256 条带标题的元数据。分集使用深拷贝，图片路径和字幕标记独立。手工指定、部分依赖文件路径或哈希的来源会跳过缓存。
- 各站点返回明确番号时，在字段合并和缓存之前核对标准番号。补零差异可以匹配，分版后缀必须一致。手动指定 URL 和特殊格式保留各站点的处理方式。默认简介顺序末位的 Koyoichi 只读取匹配文章中的作品说明段，属于编辑整理的介绍。
- 图片地址命中和图片下载成功分两次判断。主图链接失败后才会补查备用来源，解码通过才更新实际来源。

## 4. 资料和文件怎样落盘

1. 网络简介为空时，正常批量更新可以尝试同名且明确标注相同番号的旧 NFO。无旧文件时，这条路径无法帮助第一次刮削。
2. [文字处理](mdcx/core/translate.py) 包括标题与简介翻译、演员名映射和标签等字段映射。关闭翻译引擎仍可能保留本地映射。测原文时应同时指定原文语言、关闭字段翻译并清空引擎列表。
3. 根据[命名模板](mdcx/core/naming.py)计算路径，再处理[已有文件](mdcx/core/existing_files.py)。仅整理视频模式会提前结束。正常模式按分集和目录决定是否复用图片。
4. [影片图片](mdcx/core/movie_assets.py) 按主图、背景图、海报、水印、剧照和预告片的顺序执行。加水印后复核启用的主图是否能解码。剧照并发下载，逐张校验后才替换目标文件。保留旧图时跳过能正常读取的文件，补下缺失或损坏的图片。新版默认保留一套剧照，不把图片改成视频扩展名。
5. [头像](mdcx/core/actor_thumbs.py) 与影片图片并行。优先检查已有本地文件，联网模式检查可信直链、Gfriends 和事务所目录。按姓名和别名匹配，索引在批次内共享，磁盘缓存有效期为 24 小时。缺失时可复用源目录内同名且能解码的头像。若启用 JAVDatabase 演员来源，还可按映射表中经确认的演员主页下载，或从同番号作品页核对演员资料中的日文名后补图。
6. [NFO 写入](mdcx/core/nfo.py) 等待头像任务完成，按配置写出演员和头像路径。再整理字幕等附属文件，最后处理视频并保存成功记录。写入分多步完成，中途失败可能留下已经生成的文件。
7. [界面预览](mdcx/controllers/main_window/results.py) 切换选中行时递增预览请求编号，较早完成或迟到的异步信号只有在编号仍匹配时才可更新图片。媒体服务器同步是另一个可选步骤，验证本地输出不依赖它。

## 5. 从现象定位问题

| 现象 | 第一处检查 | 判定方法 |
|---|---|---|
| 搜索有结果却刮削失败 | 站点搜索卡片和详情页 | 分别比较请求番号、详情番号及分版后缀。留意返回 HTTP 200 的等待页 |
| 点击行后显示其他作品 | 先看同目录 NFO，再查树节点和预览请求编号 | NFO 内容也错时先查采集和合并。若仅界面不对，排查选中项、预览路径和异步回调 |
| 有标题却无简介 | 字段来源和原始简介 | 逐站检查是否有正文。关闭翻译不会补出缺失原文，旧 NFO 补缺需单独标记 |
| 图片链接存在却无文件 | 主图候选、下载结果和 Pillow 解码 | 分别检查 thumb、poster、fanart。既要看本地图片，也要核对 NFO 引用的来源 |
| 头像缺失或错人 | 演员名、别名、可信域名和文件映射 | 逐个核对 NFO 演员名与 .actors 文件，不能按不同站点的演员排列顺序配对 |
| 列表成功但资料不全 | `process_one_file` 的成功条件和各下载分支 | 文件处理返回结果就可能计为成功。正常写入任务对缺少的已启用简介、头像、图片下载缺项在列表行及日志中标注，未提供剧照链接与下载失败分别处理。检查忽略图片失败设置、剧照实收数、简介长度和演员头像覆盖率 |

## 6. 两个样本的验收口径

两片各自核对番号、标题、原始简介、三类主图、可解码剧照、NFO、头像路径和整理后的视频。历史样本 OAE-320 为 1 位演员、8 张剧照，T38-069 为 3 位演员、20 张剧照。这些数字仅供本轮对照，不能写成通用爬虫规则。没有预告片地址时单独说明。分开报告首次联网和使用既有资料的重刮，批次耗时按实际起止时间统计，不相加并行步骤。

## 7. 模块边界与扩展方式

[应用装配](mdcx/application.py) 的 `create_service` 和 `build_scraper` 负责选择实际依赖。桌面端和 HTTP 接口使用同一套请求类型。每次提交都保留当次的路径、番号修正、站点及网址，重试队列变化不会改写已提交的请求。未指定路径时才扫描目录，显式传入空列表会处理零个文件。

| 要调整的行为 | 修改位置 | 回归测试 |
|---|---|---|
| 创建站点实例、配置凭据、释放浏览器 | [爬虫提供器](mdcx/crawler.py) 与 [站点配置](mdcx/config/crawler_options.py)。命令行调试也使用这个提供器 | [依赖与释放](tests/crawlers/test_provider_dependencies.py) |
| 限流与番号校验、同番号请求复用 | [站点请求](mdcx/core/site_requests.py) 与 [元数据缓存](mdcx/core/metadata_cache.py)。测试可给 `FileScraper` 传入 `request` 和 `cache` | [调度](tests/crawlers/test_scheduling.py) |
| 扫描、过滤、成功路径和断点记录 | [扫描器](mdcx/base/media_scan.py) 与 [历史记录](mdcx/base/history.py)。扫描器接收清理条件和删除函数 | [扫描与记录](tests/test_media_scan.py) |
| 批次排队、文件锁与取消 | [批次调度](mdcx/core/scraper.py) 接收文件操作、单文件流程、事件接收者和清理函数 | [请求与取消](tests/test_scrape_service.py) |
| 采集、图片、NFO、移动的执行顺序 | [FilePipeline](mdcx/core/pipeline.py) 通过 `Metadata`、`Sidecars`、`Storage` 和图片处理函数调用具体实现 | [单文件流程](tests/test_file_pipeline.py) |
| 主图与分集图片、剧照、预告片 | [主图](mdcx/core/web.py)、[高清来源](mdcx/core/hd_covers.py)、[剧照](mdcx/core/stills.py)、[预告片](mdcx/core/trailers.py) | [输出检查](tests/test_output_checks.py)、[旧图复用](tests/test_movie_output.py) |
| 头像来源、演员字段、本地资料回读 | [头像名录](mdcx/core/portrait_sources.py)、[NFO 演员](mdcx/core/nfo_cast.py)、[读取和恢复](mdcx/core/nfo_reader.py) | [头像与 NFO](tests/test_actor_thumbs.py) |
| Web 接口与桌面结果 | [FastAPI 依赖](mdcx/server/api/v1/dependencies.py) 和 [桌面结果组件](mdcx/controllers/main_window/results.py) | [接口契约](tests/test_api_services.py)、[Qt 选中行及预览](tests/test_result_selection.py) |

内部脚本可通过 `create_service().start()` 启动后台任务，指定单文件使用 `create_service().single(path, url)`。需要等待任务完成时，在应用执行器的事件循环中调用 `await build_scraper(ScrapeRequest()).run()`。测试替换接口依赖时，使用 FastAPI 的 `dependency_overrides` 注入独立的配置管理器或刮削服务。

现有生产入口仍共享进度、暂停、历史列表和部分底层工具的配置。单文件参数隔离不保证多个批次能同时操作同一媒体目录。Qt 的断点续抓对话框留在[桌面端](mdcx/controllers/main_window/resume.py)。生成界面、翻译后端和媒体服务器操作维持原有职责。
