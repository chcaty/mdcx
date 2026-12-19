# 刮削网站状态记录

## 自动刮削调度与速度复测

用独立配置和同一组模拟文件名并发运行 `FileScraper.run`。默认超时 10 秒，重试参数 3。下表为单次墙钟耗时，涵盖站点查询、解析和字段合并，未计入翻译、图片下载、写 NFO 和文件整理。网络波动会影响复测结果。

| 调度方式 | OAE-320 | T38-069 | 两部并发总用时 |
| --- | ---: | ---: | ---: |
| 原字段优先 | 13.87 秒 | 9.92 秒 | 13.87 秒 |
| 新字段优先，首次测量 | 7.00 秒 | 5.67 秒 | 7.01 秒 |
| 新字段优先，新批次复测 | 7.34 秒 | 6.02 秒 | 7.35 秒 |
| 速度优先 | 1.06 秒 | 1.74 秒 | 1.74 秒 |

- 字段优先保持为默认项。两轮的字段来源与原结果一致。OAE-320 有 1 位演员及 100 字简介，T38-069 有 3 位演员及 180 字简介。每部最多同时查询 4 个站点，同一字段按顺序回退，命中后不再为该字段查询后续站点。同一站点和语言的请求由多个字段共享。
- 速度优先按标题来源顺序尝试分类内的单站，取得标题后停止。若设置要求下载图片且不忽略图片失败，会继续寻找有缩略图地址的结果。本次两部都只用 JavBus，均有 1 位演员，均无简介。
- 新批次复测时，首次合计调用 14 次站点爬虫。同批次重复采集这两部合计 0.57 毫秒，调用 0 次。缓存最多保留 256 条有标题的原始元数据，批次结束清空。不复用手动指定、重新刮削、国产及依赖文件路径或哈希的查询。文件相关标记和后续处理仍独立执行。
- 批次内每站最多并行 3 个爬虫任务，启动间隔至少 0.25 秒。每个任务可能请求多个页面，原有域名限速和 JavBus 额外限速仍然生效。

## 默认自动刮削复测

按影片类别和字段优先级取交集，每个字段取得有效结果后停止继续查找。下表覆盖前次实测可用的 16 个入口。Getchu 和 Getchu_DMM 共享 DL 解析器。

| 分类或字段 | 默认来源与顺序 |
| --- | --- |
| 有码标题 | JavBus、AvWho、适用的片商官网、XCITY、IQQTV、Jav321、JAVDatabase |
| 有码演员 | 优先 JavCodeWiki，其次 JavBus、AvWho。保留各站返回的演员头像链接 |
| 有码简介和原文 | Dahlia（DLD 开头）、Fantastica（FA 开头）、Official、VoiceAVI、AvWho、XCITY、IQQTV、Jav321 |
| 无码、素人 | JavBus、IQQTV、Jav321 按字段补充 |
| 专用来源 | FC2 使用 FC2 官网，国产使用 HSCangKu，KIN8 和 DLID 分别直连 KIN8 和 Getchu，Getchu 或里番目录走 Getchu_DMM |
| 欧美 | 保留 JavBus 和需要 API 凭据的 ThePornDB。后者未计入这 16 个入口 |

新配置使用以上规则。升级时逐项识别旧默认值，保留自定义站点组、字段顺序、语言和翻译开关。DMM、JavDB 等仍可手动启用。IQQTV 的简体中文简介需要相应的字段语言偏好，默认简介语言仍为日文。

使用独立默认配置调用 `FileScraper.run`，不指定网站，不写入媒体库。网络超时设为 7 秒，重试参数为 1，跳过 VR 图片尺寸探测。此处只检查元数据和头像链接，未下载头像或验证播放器显示。

