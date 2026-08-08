# 🎹 露娜钢琴房

> 在 LLM 延迟约束下，构建一个有灵魂的实时钢琴演奏系统。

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
| 插件 | `~/.hermes/plugins/piano-room/`（薄转发层） |
| 访问方式 | SSH 隧道（WindTerm）→ `http://localhost:8768/` |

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

## 当前状态 (2026-08-08)

### 已知 Bug

#### Bug 1: 延音不工作 — 音符被截止
- **现象**: 第二个音符响起时，第一个音符立刻被截止，听不到正常延音重叠
- **根因**: `Tone.Sampler.triggerRelease()` 默认 release 时间极短（~0.1s），MIDI note_off 一到就几乎瞬间杀音；没有 sustain pedal 模拟
- **修复方案（方案A）**: 调长 release 时间 + 加 sustain pedal 模拟 + 长音自然衰减

#### Bug 2: 音色差
- **原因1**: 采样不完整 — 前端引用 30 个采样，实际只有 23 个（缺 Fs1, A1, A2, Ds7, Fs7, A7, C8）
- **原因2**: 采样文件过小（29KB~117KB），疑似被截断/压缩，完整 Salamander 单个采样通常 200KB~1MB
- **原因3**: 没有效果链 — `Sampler → Destination` 直出，无混响无共鸣
- **修复方案（方案A）**: 补全采样 + 加 Reverb 效果链 + 评估换完整版采样

## 方案规划

### 方案 A: 修复 Tone.js 端（当前优先）

在现有架构上修，改动量小：

- [x] 初始化 Git 仓库
- [ ] 修复延音 bug（sustain pedal + release 时间）
- [ ] 补全缺失的 7 个采样文件
- [ ] 加混响效果链（Sampler → Reverb → Destination）
- [ ] 评估采样质量，必要时换完整版 Salamander
- [ ] 重启服务 + 验证

**优点**: 改动量小，半天可完成
**天花板**: 浏览器端合成，音质"接近真钢琴"但不是"真钢琴"

### 方案 C: 双轨并行（未来演进）

WS 推 MIDI 事件做键盘可视化 + 服务端渲染音频流做声音。

```
┌──────────────────────────────────────────────────────┐
│                      服务端 (8768)                     │
│                                                       │
│  ┌─────────┐    ┌───────────┐    ┌────────────────┐   │
│  │  大脑    │───▶│ Scheduler  │───▶│  WS Handler   │──▶│ MIDI 事件 (键盘可视化)
│  │ (LLM)   │    │ (deque队列)│    │               │   │
│  └─────────┘    └─────┬─────┘    └───────────────┘   │
│                       │                               │
│              ┌────────▼────────┐                      │
│              │  FluidSynth     │                      │
│              │  + SoundFont    │──▶ 音频 chunk ──▶ WS │ 音频流 (声音)
│              │  (服务端渲染)    │                      │
│              └─────────────────┘                      │
└──────────────────────────────────────────────────────┘
                        │ WebSocket (双路)
                        ▼
┌──────────────────────────────────────────────────────┐
│                   浏览器 (index.html)                 │
│                                                       │
│  路1: WS MIDI 事件 → 键盘高亮 (可视化)                 │
│  路2: WS 音频 chunk → Web Audio API 播放 (声音)        │
└──────────────────────────────────────────────────────┘
```

#### 服务端

| 组件 | 说明 |
|------|------|
| FluidSynth | 服务端软件合成器，用 SoundFont 渲染 PCM 音频 |
| SoundFont | 钢琴音色库（Steinway B / Salamander），~30~150MB |
| 音频编码 | Opus 编码 (~128kbps) 或 PCM 裸推 (~1.4Mbps) |
| 内存开销 | ~100~200MB（引擎 + SoundFont + 缓冲） |
| CPU 开销 | 低（单音轨钢琴渲染，2核够用） |

#### 传输

