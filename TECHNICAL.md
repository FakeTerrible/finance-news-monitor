## 实现进度

| 模块 | 状态 | 测试数 |
|------|------|--------|
| core/models | 已交付 | 27 |
| core/config | 已交付 | 26 |
| sources/base | 已交付 | 11 |
| sources/cls | 已交付 | 13 |
| sources/eastmoney | 已交付 | 9 |
| sources/official | 已交付 | 15 |
| tools/http_client | 已交付 | 9 |
| storage/sqlite_store | 已交付 | 11 |
| analysis/lexicon | 已交付 | 15 |
| analysis/rule_engine | 已交付 | 9 |
| ui/tk_app | 已交付 | 12 |
| app | 已交付 | 11 |

全部模块已交付并通过共 168 个测试：`core/models`（27）、`core/config`（26）、`sources/base`（11）、`sources/cls`（13）、`tools/http_client`（9）、`sources/eastmoney`（9）、`sources/official`（15）、`storage/sqlite_store`（11）、`analysis/lexicon`（15）、`analysis/rule_engine`（9）、`ui/tk_app`（12）、`app`（11）。路线 A（本机非商业原型）已确认，三类源适配器全部交付并启用（`official` 同时覆盖深交所与上交所公告）。

## 模块详情（每个模块交付后补充）

### app（`src/app.py`）
- 职责：装配配置、词典、存储、已启用源适配器与 GUI，按轮询间隔驱动「拉取 → 分析 → 去重落盘 → 刷新界面」，记录运行日志并隔离单源故障。
- 公开接口：`NewsView`（Protocol）、`AppRuntime`、`SOURCE_CLASSES`、`Controller(load_initial_rows/tick/refresh/start/stop)`、`create_runtime(config=None) -> tuple[AppRuntime, Controller]`、`build_sources`、`main`（`python -m src.app` 启动）。
- 设计决策：
  - 采集在**后台守护线程**执行（`_run_in_background`），结果放入线程安全的 `queue.SimpleQueue`，由 GUI 主线程经 `after(50, _drain)` 轮询取回后再刷新界面——后台线程不触碰任何 Tk 控件（当前 Python 构建的 tkinter 禁止跨线程调用，实测抛 `RuntimeError: main thread is not in main loop`），网络请求因此不阻塞主线程，点击刷新/切主题/选择消息不再卡顿；启动时先调用 `dedupe_stored_titles()` 清理历史重复标题、加载最近 200 条历史消息并立即执行首轮 `tick()`。
  - `tick()` 与 `refresh()` 共用 `_start_round(label)`：置位 `_refreshing` 防重入，启动后台采集后若结果已就绪（同步注入的测试链路）立即应用，否则安排队列轮询；每源结果先经 `filter_new_by_title()` 按标题去重（带链接优先），再用同一批消息落盘与刷新界面，保证展示与存储一致；手动刷新先 `after_cancel` 取消待执行排程、重置计时，避免多条并行排程链；后台轮执行期间再次点击刷新会提示「正在采集，请稍候...」，`tick()` 到期遇后台轮未完成则跳过本轮并保持排程链；`stop()` 同时取消轮询与排程，停止后完成的后台轮不触碰界面。
  - `SOURCE_CLASSES` 注册表 + 配置决定启用哪些适配器，主流程无 if-else 硬分支；三类源均已注册，仍保留启用未实现源记 `WARNING` 跳过的防御逻辑。
  - 通过 `NewsView` Protocol 与 GUI 解耦，并延迟导入 `NewsApp`，使调度逻辑在无 tkinter 的解释器也可单测；`Row` 归位 `core/models`（`ui/tk_app` 继续再导出，接口兼容）。
  - 单源 `SourceError` 或未预期异常记日志并反映到状态栏，不中断其余源与后续轮询；每轮执行 `purge_expired()`，仅删除数大于 0 时记 `INFO`。
- 对应测试：`tests/test_app.py`（11 个用例，含后台真线程采集+主线程队列轮询、执行期间防重入、停止后不触碰界面）；真实 GUI 冒烟验收：首轮后台采集完成界面即刷新（211 行），主线程 100 次事件循环 0ms，手动刷新期间界面持续可响应（采集 2.2s 完成后状态栏「手动刷新｜新增 2｜源异常 0」）。

