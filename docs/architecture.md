# 声轨 · 工程架构

应用由 [app.py](../app.py) 启动。后端入口为 [create_app](../backend/__init__.py)，前端入口为 [main.js](../static/js/main.js)。组件交互的回归场景见 [缺陷记录](bug_list.md)。

## 目标与约束

保留单个 Flask 应用、原生 JavaScript 和 Docker Compose。重构要让维护者能在一个地方修改播放顺序，在一个地方处理音源兼容性，并能离线测试收藏和下载。继续支持现有 URL、HTTP 方法、JSON 字段、SSE 事件、挂载路径和旧数据文件。保留当前页面布局，无需前端构建工具。

## 设计原则

后续新增功能、接入音源和升级依赖时，必须满足前四项。第五项用于在可行方案之间做取舍。

1. **不强制登录第三方账号。** 用户无需登录音乐平台即可使用项目的基本功能。
2. **不强制申请 API Key。** 默认配置应能直接使用，无需用户注册开发者账号或自行获取密钥。
3. **不增加新手部署步骤。** 保持现有 Docker Compose 启动流程，无需用户在宿主机额外安装工具或手动配置服务。
4. **保护已有音源的可用性。** 新功能或新音源初始化失败、请求异常或超时时，其他音源仍应能独立完成搜索、播放和下载。接入前应验证这些故障场景。
5. **尽量避免新增 Docker 依赖。** 优先复用镜像中已有的库和工具。确需新增时，说明用途及其对镜像大小、构建时间和维护成本的影响。

## 工程目录