| 方案 | 带宽 | 延迟 | CPU | 音质 |
|------|------|------|-----|------|
| PCM 裸推 | ~1.4 Mbps | 最低 | 最低 | 无损 |
| Opus 编码 | ~96~128 kbps | +20~50ms | 中等 | 近无损 |

走 SSH 隧道时建议 Opus 编码，带宽降到 1/10，代价是 20~50ms 编码延迟。

#### 浏览器端

- 路1: WS MIDI 事件 → 键盘高亮（与现有逻辑相同）
- 路2: WS 音频 chunk → Web Audio API `AudioBuffer` 播放
- 两路需时间同步：MIDI 事件驱动键盘高亮，音频 chunk 独立播放，键盘略早于声音到达（视觉先行）

#### 前提条件

- 服务器内存足够（已确认：3.5G 总量，1.6G 可用，FluidSynth 需要 100~200MB）
- SSH 隧道带宽支持（Opus ~128kbps，任何隧道都能跑）
- 需要安装 FluidSynth + 高质量 SoundFont + 编码器（opusenc/lame）

#### 优点

- 音质专业级，延音/共鸣/踏板都是声学建模自然产生
- 键盘可视化保留
- 天花板高，后续可扩展更多音色

#### 缺点

- 开发量大：服务端渲染管线 + 编码 + 双轨同步 + 前端改造
- 延迟比方案 A 略高（编码开销）
- 服务端依赖增加（FluidSynth + SoundFont）

## 读谱能力（待建设）

### 问题

钢琴房需要从乐谱获取 MIDI 数据来演奏。当前有三条路径：

1. **现成 MIDI 文件** — 从网上下载已有的 MIDI（如哈农、致爱丽丝）。简单可靠，但曲目覆盖有限。
2. **LLM 读谱** — 让大脑（LLM）看谱面图片直接生成音符数据。已尝试，**精度不够**：音高和节奏都有错误，不可用作生产路径。
3. **光学识谱（OMR）** — 用 OMR 工具从谱面图片自动提取音符，输出 MusicXML → MIDI。精度最高，但需要额外工具。

### OMR 方案评估 (2026-08-08)

| 工具 | 语言 | 依赖 | 内存 | 适配性 |
|------|------|------|------|--------|
| [oemer](https://github.com/BreezeWhite/oemer) | Python | onnxruntime（系统已有） | ~300-500MB | 纯 Python，无需 Java |
| [Audiveris](https://audiveris.com) | Java | JVM + Tesseract | ~500MB+ | 服务器无 Java，需额外安装 |
| [homr](https://github.com/liebharc/homr) | Python | onnxruntime | ~300-500MB | oemer 改进版，更新更活跃 |

**服务器资源**：3.5G 总内存，可用 ~1.6G，已跑钢琴房服务 + Hermes 网关。OMR 模型加载峰值可能触发 Swap，需要实测验证。

### 路线

- **短期**: 优先找现成 MIDI 文件，覆盖考级常见曲目
- **中期**: 安装 oemer/homr，验证内存是否够用，若可行则作为主要读谱路径
- **长期**: OMR → MusicXML → MIDI → 诠释层 → 流式推送，全链路自动化

### OMR 管线设计（待实现）

```
谱面图片 (PNG/PDF)
    │
    ▼
OMR 工具 (oemer/homr)
    │
    ▼
MusicXML
    │
    ▼
music21 / mido  ──→  MIDI 文件
    │
    ▼
midi_parser.py  ──→  NoteEvent[]
    │
    ▼
流式推送 (start_stream → phrase → close_stream)
```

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
├── brain_drive_stream.py  # 大脑驱动流式推送脚本
├── templates/
│   └── index.html         # 浏览器播放页面 (Tone.js)
├── static/
│   └── samples/           # Salamander 钢琴采样 (不纳入 git)
├── presets/               # MIDI 乐谱文件 (不纳入 git)
└── venv/                  # Python 虚拟环境 (不纳入 git)
```

## 许可证

MIT License

## 作者

露娜 🌙 & 谢宏