| 样本 | 标题来源 | 演员数 | 简介来源及字符数 | 头像链接数 |
| --- | --- | ---: | --- | ---: |
| OAE-320 | JavBus | 1 | VoiceAVI · 100 | 1 |
| T38-069 | JavBus | 3 | XCITY · 180 | 1 |
| SNOS-157 | JavBus | 1 | Official · 385 | 1 |
| DLDSS-177 | JavBus | 1 | Dahlia · 199 | 0 |
| FAKWM-064 | Fantastica | 1 | Fantastica · 343 | 0 |
| MXGS563 | JavBus | 1 | XCITY · 143 | 1 |
| FC2-1723984 | FC2 | 1 | FC2 · 15 | 0 |
| IDG5401 | HSCangKu | 0 | 未返回 | 0 |
| KIN8-3681 | KIN8 | 1 | KIN8 · 724 | 0 |
| DLID4024984 | Getchu | 0 | Getchu · 1334 | 0 |
| getchu/ITEM4024984.mp4 | Getchu_DMM | 0 | Getchu_DMM · 1334 | 0 |

最后两行对应同一件商品。另从模拟文件名重新提取 OAE-320、T38-069、FC2-1723984、IDG-5401 和 MXGS-563 后复测，五个样本的标题来源、演员数和简介长度与上表一致。以上记录是一次联网测试，单个来源是否被调用取决于前序字段命中情况。以下为历次检查记录，XCITY 已在新版默认配置中恢复启用。

## 2026-12-19 复测 15 个 HTTP 403 来源

使用独立配置，不带个人 Cookie。第一次使用普通 HTTP 客户端，12 个站点返回 Cloudflare 安全验证页，另 3 个返回明确拒绝。随后用临时无头 Chrome 会话复测前 12 个站点，另外 3 个核对原始拒绝原因。当前有 1 个来源部分恢复，14 个在本次网络环境下仍无法自动获取作品数据。沿用下方全站检查口径，历次实测合计 16 个入口至少有一个有效样本。

| 当前结果 | 站点及样本 |
| --- | --- |
| 详情受限，公开站内搜索有返回 | JAVDatabase · OAE-320、T38-069、SNOS-157 |
| 验证未完成 | AirAV、AirAV_CC · PRED-300，AVSex · SSNI-871，FC2Hub · FC2-424646，FreeJavBT · SSIS-118，JavDay · GDCM-018 |
| 验证未完成 | JavDB · T38-069，JavLibrary · SSNI-990，LuluBar · SSIS-463，MadouQu · MD-0269，7MMTV · JUC-694 |
| Cloudflare 1005，当前网络被拒绝 | FC2PPVDB · FC2-3259498 |
| CloudFront 拒绝，原因未细分 | MGStage · 300MIUM-696 |
| 站点明确提示地区限制 | Prestige · ABW-130 |

**JAVDatabase** 单独启用该站点走自动刮削，三个样本均返回标题、日期、片商和 FANZA ID。详情页返回 403 或验证未完成时，程序使用公开搜索表单，核对卡片番号和详情链接。卡片缺少演员、头像、简介和片长，这些字段由其他来源补充。手动指定详情链接时仅请求该链接。

**自动处理** 在「设置 → 网络」按站点开启「使用浏览器请求」后，程序默认使用无头 Chrome。遇到安全验证页会立即返回受限原因，按现有规则尝试站内搜索或其他来源。

## 2026-12-19 新版复测

42 个配置入口已全部接入统一注册表。按下方迁移前的计数方式，15 个入口在样本上返回有效字段，27 个未验证成功。先前有返回的 14 个入口均有成功样本。XCITY 仍按原配置默认禁用，Getchu 和 Getchu_DMM 共用 DL 解析逻辑。

使用自动刮削入口复测时未指定单站。测试配置将有码来源限定为 JavBus、AvWho、JavCodeWiki、VoiceAVI 和 Jav321，沿用默认字段优先级。结果只涵盖元数据阶段。