### ui/tk_app（`src/ui/tk_app.py`）
- 职责：Tkinter 桌面展示层，只渲染消息流与命中依据，不做情绪计算、不访问网络或存储。
- 公开接口：`Row(message, analysis=None)`、`SENTIMENT_LABELS`、`SOURCE_LABELS`、`THEMES`、`format_sentiment`、`sentiment_color`、`summarize_hits`、`sort_rows`、`NewsApp(on_close=None, on_refresh=None, theme="light")`（含 `set_rows`、`append_rows`、`set_status`、`set_theme`、`toggle_theme`、`run`）。
- 设计决策：中文标签与红涨绿跌配色（利好红、利空绿、中性灰）归展示层；`sort_rows` 按发布时间降序并按 ID 去重；详情 pane 展示来源、北京时间发布/抓取时间、情绪依据、命中词、关联个股及依据，底部常驻 `DISCLAIMER`。内容区采用 macOS 风格：窗口保留系统原生标题栏与右上角的最小化/最大化/关闭按钮，浅灰分组背景配白色卡片式列表与详情、细分隔线与系统蓝强调色，启动时将分栏设在 62% 以完整显示五列；字号通过 `_ui_font()` 沿用系统默认字体族放大至 11pt（免责声明 10pt、Treeview `rowheight=30`），ttk 控件用 `ttk.Style` 配置以防字体族退化。底部栏右下方的「刷新」按钮（与状态栏、免责声明同栏）只触发注入的 `on_refresh` 回调，点击后立即禁用并显示「正在刷新...」，延迟 10ms 执行回调以让界面重绘，结束后恢复按钮；按钮本身不做抓取或分析。主题由 `THEMES` 定义 light/dark 两套语义色，默认日间模式（`theme="light"`），使用 `clam` 主题保证各平台深色可完整生效；底部栏无文字的图案按钮调用 `toggle_theme()`，图案表示「点击后切换到的模式」：日间显示月亮、夜间显示太阳（由 `_make_sun_icon` / `_make_moon_icon` 以 `PhotoImage` 透明像素绘制并随主题前景色重建），同步切换窗口、Treeview 行/表头/选中态、详情 Text、状态栏、免责声明、滚动条与情绪 tag 配色，夜间模式下情绪色提亮以保证对比度；主题切换仅影响展示层，不涉及配置持久化。
- 运行环境：默认 WorkBuddy Python 3.13.14 构建不含 `tkinter`；GUI 与全量测试使用 `D:\codeProgram\python.exe`（3.14.10，自带 tkinter 9.0，已安装 requests 与 pytest）。
- 设计决策补充：`sort_rows()` 先按 ID 去重，再按 `title.strip()` 去重且同标题优先保留带 `url` 的行，避免被替换的旧记录或历史重复在界面残留。
- 对应测试：`tests/test_ui_tk_app.py`（12 个用例，含真实窗口冒烟、刷新按钮、字号全控件遍历断言、主题对比度/切换、原生窗口控制恢复、62% 分栏初始化与标题去重链接优先）；用真实消息完成内容区 macOS 风格日间/夜间切换截图核验。

### analysis/lexicon（`src/analysis/lexicon.py`）
- 职责：加载并校验情绪词典与股票/板块映射表，输出只读的 `Lexicon`；不含任何判定逻辑。
- 公开接口：`TermRule(term, weight)`、`StockRef(code, name, sectors)`、`Lexicon(version, bullish, bearish, negations, sector_keywords, stocks)`、`load_lexicon(config: AnalysisConfig) -> Lexicon`。
- 设计决策：两文件版本号必须一致（`AnalysisResult.rule_version` 可追溯）；权重限 0~1、代码必须 6 位数字、同词/同代码禁止重复；`sector_keywords` 用 `MappingProxyType` 只读。
- 基础配置：`config/lexicon.json`（12 利好词、12 利空词、否定词、10 个板块关键词）、`config/stock_mapping.json`（12 只已核对代码与简称的 A 股），属于待用户审校的基础版。
- 对应测试：`tests/test_analysis_lexicon.py`（15 个用例）

### analysis/rule_engine（`src/analysis/rule_engine.py`）
- 职责：对 `Message` 做纯规则情绪判定与个股映射，输出 `AnalysisResult`；只读 `message`，不访问网络与存储。
- 公开接口：`analyze(message: Message, lexicon: Lexicon, *, analyzed_at: datetime | None = None) -> AnalysisResult`。
- 设计决策：
  - 情绪分 = 主导方向命中词权重和；相等或皆无命中为 `neutral`；命中词前 3 字窗口内的否定词抑制命中（排除「未来」误判）。
  - 个股候选来自「命中板块关键词对应的成分股」与「正文直接提及的映射表股票」；`score = min(1.0, 主导情绪分 + 0.1 × 板块命中词数 + 0.2 × 名称直提)`，按 `(-score, code)` 排序；命中依据写入 `reason`，并固定携带 `DISCLAIMER`。
  - 属关键词与板块映射的启发式结果，存在误报（如「中国人民银行」命中「银行」关键词）；无板块/名称命中时 `hits=()`，不强行关联个股。
