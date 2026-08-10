# Hermes 集成方案 — LLM 逐乐句推送

> 适用于 Hermes 内部集成钢琴房（Linux 服务器远程部署，WebSocket 推 MIDI 事件给浏览器 Tone.js 合成）。
> 项目介绍见 [README.md](README.md)。
> 完整技术方案（含独立 LLM 场景）见 [piano-stream-architecture.html](piano-stream-architecture.html)。
> Windows 桌面版钢琴房作为另一个单独应用，不在本方案范围内。

## 核心思路

露娜在一轮对话里，自己切分乐句、加情感诠释、生成 MIDI，**每完成一个乐句就调用一次 `piano_stream_push` 工具推送**。钢琴服务维护队列缓冲，按乐谱速度合成播放。

```
LLM（露娜）:
  [想第1乐句 → 生成MIDI → 调piano_stream_push推送] ──→ [想第2乐句 → 生成MIDI → 推送] ──→ ...
                         ↑ 推完第1句立刻开始想第2句
手指（钢琴服务队列）:
                    [═══弹第1句═══]          [═══弹第2句═══]
                                     ↑ 弹第1句时LLM已在想第2句
                                     ↑ 流水线并行，不断流
```

## 为什么是真流式

| | 点歌机 | 伪流式 | 本方案 |
|---|---|---|---|
| LLM 生成 | 一次性全部 | 一次性全部 | **逐乐句生成** |
| 推送 | 一次性全推 | 分段推但全预计算 | **每句生成完立刻推** |
| 播放 | 等全部推完 | 边推边弹 | **边收边弹** |
| LLM 是否参与实时 | ❌ | ❌ | ✅ LLM 边想边推 |

关键：LLM 在同一轮对话里多次调用工具，每推完一个乐句就开始想下一个。第一个乐句推到钢琴服务后立刻开始弹，弹的时候 LLM 已经在想下一句。流水线并行，从用户角度看是一条连续不断的流。

## 与 stream_callback 方案的等价性

两种方案的延迟本质相同：

- **stream_callback 方案**：LLM 逐 token 输出 → 外部缓冲等出一个乐句 → 推送
- **本方案**：LLM 自己在内部想出一个乐句 → 调工具推送

两种都是"缓冲一个乐句的时间"。一个是在 LLM 外部做缓冲队列等待，一个是 LLM 自己内部切乐句的思考时间。延迟等价，用户体验等价。

## 本方案的优势

1. **不改 Hermes 源码** — 用现有工具调用机制，LLM 在一轮对话里多次调用 `piano_stream_push`
2. **不侵入 Hermes 内部** — 不需要注册 `stream_delta_callback` 钩子，不碰 agent 对象非公开属性
3. **切分交给 LLM** — LLM 理解乐句结构（起承转合、终止式），比正则匹配休止符准确得多
4. **钢琴服务队列天然支持** — 现有 `start_stream → feed_phrase → feed_phrase → close_stream` 就是为这个设计的

## 调用流程

### 1. 露娜收到弹琴指令

露娜收到"弹一段"或"来首曲子"的请求后：
- 获取乐谱（MIDI 文件 / 手工录入 / OMR 识别）
- 理解整首曲子的结构、情感、乐句划分

### 2. 逐乐句生成 + 推送

露娜在同一轮对话里：

```
第1次工具调用: piano_stream_seed(events=第1乐句MIDI, personality=诠释参数)
  → 钢琴服务启动播放，第1乐句入队列

第2次工具调用: piano_stream_push(events=第2乐句MIDI)
  → 第2乐句入队列（弹第1句时已在推第2句）

第3次工具调用: piano_stream_push(events=第3乐句MIDI)
  → 第3乐句入队列

...

最后一次工具调用: piano_stream_close()
  → 标记结束，队列弹完自动停
```

### 3. 钢琴服务侧

- `start_stream(seed)` — 第一句入队列，启动事件循环
- `feed_phrase(push)` — 后续乐句追加到 deque 尾部
- `close_stream` — 收尾标记
- scheduler 按乐谱 `time_ms` 逐音符弹出，推给 WebSocket
- 浏览器 Tone.js 边收边合成播放
- 队列里始终有 1-2 个乐句的缓冲，弹一句的同时收下一句

### 4. LLM 的乐句切分逻辑

LLM 自己做三层切分（与 HTML 方案的 PhraseChunker 对应）：

1. **LLM 标记（主）** — LLM 在理解乐谱时识别乐句边界（起承转合、终止式位置）
2. **休止间隙（辅）** — 较长休止自动断句
3. **8小节硬上限（兜底）** — 超过 8 小节强制截断

切分不需要代码实现，LLM 在生成 MIDI 时自己决定每次工具调用推多少小节。

## 诠释参数（3.2 方案 — LLM 输出 personality，工具融合）

### 设计原则

personality 由 LLM 显式输出，工具负责融合。LLM 对 personality 有完全控制权——传什么就是什么，工具不会擅自添加默认值。

