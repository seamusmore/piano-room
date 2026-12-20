# piano-room — 露娜钢琴房

露娜的实时钢琴演奏系统 = **服务端**（调度器 + 浏览器端 Tone.js 发声）+ **Hermes 插件**（LLM 侧 7 个工具）。

```
plugin/   Hermes 插件：plugin.yaml / __init__.py / scripts/controller.py / SKILL.md
server/   钢琴房服务：server.py（aiohttp + WS :8768）、scheduler、interpreter、templates/、static/
```

## 两部分

- **plugin/** — 装进 `~/.hermes/plugins/piano-room/`。LLM 通过 `piano_parse` / `piano_stream_seed` / `piano_stream_push` / `piano_stream_close` / `piano_pause` / `piano_stop` / `piano_status` 调用服务（HTTP API），`piano_parse` 在插件进程内直接用 mido 解析 MIDI。详见 `plugin/README.md`。
- **server/** — 独立进程，端口 8768，systemd 管（`server/piano-room.service`）。大脑（LLM）逐乐句推、手指（Scheduler）逐音符推、浏览器（Tone.js）实时合成。详见 `server/README.md`。

## 没进仓库的东西

`server/static/samples/`（钢琴音色采样，太大）和 `server/presets/`（MIDI 曲目，二进制）不入 git，按需从本地取。
