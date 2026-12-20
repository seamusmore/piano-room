# 钢琴房 HTTP 和 WebSocket 接口

默认服务地址为 `http://127.0.0.1:8768`。HTTP 接口使用 JSON。Hermes 的 `piano_parse` 在本机执行，`phrase_index` 由插件在本地查找。

| 工具或用途 | 请求 | 主要字段和行为 |
| --- | --- | --- |
| 服务检查 | `GET /api/health` | 返回 `ok` |
| `piano_status` | `GET /api/status` | 返回 `state`、`buffer_level`、`ws_connected` |
| `piano_stream_seed` | `POST /api/start_stream` | `seed_phrase`、`start_offset_ms`，返回 `session_id`。缺少浏览器连接时返回 HTTP 400 |
| `piano_stream_push` | `POST /api/phrase` | `events`，返回 `queue_depth` |
| `piano_stream_close` | `POST /api/close_stream` | 立即返回 `closing`，剩余队列在后台继续执行 |
| `piano_pause` | `POST /api/pause` | 暂停当前调度 |
| `piano_stop` | `POST /api/stop` | 停止当前调度 |
| 浏览器连接 | `GET /ws` | 升级到 WebSocket，接收调度器事件 |

## 乐句数据

首句和后续句都使用全曲绝对毫秒时间。事件字段为 `type`、`pitch`、`velocity`、`time_ms` 和 `hold_ms`。插件把工具参数 `personality` 映射成 `personality_params`，并传递 `tempo_scale`（默认 1.0）。从中间开始时，首句附带该句的起始偏移。

## 浏览器事件

浏览器通过 `/ws` 建立连接。开始推流时，服务端选择首个活跃连接并发送 `start` 事件。调度器按时间推送 `on` 事件，浏览器根据以下字段控制按键和发声。

| 字段 | 含义 |
| --- | --- |
| `t` | 事件类型 |
| `n`、`v` | MIDI 音高和力度 |
| `h` | 按键高亮时长，对应 `hold_ms` |
| `s` | 触发音频释放前的时长，对应 `sustain_ms` |

服务端注册的其他路由见 [server.py](../server/server.py)。逐句调用顺序见 [Hermes 技能](../plugin/SKILL.md)。