**绝对不允许传 None。** 每次调用 `piano_stream_seed` / `piano_stream_push` 必须显式传 personality 参数，哪怕全传 0。

### 两种场景

| 场景 | 传什么 | 工具行为 |
|------|--------|----------|
| 简单场景（和弦测试、调试） | 只传 events | 原样透传，不加任何修饰 |
| 复杂场景（真实曲目） | events + personality + interpretation_map | 三层渲染（从粗到细） |

### 三层渲染管线（复杂场景）

```
1. interpretation_map → 乐句级（rubato曲线、dynamics渐变、moments覆盖）
2. personality → 逐音级（velvet_touch、left_hand_lag、sixth_hesitation、subito_intimacy）
3. jitter → 随机抖动（非和弦事件），参数来自 personality
```

### personality 参数（8个字段）

```json
{
  "phrase_end_ritard": 0.03,       // 句尾渐慢比例 0.0~0.05
  "left_hand_lag_ms": 10,          // 左手延迟触键 0~20ms
  "velvet_touch_bias": -3,         // 力度偏柔 -15~0
  "subito_intimacy": 0.15,         // 突然降到pp的概率 0.0~0.3
  "hesitation_on_sixth_ms": 30,    // 六级音犹豫 0~50ms
  "pedal_blur": 0.3,               // 踏板不完全清 0.0~0.5
  "velocity_jitter": 5,            // 力度随机抖动幅度（和弦自动跳过）
  "timing_jitter_ms": 15           // 时值随机抖动毫秒（和弦自动跳过）
}
```

### 和弦保护

同一 `time_ms` 的多个事件视为和弦，自动跳过 jitter，保证精确对齐。scheduler 批量弹出同 `time_ms` 事件一起推送，不逐个弹出。

### 简单场景透传

只传 events（不传 personality、不传 interpretation_map）→ interpreter 原样返回，personality=None，不调 `personality.apply()`，不加 jitter。用于和弦测试、调试、验证原始数据。

### 历史教训

- **personality 不受 LLM 控制** → 旧代码 api_handler 用服务端固定 `Personality()` 实例，忽略请求体的 `personality_params`。LLM 传不传都一样，personality 一定会生效。已修复：api_handler 从请求体读 `personality_params`，用 `Personality.from_dict()` 创建临时实例。
- **jitter 硬编码** → 旧代码 `_render_minimal` 硬编码 `velocity_jitter: 3, timing_jitter_ms: 10`，不受 LLM 控制。已修复：jitter 参数纳入 personality，默认值为 0。
- **和弦被加 jitter** → 旧代码对所有事件加 timing_jitter，和弦音被随机偏移变成分解和弦。已修复：和弦检测，跳过 jitter。

## 与 HTML 方案的关系

| | HTML 方案（stream_callback） | 本方案（LLM 逐句推送） |
|---|---|---|
| 适用场景 | 独立 LLM（不走 Hermes） | Hermes 内部集成 |
| LLM 输出 | streaming response 逐 token | 工具调用逐乐句 |
| 切分位置 | 插件内 LineChunker + PhraseChunker | LLM 自己切 |
| 推送方式 | 插件 hook 拦截 stream delta | LLM 直接调工具 |
| 改 Hermes 源码 | 不改，但需侵入 agent 内部 | **不改，纯工具调用** |
| 下游（钢琴服务） | 相同 | 相同 |

两套方案共享下游：钢琴服务队列、scheduler、WebSocket 推送、浏览器 Tone.js 合成。差异仅在上游——谁切乐句、怎么推送。

## 不做的事

- 不改 Hermes 源码
- 不注册 `stream_delta_callback` 钩子
- 不碰 agent 对象非公开属性
- 不在插件里做 LineChunker / PhraseChunker（切分交给 LLM）
- 不改 HTML 里的技术方案（那是独立 LLM 的方案）
- 不管桌面版（单独应用，独立设计）

## 变更记录

### 2026-08-09：前端音频修复

#### Bug 13: index.html JS 语法错误导致页面卡在"启动中"

`noteOn` 函数末尾出现重复闭合块（多出4行 `}` / `}, durationMs);` / `}`），导致整个 `<script>` 解析失败。`connect()` 从未执行，WebSocket 连不上。浏览器不报 SyntaxError，表现为页面静默卡在"启动中..."。

**修复**：删除重复闭合块。

#### Bug 14: AudioContext 休眠导致前几个音被吞（偶现）

**现象**：长时间静默后开始演奏，前 2~3 个和弦听不到或只听到半截。`AudioContext.state` 报 `running` 但 `currentTime` 冻结，第一个音到来时 AC 以极慢速度爬坡（wall clock 走 857ms，AC 只走 109ms，比率 12.7%），到第四个音才恢复 100%。

**根因**：浏览器音频线程节能休眠。`state` 仍报 `running`（不是 `suspended`），但 `currentTime` 停止推进。`triggerRelease(freq, now + duration/1000)` 的 release 目标是绝对 AC 时间戳，AC 走得慢导致 release 几乎和 attack 同时发生，音符瞬间被释放。