运行时的音乐和 JSON 文件由 Docker 挂载，见[数据与生命周期](#数据与生命周期)。

```text
musicdl-webui/
├── app.py                     # 保留启动入口
├── backend/
│   ├── __init__.py            # create_app()
│   ├── config.py
│   ├── storage.py
│   ├── registry.py
│   ├── services/              # 业务规则
│   │   ├── __init__.py
│   │   ├── search.py
│   │   ├── track.py
│   │   ├── favorite.py
│   │   ├── download.py
│   │   ├── streetvoice.py
│   │   ├── editor.py
│   │   ├── tags.py
│   │   ├── library.py
│   │   ├── lyric.py
│   │   └── local.py
│   └── routes/                # HTTP 和 SSE 接口
│       ├── __init__.py
│       ├── search.py
│       ├── media.py
│       ├── favorite.py
│       ├── download.py
│       └── editor.py
├── static/
│   ├── index.html
│   ├── js/
│   │   ├── main.js
│   │   ├── api.js
│   │   ├── store.js
│   │   ├── player.js
│   │   ├── queue.js
│   │   ├── search.js
│   │   ├── favorites.js
│   │   ├── drawer.js
│   │   ├── editor.js
│   │   ├── downloads.js
│   │   ├── lyrics.js
│   │   ├── visualizer.js
│   │   ├── actions.js
│   │   └── utils.js
│   └── css/
│       ├── base.css
│       ├── search.css
│       ├── player.css
│       ├── drawer.css
│       └── editor.css
├── tests/
│   ├── backend/               # 接口、存储与业务规则
│   └── frontend/              # 交互和状态回归
├── docs/
│   ├── architecture.md
│   ├── bug_list.md
│   └── images/
│       ├── musicdl-webui.png
│       ├── downloads.png
│       └── editor.png
├── .env.example
├── Dockerfile
├── docker-compose.yml
├── start.sh
└── README.md
```

## 后端

```mermaid
flowchart TD
    A["app.py"] --> B["backend.create_app()"]
    B --> C["Flask Blueprints"]
    C --> D["业务服务"]
    D --> E["曲目注册表与下载任务"]
    D --> F["JSON 存储与本地文件"]
    D --> G["musicdl 音源适配"]
```

下表路径相对于 `backend/`。依赖从入口流向业务服务，再到存储和音源。底层模块不导入路由或入口。

| 模块 | 主要职责 |
| --- | --- |
| `__init__.py`、`config.py` | 创建应用、注册蓝图、初始化共享实例，集中定义目录、音源和超时 |
| `routes/search.py` | 音源列表、搜索参数校验、搜索事件流 |
| `routes/media.py` | 首页、静态文件、音频 Range 请求、封面、歌词及本地文件响应 |
| `routes/favorite.py`、`routes/download.py` | 收藏增删与解析、下载任务、进度、历史和删除 |
| `services/search.py`、`services/track.py` | 调用 musicdl 客户端、并发搜索、去重、曲目键和元数据转换 |
| `services/favorite.py` | 收藏读写、按音源标识重新解析、处理不可用曲目 |
| `services/streetvoice.py` | 用 m3u8 和 PyAV 从街声公开的 MP3 分段提取音频帧，按顺序合并。播放和下载共享最近两首的内存缓存，每首最多 48 MiB |
| `services/download.py` | 按曲目复用任务、写入临时文件、完成后登记、向前端报告进度 |
| `services/library.py` | 从服务端记录恢复曲目信息，独立保存或删除歌词 |
| `services/local.py`、`services/lyric.py` | 文件定位、启动扫描、同名 LRC 读写、删除范围校验 |
| `registry.py`、`storage.py` | 音源客户端、内存中的播放凭证、JSON 读写锁和原子替换 |

**维护注意事项**

- `app.py` 继续暴露 Flask 应用。Dockerfile 会复制整个 backend 包。目录基准保持在项目根，避免移动模块后把数据写入 `backend/downloads`。
- `SOURCE_ORDER` 由 `SUPPORTED_SOURCES` 的声明顺序生成。主搜索和编辑器共用下拉面板选择的音源。酷狗单次请求超时设为 3 秒，避免单个解析服务耗尽搜索时间。
- 当前固定 musicdl 2.14.2。升级时检查私有方法 `_constructsearchurls`、`_search` 的参数。部分音源不接收 `progress_id`，应保留覆盖该情况的测试，避免异常被误判为零结果。
- 进程内共享注册表和任务锁。多进程部署前需解决跨进程的任务、凭证和文件写入协调。当前按单进程本机使用设计。

### 歌曲编辑

`routes/editor.py` 通过下载 ID 提供 `/api/downloads/<download_id>/metadata`（GET、POST）和 `/api/downloads/<download_id>/cover`（GET）。路径由服务端查询。搜索候选使用独立的 SSE 请求和现有封面代理，只有保存时才上传选中的图片。

```mermaid
flowchart LR
    A[读取本地标签与文件版本] --> B[编辑文字或预览封面]
    B --> C[保存时检查版本与重名]
    C --> D[写入临时副本并回读校验]
    D --> E[替换音频并按需改名歌词]
    E --> F[更新下载和关联收藏]
    F --> G[刷新列表和播放器]
    F -->|写入失败| H[回滚文件与记录]
```

`services/editor.py` 协调保存和回滚。改名后保留曲目 key，播放与歌词读取优先通过下载记录定位文件。`services/tags.py` 使用 musicdl 已安装的 Mutagen 处理标签和内嵌图片。新下载完成时仅补齐缺失项，写入失败保留原文件。

## 前端

在 `static/index.html` 中通过 `type="module"` 加载 `static/js/main.js`。下表各模块均位于 `static/js/`。

| 模块 | 负责的行为 |
| --- | --- |
| `main.js` | 启动、装配依赖、注册全局事件和快捷键 |
| `api.js` | HTTP 请求、SSE 订阅与关闭、错误处理 |
| `store.js` | 按曲目键维护收藏、本地状态和任务索引，通知相关视图刷新 |
| `queue.js` | 管理播放来源、顺序、当前项和上下首边界 |
| `player.js` | 控制唯一的 audio 元素，处理播放、暂停、结束和切歌 |
| `search.js`、`favorites.js`、`downloads.js` | 各列表的交互、渲染和数据加载 |
| `editor.js` | 管理编辑弹窗、候选封面去重、预览、上传及保存，独立于主搜索列表 |
| `drawer.js` | 统一管理歌词面板和下载/收藏面板的开关、互斥、外部点击、Esc、标签切换及角标 |
| `lyrics.js`、`visualizer.js` | LRC 解析、歌词定位、音频可视化 |
| `actions.js`、`utils.js` | 通用按钮、确认操作、提示和格式化 |

保留单个 HTML。样式按基础、搜索、播放器、抽屉拆到 `static/css/`，保持加载顺序，检查隐藏状态和窄屏布局。

#### 歌曲编辑

`routes/editor.py` 通过下载 ID 提供 `/api/downloads/<download_id>/metadata`（GET、POST）和 `/api/downloads/<download_id>/cover`（GET）。路径由服务端查询。搜索候选使用独立的 SSE 请求和现有封面代理，只有保存时才上传选中的图片。

```mermaid
flowchart LR
    A[读取本地标签与文件版本] --> B[编辑文字或预览封面]
    B --> C[保存时检查版本与重名]
    C --> D[写入临时副本并回读校验]
    D --> E[替换音频并按需改名歌词]
    E --> F[更新下载和关联收藏]
    F --> G[刷新列表和播放器]
    F -->|写入失败| H[回滚文件与记录]
```

`services/editor.py` 协调保存和回滚。改名后保留曲目 key，播放与歌词读取优先通过下载记录定位文件。`services/tags.py` 使用 musicdl 已安装的 Mutagen 处理标签和内嵌图片。新下载完成时仅补齐缺失项，写入失败保留原文件。

## 前端状态流

以点击收藏为例，操作成功后按曲目键更新共享状态。各视图读取同一份收藏标记，避免列表已经取消收藏、播放器仍然亮星。请求失败时保留原状态并提示原因。

```mermaid
flowchart TD
    A["用户操作"] --> B["搜索、收藏或下载模块"]
    B --> C["api.js 请求后端"]
    C -->|成功| D["store.js 更新共享状态"]
    C -->|失败| E["显示错误提示"]
    D --> F["搜索结果"]
    D --> G["收藏列表"]
    D --> H["下载列表"]
    D --> I["底部播放器"]
```

### 播放队列与切歌

搜索只点播单曲，收藏和下载分别建立队列。切歌时递增请求版本号，防止较慢的解析结果覆盖后一次点播。

```mermaid
flowchart TD
    S["搜索结果点播"] --> G
    A["收藏或下载列表点播"] --> B["建立队列并定位当前项"]
    C["上一首、下一首或播放结束"] --> D{"队列中有可播放的目标项？"}
    D -->|否| E["不跳转，播完后停止"]
    D -->|是| F["更新队列位置"]
    B --> G["生成本次播放请求版本号"]
    F --> G
    G --> H["获取本地文件地址或解析播放 token"]
    H --> I{"仍是最新请求？"}
    I -->|否| J["丢弃过期结果"]
    I -->|是| K["播放并加载封面、歌词"]
    K -->|播放结束| L{"来自搜索？"}
    L -->|是| E
    L -->|否| M{"单曲重复？"}
    M -->|是| K
    M -->|否| C
```

### 状态规则

1. **曲目身份**。有音源标识时以音源和歌曲 ID 组成稳定键。手工导入的文件可用本地记录标识。播放 token 只用于暂时访问资源，下载 ID 标识任务或文件，列表下标只用于排序。
2. **播放队列**。搜索点播时禁用上下首，播完结束。收藏、下载仅在各自列表中按策略播放。顺序和随机播完一轮停止，随机模式的上一首回到实际播放历史。重复模式循环当前单曲，手动上下首仍按列表顺序。切换模式不打断播放。
3. **异步结果**。为每次切歌分配版本号。解析、歌词和封面只有在版本仍匹配时才能更新播放器。停止播放也应使旧请求失效。
4. **跨列表同步**。收藏、下载和歌词状态由共享数据派生。下载进度按任务 ID 合并，进度流断线后最多重连三次，任务失效时允许重试。删除确认绑定文件 ID，切歌后作废，暂停时删除当前文件也要清空播放器。

### 浏览器偏好

同一浏览器、同一站点下，`localStorage` 保存 `musicdl.playMode`（`sequence`、`shuffle`、`repeat`）和 `musicdl.sources`（音源 ID 数组）。首次默认顺序播放，兼容旧的 `musicdl.shuffle`。恢复音源时过滤已失效的 ID，没有可用选择时回退到服务端默认音源。存储受限时偏好仅在当前页面有效。

### 列表与实际保存状态

- 收藏星标取自 `state.favorites`，列表顺序取自 `state.favoriteRows`。取消收藏后立即更新 JSON 和星标，保留页面上的行。
- 下载按钮依据 `state.downloads` 中的有效文件记录判断。下载抽屉另存本页行，删除后清除文件 ID，重下时按曲目键复用原行并绑定新 ID。自动连播只选择已完成的本地文件，点击已删除行则尝试在线解析。
- 音频删除沿用 `DELETE /api/downloads/<id>`，只删除音频及对应下载记录。歌词按钮使用 `POST` 和 `DELETE /api/tracks/lyric`，服务端从曲目键、token 或下载 ID 定位同名歌词。两个删除动作都需在同一按钮上 3 秒内确认。
- 页面刷新会从持久化记录重建列表。后端进程内暂存移除曲目的元数据和歌词文本，便于原地恢复，重启后清空。音频文件没有回收站，重新下载需要音源可用。

## 数据与生命周期

| 内容 | 位置 | 重启后的处理 |
| --- | --- | --- |
| 收藏与下载记录 | `/app/data/favorites.json`、`/app/data/downloads.json` | 读取原文件，兼容没有音源键的旧记录 |
| 音频和歌词 | `/app/downloads/<音源>/` | 按路径补录已有音频，匹配同名 .lrc |
| 播放 token 和进行中的下载 | 进程内存 | 重新解析播放地址，未完成任务需重新发起 |

收藏解析先查短期 token，再找本地文件，最后在线搜索。实际播放时会再次检查本地文件。

## 本地回归测试

以下依赖只用于开发测试。运行应用仍然只需要 Docker 环境。在仓库根目录执行命令。

### 后端

使用安装了 Flask、Mutagen、m3u8 和 requests 的 Python 环境。测试将应用复制到临时目录，模拟 musicdl 和远程下载，不读取当前音乐目录。

```bash
python -m unittest discover -s tests/backend -v
```

覆盖搜索结果去重、SSE 进度、重复任务、下载中禁止删除、收藏、本地导入、歌词、HTTP Range、下载自动补齐标签、编辑封面、改名冲突及回滚。

#### 歌曲编辑

`routes/editor.py` 通过下载 ID 提供 `/api/downloads/<download_id>/metadata`（GET、POST）和 `/api/downloads/<download_id>/cover`（GET）。路径由服务端查询。搜索候选使用独立的 SSE 请求和现有封面代理，只有保存时才上传选中的图片。

```mermaid
flowchart LR
    A[读取本地标签与文件版本] --> B[编辑文字或预览封面]
    B --> C[保存时检查版本与重名]
    C --> D[写入临时副本并回读校验]
    D --> E[替换音频并按需改名歌词]
    E --> F[更新下载和关联收藏]
    F --> G[刷新列表和播放器]
    F -->|写入失败| H[回滚文件与记录]
```

`services/editor.py` 协调保存和回滚。改名后保留曲目 key，播放与歌词读取优先通过下载记录定位文件。`services/tags.py` 使用 musicdl 已安装的 Mutagen 处理标签和内嵌图片。新下载完成时仅补齐缺失项，写入失败保留原文件。

## 前端

测试使用 Node.js、Playwright 和本机 Google Chrome。若项目中没有测试依赖，可在临时目录安装 Playwright。以下命令适用于 macOS 和 Linux。

```bash
test_dir=$(mktemp -d)
npm install --prefix "$test_dir" playwright
NODE_PATH="$test_dir/node_modules" node tests/frontend/ui.cjs
NODE_PATH="$test_dir/node_modules" node tests/frontend/editor.cjs
```

第一组检查通过模拟接口控制请求先后顺序。第二组使用浏览器原生音频事件播放内存生成的静音 WAV，验证歌词跳转和自动连播。两组均拦截外部请求。

### 发布前检查

重新构建镜像，在独立目录验证旧版 JSON 和本地文件，再用实际音源检查搜索、播放、拖动和下载。请勿用个人曲库做删除测试。

`editor.cjs` 使用模拟搜索结果验证三种应用方式、封面上传和保存。
