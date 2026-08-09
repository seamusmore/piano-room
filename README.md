# 🎹 露娜钢琴房

> 露娜的实时钢琴演奏系统——大脑（LLM）逐乐句构思诠释，手指（Scheduler）逐音符推送，浏览器（Tone.js）实时合成发声。

## 角色模型

```
露娜 = 大脑（LLM · 构思诠释） + 手指（Scheduler · 逐音符推送）
钢琴  = 乐器（Tone.js · 浏览器端发声）
钢琴房 = 空间（独立服务，限定听众）
观众  = 谢宏
```

大脑和手指是两条并行流水线：大脑推得快就攒着，手指弹得快就排空，靠队列缓冲。

## 部署信息

| 项目 | 值 |
|------|------|
| 服务目录 | `/mnt/piano-room/` |
| HTTP/WS 端口 | 8768 |
| 进程管理 | systemd 用户级 `piano-room.service` |
| 采样目录 | `static/samples/`（Salamander Grand Piano, CC0） |
| 前端 | `templates/index.html`（Tone.js + WebSocket） |
| 插件 | `~/.hermes/plugins/piano-room/`（薄转发层，注册工具 + bundled skill） |
| 访问方式 | SSH 隧道（WindTerm）→ `http://localhost:8768/` |
| 乐谱目录 | `presets/`（统一存放 MIDI 文件） |

### 常用命令

```bash
systemctl --user start/stop/restart piano-room
journalctl --user -u piano-room -n 50 --no-pager
```

## 架构概览

```
┌──────────────────────────────────────────────────────┐
│                      服务端 (8768)                     │
│                                                       │
│  ┌─────────┐    ┌───────────┐    ┌────────────────┐   │
│  │  大脑    │───▶│ Scheduler  │───▶│  WS Handler   │   │
│  │ (LLM)   │    │ (deque队列)│    │ (推送到浏览器) │   │
│  └─────────┘    └───────────┘    └────────────────┘   │
│                                                       │
│  API: /api/start_stream → /api/phrase → /api/close    │
└──────────────────────────────────────────────────────┘
                        │ WebSocket
                        ▼
┌──────────────────────────────────────────────────────┐
│                   浏览器 (index.html)                 │
│                                                       │
│  WS 收事件 → Tone.Sampler 播放 → 键盘高亮              │
│  事件: {"t":"on","n":60,"v":80,"d":500}               │
│        {"t":"off","n":60}                             │
└──────────────────────────────────────────────────────┘
```

## 流式演奏

露娜逐乐句调用工具推送 MIDI，不是一次性推全部音符。流水线并行：弹第一句时已经在想第二句。详见 [Hermes 集成方案](hermes-integration-plan.md)。

## 可用乐谱

统一存放在 `presets/` 目录下。现有曲目：

| 文件名 | 曲目 |
|--------|------|
| `hanon_01.mid` | 哈农练习曲 №1 |
| `fur_elise.mid` | 致爱丽丝 |
| `fur_elise_classical.mid` | 致爱丽丝（古典版，18轨） |
| `attwood_sonatina_g.mid` | Attwood G大调小奏鸣曲 |
| `sonatina_2.mid` | 小奏鸣曲 №2 |
| `sonatina_3.mid` | 小奏鸣曲 №3 |
| `sonatina_30706.mid` | 小奏鸣曲（单轨） |

新乐谱下载后放到 `presets/` 目录即可使用。

## 读谱能力

从乐谱获取 MIDI 数据的三条路径：

1. **现成 MIDI 文件** — `presets/` 目录下的乐谱，简单可靠
2. **LLM 读谱** — LLM 看谱面图片直接生成音符，精度不够，不可用作生产路径
3. **光学识谱（OMR）** — OMR 工具从谱面图片提取音符，输出 MusicXML → MIDI，精度最高

OMR 管线（已验证）：

```
谱面图片 → homr/oemer → MusicXML → music21/mido → MIDI 文件 → presets/
```

> OMR 工具在独立 venv 中运行，不污染 Hermes 环境。

## 文件结构

```
/mnt/piano-room/
├── server.py              # HTTP + WS 服务入口
├── api_handler.py         # REST API 处理
├── ws_handler.py          # WebSocket 管理
├── scheduler.py           # 手指调度器（FIFO 队列）
├── interpreter.py         # 诠释层（力度/节奏/踏板）
├── personality.py         # 人格参数（触键风格）
├── midi_parser.py         # MIDI 文件解析
├── chord_theory.py        # 和声理论
├── composer.py            # 即兴作曲
├── presets/               # MIDI 乐谱文件
├── templates/
│   └── index.html         # 浏览器播放页面 (Tone.js)
├── static/
│   └── samples/           # Salamander 钢琴采样 (不纳入 git)
├── venv/                  # Python 虚拟环境 (不纳入 git)
├── oemer_venv/            # OMR 工具独立 venv (不纳入 git)
├── hermes-integration-plan.md  # Hermes 集成方案
└── piano-stream-architecture.html  # 完整技术方案（独立 LLM 场景）
```

## Hermes 插件

插件位于 `~/.hermes/plugins/piano-room/`，注册 8 个工具：

| 工具 | 用途 |
|------|------|
| `piano_play` | 即兴演奏 |
| `piano_stop` | 停止演奏 |
| `piano_pause` | 暂停/继续 |
| `piano_status` | 查询状态 |
| `piano_parse` | 解析 MIDI 文件指定时间段 |
| `piano_stream_seed` | 推第一乐句，启动播放 |
| `piano_stream_push` | 追加乐句到队列 |
| `piano_stream_close` | 收尾关闭流 |

插件自带 bundled skill（`SKILL.md`），规定了逐乐句流式演奏的工作流。加载方式：`/skill piano-room:piano-room`。

## 许可证

MIT License

## 作者

露娜 🌙 & 谢宏