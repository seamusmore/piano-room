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
│                       │                               │
│  API: /start_stream → /phrase → /close_stream         │
│  渲染延迟到这里：弹出事件时做 personality 加工          │
│  + sustain_ms 计算（不在 push 路径上）                 │
└──────────────────────────────────────────────────────┘
                        │ WebSocket
                        ▼
┌──────────────────────────────────────────────────────┐
│                   浏览器 (index.html)                 │
│                                                       │
│  WS 收事件 → Tone.Sampler 播放 → 键盘高亮              │
│  事件: {"t":"on","n":60,"v":80,"h":500,"s":500}       │
│    h=hold_ms (高亮灭灯)  s=sustain_ms (音频release)    │
│  高亮: setTimeout(holdMs) 灭灯（手指抬起=键回弹）      │
│  音频: triggerRelease 在 sustainMs 时刻                │
│  release 后 Sampler 自然衰减 1.2s（固定参数）          │
└──────────────────────────────────────────────────────┘
```

## 流式演奏

露娜逐乐句调用工具推送 MIDI，不是一次性推全部音符。流水线并行：弹第一句时已经在想第二句。详见 [Hermes 集成方案](hermes-integration-plan.md)。

## 可用乐谱

统一存放在 `presets/` 目录下，共 36 首钢琴独奏 MIDI。常用曲目包括：卡农、致爱丽丝（完整版）、月光奏鸣曲、月光（德彪西）、托卡塔与赋格、The Entertainer、阿拉伯风格曲（德彪西）、小狗圆舞曲、裸体舞曲、爱的喜悦、巴赫谐谑曲、维瓦尔第冬、爱情故事、回忆（Cats Memory）、水边的阿狄丽娜（×2版）、哈农练习曲×2、Attwood小奏鸣曲、小奏鸣曲30706、天空之城、海の見える街、穿越时空的思念、千与千寻、哈尔的移动城堡 Merry-Go-Round、幽灵公主、龙猫散步 Sanpo、菊次郎的夏天 Summer、罗密欧与朱丽叶、海顿小夜曲、哆啦A梦主题曲、圣斗士星矢、欢乐颂 等。

新乐谱下载后放到 `presets/` 目录即可使用。**只放钢琴独奏 MIDI**，多轨合奏/合唱谱入库前检查 track_name，非 "Piano" 的删掉。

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
├── api_handler.py         # REST API 处理（原始 events + personality 入队，不调 interpreter.render）
├── ws_handler.py          # WebSocket 管理
├── scheduler.py           # 手指调度器（FIFO 队列 + 弹出时渲染 _render_event）
├── interpreter.py         # 诠释层（力度/节奏，保留供其他调用方）
├── personality.py         # 人格参数（触键风格 + pedal_extend_ms 延音踏板）
├── midi_parser.py         # MIDI 文件解析
├── chord_theory.py        # 和声理论
├── composer.py            # 即兴作曲
├── presets/               # MIDI 乐谱文件（36首钢琴独奏）
├── templates/
│   └── index.html         # 浏览器播放页面 (Tone.js)
├── static/
│   └── samples/           # Salamander 钢琴采样 (不纳入 git)
├── venv/                  # Python 虚拟环境 (不纳入 git)
├── oemer_venv/            # OMR 工具独立 venv (不纳入 git)
├── hermes-integration-plan.md  # Hermes 集成方案（工程实现文档）
└── piano-stream-architecture.html  # 完整技术方案（独立 LLM 场景）

~/.hermes/plugins/piano-room/
├── __init__.py            # 插件入口（注册 7 个工具）
├── SKILL.md               # 演奏指南（bundled skill）
└── scripts/
    └── controller.py      # 工具实现（parse_section + push_seed + push_phrase）
```

### 双 duration 架构

系统有两个时长维度，彻底分离：

| | hold_ms | sustain_ms |
|---|---|---|
| 含义 | 手指按键时长 | 实际发声时长 |
| 谁产出 | LLM push 出来 | scheduler 弹出时合成 |
| 控制什么 | 高亮灭灯 | triggerRelease 时机 |
| 公式 | — | hold_ms + pedal_extend_ms |

- 不踩踏板：sustain_ms = hold_ms，松手即 release，Sampler 自然衰减 1.2s
- 踩踏板：sustain_ms = hold_ms + pedal_extend_ms，松手后延长
- 不传 note_off（会杀音 + 翻倍 output），用 hold_ms + sustain_ms 替代

### 异步渲染

push 时只入队（微秒级），scheduler 播放线程弹出事件时才做 personality 加工 + sustain_ms 计算。LLM 不等渲染完成，立即返回去加工下一段。

## Hermes 插件

插件位于 `~/.hermes/plugins/piano-room/`，注册 7 个工具：

| 工具 | 用途 |
|------|------|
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