**修复（v4，连续 4 次验证通过）**：

1. **前端 `start` 事件时预热** — 创建 Oscillator 持续 2 秒（volume=-100dB, 1Hz sine），覆盖 1.5 秒等待期 + 前几个音符的爬坡窗口。关键：必须持续运行，1ms 脉冲不够（等待期内 AC 又睡回去）；volume 不能用 -Infinity（浏览器优化跳过，不产生实际音频处理）。

2. **后端 `start_stream` 推完 `start` 事件后等 1.5 秒** — `api_handler.py` 的 `handle_start_stream` 中 `push_event(start)` 之后加 `await asyncio.sleep(1.5)`，给 AC 爬坡到满速的充分时间。

3. **只作用于正式演奏**，不加在测试按钮（`handle_test`）——测试按钮的职责是秒弹验证。

**演进**：v1（triggerAttackRelease 真音符 +50ms 偏移，废弃）→ v2（Oscillator 1ms 无等待，废弃）→ v3（Oscillator 1ms + 1.5 秒等待，第一次成功第二次失败）→ v4（Oscillator 持续 2 秒 + 1.5 秒等待，4 次验证通过）。

详见 `~/.hermes/skills/creative/piano-room/references/frontend-audio-fixes.md` Bug 13/14。

### 2026-08-09：personality 局限性确认

personality 8 个参数（力度偏柔、时值抖动、踏板模糊、句尾渐慢等）只做微调，不改 MIDI 本身的音符、节奏、速度。极端风格对比（深夜独白 vs 兴奋明快）用户反馈"没听出来""只是没那么慵懒了"。

**结论**：真正能拉开风格差异的是速度（BPM），需要改变 events 的 time_ms 时间戳。速度控制目前不在 personality 参数范围内，是待实现功能。

### 2026-08-09：noteOn 时序修复

`noteOn` 改为 `triggerAttack(freq, now, vel)` + `triggerRelease(freq, now + duration/1000)`，release 在 AudioContext 时间轴上调度。`noteOff` 事件不调 `triggerRelease`，只清理 JS 状态（activeNotes/键盘高亮）。`setTimeout(durationMs)` 也只清理 JS 状态，不碰音频。

解决旧问题：`setTimeout` 用 wall clock 计时，AudioContext 刚启动时和 wall clock 不同步，setTimeout 会提前杀音。

### 2026-08-09：piano_play 工具删除 + personality 范围限制移除

**piano_play 删除**：piano_play 原先调用 `/api/test` 端点做即兴演奏，但只生成少量音符且不受 LLM 控制。删除后即兴演奏走标准 seed/push/close 流程，events 由 LLM 构思生成。服务端 `handle_test` / `/api/test` 保留（前端测试按钮使用）。

变更文件：
- `__init__.py`：删除 PIANO_PLAY_SCHEMA、_handle_play、register 注册、import start_improv
- `controller.py`：删除 start_improv 函数
- `SKILL.md`：即兴演奏改用 seed/push/close，明确标注 piano_play 已删除
- `README.md`：工具表 8→7

### 2026-08-10：键盘高亮误画到倒影修复

**现象**：演奏时蓝色高亮画到了倒影（反光）区域，而非下方真正的软键盘上。

**根因**：`highlightKey` 函数用 `document.querySelector('.key[data-midi="..."]')` 全局查询，倒影键盘 `#piano-reflection` 在 DOM 中排在 `#piano` 之前，`querySelector` 返回第一个匹配即倒影中的按键，高亮 class 被加到倒影元素上。

**修复**：选择器限定到 `#piano`：`document.querySelector('#piano .key[data-midi="..."]')`，确保只高亮真正的软键盘。

### 2026-08-10：速度控制（tempo_scale）

**背景**：personality 8 个参数只微调 velocity/timing/pedal，不改 time_ms。真正改变速度需要缩放时间戳。之前确认过极端风格对比（深夜独白 vs 兴奋明快）靠 BPM 差异，但速度控制未实现。

**方案**：在 `piano_stream_seed` / `piano_stream_push` 工具加 `tempo_scale` 参数（浮点数，1.0=原速，0.5=半速，2.0=倍速）。

**实现**：
- `interpreter.py`：`render()` 在所有渲染步骤之前统一缩放 `time_ms` 和 `duration_ms`（`/= tempo_scale`），让 rubato/jitter 基于缩放后的时间工作
- `api_handler.py`：`handle_start_stream` / `handle_phrase` 从请求体读 `tempo_scale`，默认 1.0
- `controller.py`：`push_seed` / `push_phrase` 透传 `tempo_scale`
- 插件 `__init__.py`：seed/push schema 加 `tempo_scale` 字段
- 对即兴演奏和 MIDI 文件播放都适用

**personality 范围限制移除**：代码本身只有 `clamp velocity [1,127]` 和 `time_ms >= 0` 防溢出，不限制方向。文档和注释中的范围限制（如 velvet_touch_bias `-15~0`）是过时文档，已全部删除。velvet_touch_bias 传正值可加重力度（已验证）。