- 对应测试：`tests/test_analysis_rule_engine.py`（9 个用例）；实跑库内 20 条快讯：19 中性、1 利空。

### storage/sqlite_store（`src/storage/sqlite_store.py`）
- 职责：SQLite 持久化与按 `Message.id` 去重，按保留期清理过期记录；不做情绪判断、不访问网络。
- 公开接口：`SqliteStore(config)`（支持 `with`）、`save_new(messages) -> int`、`filter_new_by_title(messages) -> list[Message]`、`dedupe_stored_titles() -> int`、`list_recent(*, limit=50, source=None) -> list[Message]`、`purge_expired(*, now=None) -> int`、`close()`。
- 设计决策：
  - `messages` 表以 `id` 为主键，时间统一存 UTC ISO-8601 字符串（字典序即时间序），`raw` 存 JSON 文本；`INSERT OR IGNORE` 在数据库层保证按 id 去重，重复写入不改变已有记录。
  - 标题去重：`save_new()` 与 `filter_new_by_title()` 共用 `_resolve_writes()`，先按 `title.strip()` 做批内唯一（优先带 `url` 者），再与库内同标题比较；库中无链接而新消息带链接时删除旧 id 并插入新记录（替换），否则保留先入库者。`dedupe_stored_titles()` 用于清理历史遗留重复，启动时由 `Controller.load_initial_rows()` 调用一次。
  - 线程安全：连接以 `check_same_thread=False` 创建并用 `threading.Lock` 串行化全部公开方法，供主线程（启动加载、界面链路）与采集后台线程共用同一连接；每次批量写入、标题去重替换和过期清理都记 `INFO` 日志，保留期按 `fetched_at` 判定。默认保留 3 天，超过 `now - 3 days` 的记录由 `purge_expired()` 直接删除；调度器每轮（含手动刷新）都会调用该方法。
  - 默认配置 `storage.db_path` 为 `../data/news.db`，按「相对配置文件所在目录解析」规则落到项目根 `data/news.db`。
- 对应测试：`tests/test_storage_sqlite_store.py`（11 个用例，含批内/跨批标题去重、链接优先替换、历史重复清理与 3 天边界）；实跑历史去重删除 11 条，库内 215 条标题全唯一。

### sources/cls（`src/sources/cls.py`）
- 职责：拉取财联社电报并解析为 `RawItem`，不含情绪判断、去重或排序。
- 公开接口：`ClsSource(config)`，继承 `BaseSource`，实现 `fetch() -> list[RawItem]`。
- 设计决策：
  - 2026-12-27 实测：无签名 JSON 端点（`www.cls.cn/nodeapi/telegraphList`、`m.cls.cn/nodeapi/updateTelegraphList` 等）均返回 404；`https://m.cls.cn/telegraph` 页面内嵌 `__NEXT_DATA__` 的 `props.initialState.roll_data` 直出最新 20 条电报，无需签名，故采用页面直出路线，不构造逆向签名。
  - 字段映射：`id` → `source_id`（int/str，排除 bool）；`ctime`（Unix 秒时间戳）→ UTC aware `published_at`；`title`（部分电报为空）与 `content` 原样保留；`shareurl` → `url`（源自带直链，缺失时为 None，不编造）；整条记录存 `raw`。
  - `is_ad` 真值的广告条目静默跳过（`DEBUG`）；条目非对象、缺 `id`/`ctime`、时间非法或标题正文同时为空时记 `WARNING` 后跳过；缺少 `__NEXT_DATA__`、JSON 损坏或 `roll_data` 非列表时抛 `SourceError`，HTTP 失败由 `HttpClientError` 包装为 `SourceError`。
  - 通过 `tools/http_client.get_text()` 获取 UTF-8 文本，发送 `User-Agent` 请求头，避免 `requests` 对无 charset 的 `text/html` 默认按 Latin-1 解码造成中文乱码。
- 对应测试：`tests/test_sources_cls.py`（13 个用例）；实跑一次获取 20 条最新电报（均带原文直链）。

### sources/eastmoney（`src/sources/eastmoney.py`）
- 职责：拉取东方财富 7x24 快讯并解析为 `RawItem`，不含情绪判断、去重或排序。
- 公开接口：`EastmoneySource(config)`，继承 `BaseSource`，实现 `fetch() -> list[RawItem]`。
- 设计决策：
  - 使用实测可用的 `np-weblist.eastmoney.com/comm/web/getFastNewsList`（`client=web&biz=web_724&fastColumn=102&pageSize=20`，`req_trace` 取毫秒时间戳），响应字段 `code`/`showTime`/`title`/`summary` 映射到 `RawItem`，`url` 为 None（源未给直链，不编造），整条原始记录存 `raw` 供审计。
  - 单条解析失败记 `WARNING` 后跳过；HTTP 失败包装为 `SourceError`，不吞异常。