| 样本 | 标题 | 演员数 | 简介字符数 | 备注 |
| --- | --- | ---: | ---: | --- |
| OAE-320 | 有 | 1 | 100 | VoiceAVI 提供简介 |
| T38-069 | 有 | 3 | 0 | JavCodeWiki 提供演员。另测 Jav321 指定详情页可获得标题与 3 位演员，站内搜索未命中 |
| KIN8-3681 | 有 | 1 | 724 | 自动分流到 KIN8，使用新版 UTF-8 详情页 |

其余变化如下。

- JavLibrary 恢复请求，本轮返回 HTTP 403，连同下表的 14 个来源共 15 个。IQQTV 的 SNOS-157 简体中文详情返回 336 字符简介。
- Mywife 样本返回缺少作品信息的页面，爬虫报告缺失编号和标题。AVSox 复测未匹配到番号。
- CNMDB 默认域名已停放，程序不再向该域名发送查询，可设置其他有效地址。ThePornDB 未使用真实密钥，仅以模拟响应验证场景搜索、电影回退及鉴权错误处理。

## 2026-12-19 迁移前复查

使用项目 HTTP 客户端和默认配置检查 42 个站点入口。按站点挑选历史样本，另用 OAE-320、T38-069 交叉检查部分来源。未登录，未提供 API 密钥，未验证图片下载。返回有效字段指至少一个样本能解析出标题、演员或简介。部分站点会沿用输入番号，仍需核对作品身份。不同网络和账号的结果可能不同。

| 结果 | 来源 | 样本及限制 |
| --- | --- | --- |
| 有返回 | JavBus、JavCodeWiki | OAE-320、T38-069 均命中。后者分别得到 1、3 位演员，JavCodeWiki 仅补演员 |
| 有返回 | AvWho、VoiceAVI | OAE-320 分别得到标题和演员、100 字符简介。T38-069 未命中 |
| 有返回 | Fantastica、FC2、HSCangKu、Dahlia | 分别为 FAKWM-064、FC2-1723984、IDG5401、DLDSS-177 |
| 部分可用 | IQQTV、Jav321、Official | 均命中 SNOS-157。IQQTV 未命中 OAE-320，Jav321 搜索未命中 T38-069，Official 仅确认 S1 分支 |
| 部分可用 | Getchu、Getchu_DMM | DLID4024984 共用 DL 分支，普通商品 ACMDP-1005 返回 403 |
| 部分可用 | XCITY | MXGS563 命中并返回简介，SNOS-157 未匹配。原有默认禁用状态保留 |
| HTTP 403 | AirAV、AirAV_CC、AVSex、FC2Hub、FC2PPVDB、FreeJavBT、JavDay、JavDatabase、JavDB、LuluBar、MadouQu、7MMTV、MGStage、Prestige | 14 个入口的样本请求被拒绝，含 JavDB 和 JavDatabase 的两个用户样本，无法判断解析器是否正常 |
| 访问受限 | DMM、GIGA、ThePornDB | 分别为地区限制、302 跳转、需要 API 密钥 |
| 域名异常 | CNMDB、HDouban、MDTV、AVSox | cnmdb.net 为域名停放页，HDouban 主页和 API 域名解析失败，MDTV 超时，AVSox 请求返回 503 |
| 未获得有效内容 | CableAV、FC2Club、Love6、Faleno | 前两者首页只有加载占位内容，Love6 两组搜索返回 404，Faleno 两个样本未匹配且直接请求遇到 403 |
| 代码或解析异常 | JavLibrary、Mywife、KIN8 | JavLibrary 在发请求前访问已移除的 title_language，另测页面返回 403。Mywife 两个样本索引越界。KIN8-3681 页面有标题但未提取到 |

合计 14 个入口有返回，28 个入口本轮未验证成功。两个 Getchu 入口按配置分别计数。未据此删除来源或启用已禁用的站点。

## 历史检查

> 检查时间：2026-07-29（Asia/Shanghai）  
> 检查样本：`SNOS-157`  
> 说明：本记录区分“网站失效”“爬虫解析失效”“当前网络被拦截”和“仅未收录该番号”，避免把所有刮削失败都当成网站下线。
## Fix status (2026-07-29)

