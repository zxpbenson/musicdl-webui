# 声轨 · musicdl WebUI

在自己的电脑上用浏览器搜歌、听歌、看同步歌词，把喜欢的歌曲和歌词保存到本地。支持咪咕音乐、网易云音乐、酷我音乐、QQ 音乐、酷狗音乐、千千音乐、5sing 和街声。

![声轨的搜索结果、音源切换、收藏和底部播放器](docs/images/musicdl-webui.png)

*截图来自项目实际页面，使用示例曲目和封面。可用歌曲、音质和歌词由音源决定。*

[环境依赖](#环境依赖) · [快速开始](#快速开始) · [使用指南](#使用指南) · [常见问题](#常见问题) · [已知问题和修复记录](docs/bug_list.md)

## 环境依赖

**按下面的教程安装，只需额外安装并启动 [Docker Desktop](https://www.docker.com/products/docker-desktop/)。** 使用电脑自带的浏览器即可打开声轨。

- Docker Desktop 已包含 Docker Engine、命令行工具和 Docker Compose，[无需单独安装 Compose](https://docs.docker.com/compose/install/)。
- 首次启动时，Docker 会在容器镜像中准备好 Python 3.11、musicdl、Flask 和 requests。电脑上无需安装 Python、Node.js 或数据库。使用 ZIP 下载项目也无需安装 Git。
- 首次构建和在线搜歌、播放、下载需要联网。请为本地音乐预留足够的磁盘空间。

如果你在 Linux 上已经安装了 Docker Engine 和 Docker Compose 插件，可以直接使用，省去安装 Docker Desktop 这一步。

**检查环境**（可选）：打开终端或 PowerShell，依次运行以下命令。

```bash
docker version
docker compose version
```

第一条命令能看到 `Client` 和 `Server` 两部分，第二条显示 Compose 版本号，就可以继续了。如果提示无法连接 Docker，请先启动 Docker Desktop，等它完成启动后再试。

## 快速开始

### 1. 下载项目

点击 GitHub 页面上方的绿色 **Code → Download ZIP**，解压后打开包含 `docker-compose.yml` 的文件夹。

熟悉 Git 的用户也可以在终端运行以下命令。

```bash
git clone https://github.com/zxpbenson/musicdl-webui.git
cd musicdl-webui
```

### 2. 选择音乐保存位置

在项目文件夹中打开终端。Windows 可在文件夹空白处右键选择“在终端中打开”。macOS 可打开“终端”，输入 `cd `（带空格），把项目文件夹拖进去再按回车。

**首次安装**时按系统选择一组命令。默认保存到个人目录下的 `Documents/musicdl`。已有 `.env` 的用户跳过这一步，避免覆盖自己的设置。

**macOS / Linux**

```bash
mkdir -p "$HOME/Documents/musicdl"
printf 'MUSICDL_HOME="%s/Documents/musicdl"\n' "$HOME" > .env
```

**Windows PowerShell**

```powershell
$musicDir = Join-Path $HOME 'Documents\musicdl'
New-Item -ItemType Directory -Force -Path $musicDir | Out-Null
'MUSICDL_HOME="' + $musicDir.Replace('\', '/') + '"' | Set-Content -Encoding utf8 .env
```

想换到其他磁盘？用文本编辑器打开项目里的 `.env`，把路径改为自己的绝对路径，例如 `MUSICDL_HOME="D:/Music/musicdl"`。如果从 `.env.example` 复制，请去掉所选配置行开头的 `#`，只保留一个有效路径。

### 3. 启动并打开网页

在刚才的终端运行以下命令。首次启动需要下载镜像和依赖，可能要等几分钟。

```bash
docker compose up -d --build
```

打开 **[http://localhost:8000](http://localhost:8000)**，看到“声轨”后就可以搜歌了。启动完成后可以关闭终端。macOS 和 Linux 用户也可以用 `./start.sh` 构建并启动。

> 本项目使用 Flask 开发服务器，适合个人本机使用，没有登录保护。默认端口映射可能允许局域网访问。仅需本机访问时，可将 `docker-compose.yml` 中的 `"8000:5000"` 改为 `"127.0.0.1:8000:5000"` 后重新启动。请勿直接暴露到公网。

## 使用指南

| 想做什么 | 操作 |
| --- | --- |
| 搜歌 | 输入歌名或歌手，按回车。首次默认选咪咕，点击顶部「音乐源」下拉按钮可多选，至少保留一个音源，浏览器会记住选择 |
| 播放 | 点击播放按钮或双击歌曲行。搜索结果只播放选中的一首，播完即停，任何模式都不会自动切歌或重复 |
| 播放顺序 | 从收藏或下载点播后，只在对应列表播放。点击底栏切换顺序（默认）、随机（每轮不重复）或重复（单曲循环）。浏览器会记住选择 |
| 收藏 | 点击星标，打开右下角下载面板，切到“收藏”查看。收藏不会自动下载音频 |
| 下载到电脑 | 点击向下箭头，在右下角“下载”查看进度。下载完成后可直接播放和连续切歌 |
| 保存歌词 | 有歌词时点击“词”。本地播放会优先读取与音频同名的 `.lrc` 文件 |

街声的部分歌曲需要先加载整首歌的音频分段，首次播放可能稍慢。点击面板外部或按 `Esc` 可以收起音源选择。

### 查看本地下载和收藏

点击首页右下角的下载按钮，就能查看本地歌曲。点击面板顶部的 **收藏**，可以切换到收藏列表。

![首页展开本地下载列表（演示数据）](docs/images/downloads.png)

打开歌词或下载/收藏面板后，点击面板外部、再次点击入口或按 `Esc` 即可关闭。部分歌曲只提供纯文字歌词，可手动滚动阅读。有时间标记的歌词支持同步高亮和点击跳转。点击歌词跳转和自动切歌时，歌词面板会保持打开。

### 编辑歌曲信息和封面

1. 打开右下角的 **下载**，点击已完成歌曲旁的铅笔。
2. 修改歌名、歌手和专辑。在 **在线匹配** 中用歌名和歌手搜索，从候选图片中挑选封面。默认 **仅封面**，会保留手填的内容。也可以选择 **仅歌曲信息** 或 **全部应用**，再点击候选项。
3. 确认预览后点 **保存修改**，信息会写进本地音乐文件。默认保留原文件名。勾选同步改名后，歌曲和同名歌词会一起改为“歌名 - 歌手”，遇到重名会停止保存。

![编辑歌曲信息与在线挑选封面（演示数据）](docs/images/editor.png)

也可以用 **上传封面** 选择本地 JPG 或 PNG 图片，最大 8 MB。支持编辑 MP3、FLAC、M4A/MP4、WAV 和 Ogg Vorbis/Opus。建议先备份珍贵的原文件。

新下载的歌曲会尝试自动补齐缺失的歌曲信息和封面，保留已有内容。补齐失败仍可下载原文件。

### 如何取消收藏或删除文件？

搜索结果、收藏、下载和底部播放栏共用三个按钮。灰色表示未保存，彩色表示已保存。下载中请等待进度结束。

| 按钮 | 点击灰色按钮 | 点击高亮按钮 |
| --- | --- | --- |
| ☆ 星标 | 加入收藏 | 立即取消收藏，不影响本地文件 |
| ↓ 下载 | 下载音频 | 删除本地音频，保留歌词和收藏 |
| 词 | 保存歌词 | 删除本地 `.lrc` 文件，保留音频和收藏 |

删除文件时，按钮会变成红色的“确认”。**3 秒内再次点击才会删除**，超时或切歌会取消确认。删除的是真实文件，包括手动导入的音频，请先备份重要内容。

取消收藏或删除音频后，记录会立即移除，当前页面仍保留原来那一行。切换标签或关闭面板不会清掉它，刷新网页后才会消失。你可以在原位置重新收藏或下载。删除音频后再播放会尝试从音源重新查找，能否找回取决于音源和曲目信息。

### 文件保存在哪里？

打开第 2 步设置的文件夹。以下是一个示例。

```text
musicdl/
├── downloads/
│   └── Migu/
│       ├── 夏天的风 - 南岸乐队.mp3
│       └── 夏天的风 - 南岸乐队.lrc
└── data/
    ├── favorites.json
    └── downloads.json
```

- **导入已有音乐**：把文件放进 `downloads/Migu`、`downloads/Netease`、`downloads/Kuwo`、`downloads/QQ`、`downloads/Kugou`、`downloads/Qianqian`、`downloads/FiveSing` 或 `downloads/StreetVoice`，建议命名为 `歌名 - 歌手.mp3`。运行 `docker compose restart` 后刷新页面。
- **备份或换电脑**：停止服务后复制整个 `musicdl` 文件夹，包含 `downloads` 和 `data`。项目更新时请保留自己的 `.env`。

## 日常管理

在包含 `docker-compose.yml` 的项目文件夹中执行。

| 操作 | 命令 |
| --- | --- |
| 停止服务 | `docker compose stop` |
| 再次启动 | `docker compose start` |
| 查看运行状态 | `docker compose ps` |
| 查看最近日志 | `docker compose logs --tail=100` |
| 更新代码或修改配置后重新部署 | `docker compose up -d --build` |

重启会中断正在进行的下载。已经保存的文件和收藏会保留在你配置的目录中。

## 常见问题

**网页打不开怎么办？**

先确认 Docker 已运行，再执行 `docker compose ps`。如果提示 8000 端口被占用，把端口映射改为 `"127.0.0.1:8001:5000"`，重新部署后打开 [http://localhost:8001](http://localhost:8001)。

**提示 MUSICDL_HOME 未设置，或者找不到下载文件？**

检查 `.env` 是否与 `docker-compose.yml` 在同一目录，文件名不能是 `.env.txt`。确认路径行没有以 `#` 开头，并检查 Docker 是否有权访问该文件夹。修改后重新部署。

**搜不到歌曲，或收藏的歌突然不能播放？**

试试切换音源、换个关键词或重新搜索。在线地址可能过期，部分曲目受音源、地区或账号权限限制。收藏保存的是歌曲信息，需要离线播放时请提前下载。

**遇到其他问题？**

先查看 [已知问题和修复记录](docs/bug_list.md)。如果没有找到，可以[提交 GitHub Issue](https://github.com/zxpbenson/musicdl-webui/issues/new)，附上系统版本、操作步骤、预期结果和实际结果。分享日志或截图前请遮住私人路径、Cookie 和账号信息。

## 开发与致谢

- [工程架构与回归测试](docs/architecture.md) · [缺陷与回归记录](docs/bug_list.md)
- 基于 [CharlesPikachu/musicdl](https://github.com/CharlesPikachu/musicdl) 及其 `claudeai-modern-web-music-player` 示例开发，使用 Python 3.11、Flask 和原生 JavaScript。当前镜像固定使用 musicdl 2.14.2。
- 请遵守 [musicdl 上游许可](https://github.com/CharlesPikachu/musicdl#license) 和各音乐平台的使用条款。仅处理你有权使用的音乐，请勿分发镜像或未经授权的音频。