- 对应测试：`tests/test_sources_eastmoney.py`（9 个用例）；实跑一次获取 20 条最新快讯。

### sources/official（`src/sources/official.py`）
- 职责：拉取沪深交易所公开披露公告的元数据并解析为 `RawItem`，不含情绪判断、股票映射、去重或排序。
- 公开接口：`OfficialSource(config)`，继承 `BaseSource`，实现 `fetch() -> list[RawItem]`。
- 设计决策：
  - 2026-12-27 实测：`https://www.szse.cn/api/disc/announcement/annList` 需 `POST` JSON（`channelCode=["listedNotice_disc"]`、`pageSize=20`、`pageNum=1`，带 `User-Agent`/`Referer`/`X-Requested-With`），`GET` 返回 500，带 `seDate` 反返回 `{}`；响应 `data` 含 `id`/`title`/`publishTime`/`attachPath`/`attachFormat`/`secCode`/`secName`，`content` 恒为 null。PDF 直链实测为 `https://disc.static.szse.cn/download` + `attachPath`（仅 `attachFormat=="PDF"` 且绝对路径时提供）。
  - 上交所 `https://query.sse.com.cn/security/stock/queryCompanyBulletin.do` 需 `GET` + `Referer`，响应 `pageHelp.data` 含 `TITLE`/`SECURITY_CODE`/`SECURITY_NAME`/`ADDDATE`/`SSEDATE`/`URL`；`ADDDATE` 优先、缺失回退日期粒度的 `SSEDATE`。PDF 直链实测返回 HTML 验证页，故 `url` 留空，不提供无法访问的链接，相对路径留在 `raw`。
  - 交易所返回的 `secCode`/`secName`、`SECURITY_CODE`/`SECURITY_NAME` 属官方关联标注，按分层边界仅原样存 `raw` 供审计，采集层不做股票映射；`content` 均为空，分析层基于标题判定。深交所 `publishTime` 为 `YYYY-MM-DD 00:00:00`（仅日期粒度），按原始来源如实保留，不推断时分秒。
  - 多端点由 `SourceConfig.endpoints` 注入（`szse`/`sse`）；`endpoints` 为空时回退单 `endpoint` 按深交所协议处理。单个交易所失败记 `WARNING` 并跳过，不阻断另一交易所；全部失败才抛 `SourceError`。单条坏记录记 `WARNING` 后跳过。
- 对应测试：`tests/test_sources_official.py`（15 个用例）；实跑一轮获取深交所 20 + 上交所 20 条公告。

### tools/http_client（`tools/http_client.py`）
- 职责：与业务无关的 HTTP JSON / 文本客户端，统一超时与异常类型。
- 公开接口：`HttpClientError`、`get_json(url, *, params=None, headers=None, timeout=10.0) -> Any`、`get_text(url, *, params=None, headers=None, timeout=10.0) -> str`、`post_json(url, *, json_body, headers=None, timeout=10.0) -> Any`。
- 设计决策：将 `requests` 异常、JSON 解析异常与 UTF-8 解码异常统一包装为 `HttpClientError`，由源适配器转成 `SourceError`，避免上层依赖第三方异常类型；`get_text` 按 UTF-8 解码响应字节，避免 HTML 页面编码误判；`post_json` 供需要 JSON 请求体的公告接口使用。
- 对应测试：`tests/test_tools_http_client.py`（9 个用例）

### sources/base（`src/sources/base.py`）
- 职责：定义所有消息源适配器的统一契约与归一化流程；采集层只做拉取与归一化，不含情绪/股票判断、不做去重与排序。
- 公开接口：`SourceError`、`RawItem(source_id, title, content, published_at, url=None, raw=None)`、`BaseSource(source, config)` 及抽象方法 `fetch() -> list[RawItem]`、模板方法 `fetch_messages(*, now=None) -> list[Message]`、`normalize_published_at(value) -> datetime`。
- 设计决策：
  - 引入 `RawItem` 把「协议解析」与「归一化」分离，`fetch_messages()` 集中在基类生成 ID、归一 UTC 时间、注入 `fetched_at` 与 `raw`，使不可绕过的机制无法被单个适配器遗漏。
  - naive `published_at` 按北京时间（UTC+8，无夏令时，用固定偏移避免 Windows tzdata 依赖）解释后转 UTC。
  - 单条坏记录由模板方法捕获 `ValueError`/`TypeError`，记 `WARNING` 日志后跳过，不影响同批其他消息；`SourceError` 不被吞掉，由调度层记录并继续其他源。
  - 标题为空（空串、纯空白或非字符串）的条目在 `fetch_messages()` 统一判定为无效并记 `WARNING` 跳过，不生成 `Message`、不入库、不展示；不改写标题补造内容，三类源行为一致。
