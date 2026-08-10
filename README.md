# 钢琴房插件 (piano-room)

露娜钢琴房的 Hermes 插件 — 7 个工具，通过 HTTP API 调用独立钢琴房服务。

## 依赖

插件侧 `piano_parse` 工具直接解析 MIDI 文件，依赖 `mido` 包。

```bash
uv pip install --python /home/admin/.hermes/hermes-agent/venv/bin/python mido
```

`mido` 是纯 Python 轻量包，无 C 扩展，不与 Hermes 环境冲突。

## 工具

| 工具 | 说明 |
|------|------|
| `piano_parse` | 解析 MIDI 文件指定时间段，返回原始音符事件 |
| `piano_stream_seed` | 推第一段到手指队列，启动演奏 |
| `piano_stream_push` | 追加后续段到手指队列 |
| `piano_stream_close` | 收尾关闭流 |
| `piano_pause` | 暂停/继续演奏 |
| `piano_stop` | 停止演奏 |
| `piano_status` | 查询钢琴房状态 |

## 架构

```
大脑 (LLM) → 插件工具 (controller.py) → HTTP API → 钢琴房服务 (:8768) → WebSocket → 浏览器 (Tone.js)
```

- 插件侧：`controller.py` 转发指令到钢琴房服务 HTTP API
- `piano_parse` 例外：在插件进程内直接用 mido 解析 MIDI，不走 HTTP
- 钢琴房服务：独立进程，端口 8768，systemd 管理 (`piano-room.service`)