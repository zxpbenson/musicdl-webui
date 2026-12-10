# musicdl WebUI（Docker）

把 [musicdl](https://github.com/CharlesPikachu/musicdl) 以 Web 界面的方式跑在本机容器里。
界面取自 musicdl 自带的 `examples/claudeai-modern-web-music-player`，只做了容器化改造。

## 启动

```bash
./start.sh
# 或
docker compose up -d
```

浏览器打开 <http://localhost:8000>。

## 结构

```
Dockerfile            python:3.11-slim + musicdl==2.14.2 + flask
docker-compose.yml    端口 8000:5000，下载目录挂载
app.py                Flask 后端（SSE 流式搜索 / 音频代理 / 下载进度）
static/               前端（index.html / app.js / style.css）
```

## 对上游 example 的唯一改动

`_safe_search()` 去掉了一个 `progress_id=0` 参数（app.py:220 附近）。

上游 example 按 `BaseMusicClient._search(..., progress_id: int = 0)` 的签名调用，
但实际各音源子类（Migu / Netease / QQ / Kuwo）的 `_search` 都不接受 `progress_id`。
`usesearchheaderscookies` 装饰器会把它原样透传，于是每次都抛 `TypeError`，
而调用处是 `except Exception: pass`，异常被静默吞掉，表现为**搜索永远返回 0 条、界面无报错**。

## 已实测通过

- 搜索：咪咕源返回 8 条，含直链、时长、封面、歌词
- 播放：`/api/stream/<token>` 返回 206 + Content-Range，可拖动进度
- 封面 / 歌词接口正常
- 下载：分块下载带实时进度，文件落到宿主机 `~/Documents/musicdl/<源>/`

## 音乐源

默认只启用咪咕（`app.py` 里的 `SUPPORTED_SOURCES`），网易云 / 酷我 / QQ 在界面顶部一键启用。
这四个源都不需要 FFmpeg、N_m3u8DL-RE、Bento4 等外部二进制，所以镜像里没装。
若加入 Apple / TIDAL / SoundCloud 等源，需按 musicdl README 额外安装这些工具。

VIP 音质要在 `ClientManager._build()` 里给对应源传 `default_search_cookies`。

## 注意

- 镜像里跑的是 Flask 开发服务器，仅够本机自用。
- 下载任务和曲目 token 都存在内存里，容器重启即丢失（重新搜索即可）。
- musicdl 采用 PolyForm Noncommercial 1.0.0 许可，仅供学习研究，请勿分发镜像。