- 对应测试：`tests/test_sources_base.py`（11 个用例，含 `caplog` 日志断言与空标题参数化用例）

### core/config（`src/core/config.py`）
- 职责：读取并校验 JSON 配置，返回只读的 `AppConfig`；不持有网络客户端或数据库连接，词典/映射表文件本身由 `analysis` 模块落地。
- 公开接口：`DEFAULT_CONFIG_PATH`、`LOCAL_OVERRIDE_PATH`、`SourceConfig(enabled, endpoint, endpoints={})`、`StorageConfig(db_path, retention_days)`、`AnalysisConfig(lexicon_path, mapping_path, rule_version)`、`AppConfig(poll_interval_seconds, sources, storage, analysis)`、`load_config(path=None) -> AppConfig`。
- 设计决策：
  - `path=None` 时 `config/local.json` **整体替代** `config/settings.json`（不做字段合并），行为可预期；显式传 `path` 时绕过 `local.json`。
  - 默认路径常量锚定项目根目录（由 `__file__` 推导），不随进程工作目录漂移；配置内相对路径按**配置文件所在目录**解析为绝对路径。
  - `sources` 与 `SourceConfig.endpoints` 均用 `MappingProxyType` 保证运行期只读；严格校验顶层键、`sources` 三键齐全、`poll_interval_seconds >= 10`、`retention_days >= 1`、启用源 `endpoint` 或 `endpoints` 非空，非法配置直接抛带字段名的 `ValueError`。
  - `endpoints` 是可选的多子端点映射（如 `official` 的 `szse`/`sse`），在保持 `SourceKind` 三分类与既有单 `endpoint` 配置兼容的前提下支持一个源覆盖多个交易所。
  - `config/settings.json` 中三类源均按实测路径启用，不凭猜测编造地址。
- 对应测试：`tests/test_config.py`（26 个用例）

### core/models（`src/core/models.py`）
- 职责：定义跨层传递的数据模型（`Message`、`StockImpact`、`AnalysisResult`）、枚举类型别名与固定免责声明，并在构造时校验不可绕过的约束；不依赖网络、存储或 UI。
- 公开接口：
  - `Sentiment = Literal["bullish", "bearish", "neutral"]`、`SourceKind = Literal["cls", "eastmoney", "official"]`
  - `DISCLAIMER: str`
  - `build_message_id(source, source_id=None, *, published_at=None, title="", content="") -> str`
  - `Message(id, source, title, content, published_at, fetched_at, url, raw=None)`
  - `StockImpact(code, name, direction, matched_terms, reason, score)`
  - `AnalysisResult(message_id, sentiment, hits, matched_terms, reason, rule_version, disclaimer, analyzed_at)`
- 设计决策：
  - 三个模型均为 `frozen=True` dataclass，保证采集层产出后分析层与展示层只读，避免跨层隐式修改。
  - 时间统一为带时区的 `datetime`，并在校验中拒绝 naive datetime；去重 ID 回退路径将发布时间归一到 UTC 再哈希，避免同一时刻不同时区表示产生两个 ID。
  - `disclaimer` 通过相等性校验强制等于 `DISCLAIMER`，`reason`、`rule_version` 强制非空，`hits` 禁止重复代码，从模型层守住可追溯性。
  - `score` 明确定义为 0.0~1.0 的规则匹配强度而非概率，仅用于排序。
- 对应测试：`tests/test_models.py`（27 个用例）

## 模块依赖关系

```
app ──> sources/*, storage/sqlite_store, analysis/rule_engine, ui/tk_app, core/*
sources/* ──> core/models, core/config, tools/http_client
tools/http_client ──> requests（第三方依赖）
storage/sqlite_store ──> core/models, core/config
analysis/lexicon ──> core/config
analysis/rule_engine ──> core/models, analysis/lexicon
ui/tk_app ──> core/models
```

- `core/config ──> core/models`（复用 `SourceKind` 类型别名）；`core` 不依赖任何上层模块
- `sources`、`storage`、`analysis`、`ui` 之间互不直接依赖，全部经由 `core` 的数据模型连接
- 依赖方向单向，禁止循环依赖