- Added `snos` to the S1 official prefix mapping.
- Removed CableAV and XCITY from the default censored-site set.
- Removed AVSOX from the default censored, uncensored, and FC2 site sets.
- Added an XCITY detail-page number guard so unrelated search results fail instead of being saved.
- Updated the iQQTV default domain to `iqqk4.quest` and JavDay to `javday.app`.
- Existing configurations now remove AVSOX, CableAV, and XCITY from site priorities and migrate old iQQTV/JavDay domains.
- Crawler inputs are copied per site so short-number handling cannot leak into later crawlers.
- Fixed domestic-site field migration, Pydantic 2.13 schema conversion, and Windows cross-drive path checks.
- XCITY now rejects missing or mismatched detail-page numbers, including explicit URL scraping.



## SNOS-157 结论

- 番号识别正常：解析结果为 `SNOS-157`，会进入有码刮削分支，不会误判为无码或素人。
- S1 官网正常且已收录：`https://s1s1s1.com/search/list?keyword=SNOS157` 能找到详情页 `https://s1s1s1.com/works/detail/SNOS157`。
- 直接原因是官网前缀表漏配：`mdcx/manual.py` 的 S1 前缀只有 `sivr|ssis|ssni|snis|soe|oned|one|onsd|ofje|sps|tksoe`，没有 `snos`。因此 `official` 爬虫会在发起搜索前判定“不在官网番号前缀列表中”。
- 官网当前页面结构仍符合现有解析器：搜索结果仍使用 `a.img.hover`，详情标题仍使用 `h2.p-workPage__title`，不是官网改版导致的解析失败。
- JavBus 和 iQQTV 均能找到 `SNOS-157`。如果程序仍整体失败，应检查是否只启用了 `official`，或关键字段是否只指定到了被拦截/失效的网站。

## 已确认失效或不兼容

| 网站/爬虫 | 分类 | 现场结果 | 建议 |
| --- | --- | --- | --- |
| CableAV (`cableav.tv`) | 网站失效 | 域名跳转到 `ww1.cableav.tv` 停放页，只显示隐私政策；已不是原数据站 | 从默认有码站点中禁用，后续移除或更换数据源 |
| AVSOX (`avsox.click`) | 解析器失效 | 网站可访问，但搜索页已改为 Vue/Quasar SPA；现有爬虫依赖的 `#waterfall`、`photo-info/date` 等旧结构不存在 | 在重写 API/SPA 解析前禁用 |
| XCITY (`xcity.jp`) | 搜索入口不兼容，高误匹配风险 | 请求 `result_published/?q=SNOS157` 被站点改写为 `q=XCITYオリジナル` 的无关结果；现有代码直接取结果表第一项，没有二次校验番号 | 暂时禁用，修复搜索方式并增加番号一致性校验后再启用 |

## 网站可用，但本次网络或样本受限

| 网站/爬虫 | 现场结果 | 判定 |
| --- | --- | --- |
| S1 官网 (`official`) | 官网正常，`SNOS-157` 有结果 | 网站正常；本项目是 `snos` 前缀漏配 |
| JavBus | 详情页正常返回 `SNOS-157` 完整元数据 | 可用 |
| iQQTV | 旧域名 `iqq5.xyz` 自动跳转到 `iqqk4.quest`，搜索到 2 条 `SNOS-157`，且 `a.ga_click` 结构仍存在 | 当前可用；建议更新默认域名以减少跳转依赖 |
| JAV321 | 首页和 `SNOS` 新作数据正常 | 网站可用；本次未确认 `SNOS-157` 的 POST 搜索结果 |
| DMM/FANZA | 可访问，但浏览器进入年龄确认页；项目爬虫本身已设置 `age_check_done=1` Cookie | 不能据此判为失效，需用程序日志继续确认搜索/解析结果 |
| JavDB | 可访问，但未确认年龄前只能看到门页 | 不能据此判为失效；还可能受 Cookie、Cloudflare 或 IP 限制影响 |
| Lulubar | 当前出口 IP 命中 Cloudflare Block 页面 | 网站不一定失效，属于当前网络/反爬阻断 |
| AVSEX (`gg5.co`) | 当前出口 IP 命中 Cloudflare Block 页面 | 网站不一定失效，属于当前网络/反爬阻断 |
| JavDay | `javday.tv` 会跳转到 `javday.app`；`SNOS-157` 详情路径返回 404 | 站点仍在线，只能说明该站未收录此样本；建议更新默认域名 |

## 本次未做有效性结论

Faleno、Fantastica、GIGA、Love6、MGStage、MyWife、Prestige 等站点有明显的厂牌/片种范围，`SNOS-157` 不是合适的全站健康检查样本，因此本次不把“无结果”计为失效。

## OAE-320 与 T38-069 复查

| 来源 | 实测结果 | MDCx 处理方式 |
| --- | --- | --- |
| Voice AVI | OAE-320 的作品概要有 100 字，T38-069 未匹配 | 按搜索卡片和详情页标题两次核对番号，只读取作品概要正文 |
| JAVDatabase | 两个作品页都有 DVD ID 与 Content ID，部分请求返回 403 | 作为英文资料的备用来源。保留原番号，另写 FANZA 商品编号，忽略模板简介 |
| JAV321 | T38-069 合集商品编号为 55t3800069，简介区域为空 | 不采用下方推荐作品的文字，不混用 A、B、C 分版 |

### Jellyfin 从 NFO 读取演员头像

勾选写入 NFO 和演员字段。NFO 设置底部的「保存本地演员头像」默认开启。刮削时，MDCx 优先复用影片目录 `.actors` 下可解码的同名头像。缺少时，根据头像来源下载图片或从配置的本地头像库复制。成功后，演员的 `<thumb>` 指向本地文件，Jellyfin 只需对该路径有读取权限。关闭此选项可恢复原来的网络链接模式。

| MDCx 看到的影片根目录 | Jellyfin 看到的同一目录 | NFO 头像路径示例 |
| --- | --- | --- |
| 留空 | 留空 | 使用本机绝对路径，适合同一路径下的两个程序 |
| `D:\Movies` | `/media/movies` | `/media/movies/OAE-320/.actors/瀬戸環奈.jpg` |

路径映射只影响 NFO 中的头像路径，不移动影片，也不配置 Docker 挂载。对应 JSON 设置为 `nfo_actor_local`、`nfo_actor_local_root`、`nfo_actor_jellyfin_root`。如果发生目录移动或挂载路径变化，需重新写入 NFO。

使用网络头像库时，MDCx 先尝试作品页提供的可信头像，再按姓名和别名查询 Gfriends、Krone 和 LIGHT。名录缓存 24 小时，刷新失败时复用已有缓存。下载或解码失败仍保留演员姓名，跳过缺失的头像。已有本地演员图库也可以作为来源，不需要 Jellyfin API 密钥。

旧影片需要允许重写 NFO。使用读取模式时，同时启用「有 NFO 时更新」「重新下载」「更新 NFO」，否则旧链接可能保留。完成后让 Jellyfin 重新读取 NFO。Jellyfin 10.11.6 会[读取演员的 thumb 字段](https://github.com/jellyfin/jellyfin/blob/v10.11.6/MediaBrowser.Controller/Extensions/XmlReaderExtensions.cs#L121-L123)，[已有主图不会被强制替换](https://github.com/jellyfin/jellyfin/blob/v10.11.6/Emby.Server.Implementations/Library/LibraryManager.cs#L2878-L2886)。

## 后续复查标准

1. 使用一个确认已收录、且属于该站覆盖范围的番号。
2. 同时记录最终 URL、HTTP/拦截页面、是否找到精确番号、解析器关键选择器是否存在。
3. 只有域名停放/下线才标记“网站失效”；站点在线但 DOM/API 改版标记“解析器失效”；Cloudflare、地区或 Cookie 问题单独记录。
