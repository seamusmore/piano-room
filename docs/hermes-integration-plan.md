# Hermes 集成方案 — LLM 逐乐句推送

> 适用于 Hermes 内部集成钢琴房（Linux 服务器远程部署，WebSocket 推 MIDI 事件给浏览器 Tone.js 合成）。
> 项目介绍见 [README.md](../README.md)。本文保留方案演进记录，当前插件在 Hermes 本地读谱并缓存乐句，接口见 [API 文档](api.md)。
> 完整技术方案（含独立 LLM 场景）见 [piano-stream-architecture.html](piano-stream-architecture.html)。
> Windows 桌面版钢琴房作为另一个单独应用，不在本方案范围内。

## 当前实现 · 插件 1.1.0

1. Hermes 插件调用 `piano_parse`，从本机曲库读谱、分句并在进程内缓存音符。
2. 露娜理解全曲后逐句诠释。首句使用 `piano_stream_seed`，后续乐句使用 `piano_stream_push`。插件根据 `phrase_index` 取出该句事件，连同诠释参数发往服务端。
3. 服务端排队、按时调度并通过 WebSocket 向浏览器发送事件。露娜推完最后一句后调用 `piano_stream_close`。

下文保留早期设计和实验记录，其中包括曾讨论的服务端缓存与流式回调方案。当前部署以[架构说明](architecture.md)和[插件文档](../plugin/README.md)为准。

## 早期方案的核心思路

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

## 真流式方案（2026-08-16 架构规划，未实现）

> 本节记录 2026-08-16 架构讨论结论。核心澄清：当前「逐乐句推送」实为**模拟流式**，不是真流式。

### 背景：为什么逐乐句推送是模拟流式

理想真流式 = LLM 流式输出，边生成每句 personality 边立即 push（"自己在流里分段 push"）。

Hermes 工具调用是**批量执行**——等 LLM 生成完整个 turn 的所有 tool_calls，`agent/conversation_loop.py` 才调 `_execute_tool_calls` 统一 dispatch，不存在"流式工具执行"。所以当前只能退而求其次，用"逐句调 `piano_stream_push` 工具"来模拟流式（保留了"每句实时生成"的灵魂，但每次 push 都要等一次 LLM 工具调用往返）。

### 真流式的本质：参照桌面版 TTS 的 SentenceChunker

桌面版 TTS 的真流式，核心是 `tools/tts_streaming.py` 的 `SentenceChunker`——"消费 LLM token delta 的增量切句器"：

```
LLM 流式 token delta → SentenceChunker.feed(delta) → 切出完整句 → 立即合成播放
```

钢琴照抄，同构一个 PersonalityChunker：

```
LLM 流式 token delta → PersonalityChunker.feed(delta) → 切出完整一句 → 立即 push
```

区别仅把切句边界从"句子标点"换成"JSON 对象闭合"。

### 飞书 gateway 已有流式基础设施

`gateway/run.py` 的 `_stream_delta_cb` 已是 tee 结构（`_stream_consumer` 显示 + `_stts_consumer_ref` 流式 TTS，见 #60671）。加第三路 tee 给钢琴消费者即可，**不需要桌面版、不需要换平台**。

**备选接入方式（更优，零 gateway 改动）**：官方 upstream 已内置 `on_stream_delta` / `on_stream_start` / `on_stream_end` 插件流式 hook（`agent/plugin_stream_hooks.py` 分发，`run_agent.py:_fire_stream_delta` 触发，`delta` 为归一化流式文本）。钢琴房插件 `ctx.register_hook("on_stream_delta", on_delta)` 即可消费流式 delta，喂 PersonalityChunker 切句 push，与 TTS 的 `SentenceChunker` 同构，零本地补丁、零 update 冲突。

前提：本地需 `hermes update` 到最新（2026-08-16 本地落后 upstream 1392 个 commit，该 hook 尚未合入本地）。注意 `on_stream_delta` 是 Observer（观察流式 delta、不拦截显示），personality JSON 流会照常显示给用户，需在协议/显示层另行处理「不糊脸」。

### 两种实现模式

| | 模式一（标准，首选） | 模式二（保底/退化） |
|---|---|---|
| events 在哪 | LLM 流式输出里 | parse 阶段缓存到钢琴房服务端 |
| LLM 流式输出 | 每句 events + personality | 每句 personality + phrase_index |
| 谁断句 | LLM（读谱理解乐句，输出时自然分段） | parse（确定性规则） |
| push 动作 | 消费者照单组装 | 消费者转发 index+personality，服务端从缓存取 events 组装 |
| 断流风险 | 高（events 撑大 output） | 低（output 只有 personality） |
| 选用时机 | 首选（最标准，LLM 责任最重） | 模式一断流时退化 |

两者共同点：**都走流式、都不调工具**——push 是消费者脚本内部 HTTP，不经过 Hermes 工具层，消除"多轮 LLM API 调用 + 工具调用"双重开销。

### 格式保证：协议 + 容错（替代工具 schema）

- 调工具时：参数受 JSON schema 硬约束，格式错就报错重试。
- 不调工具后：主 agent 流式输出是自由文本，格式保证换成两层：
  1. **协议（软约束）**：SKILL.md 写死输出协议（JSONL、每句一个对象、字段名固定）。
  2. **消费者容错（兜底）**：best-effort 解析，单句格式错跳过/套默认值，不影响整条流（参考 `_extract_json_object` 的 loose scan）。
- 流式场景下单句容错比"报错重试"更鲁棒——一次格式抖动只丢一句音符，不会让整个演奏停下来重来。

### 永久否决的方向（勿再提）

- **预生成**（先算完再播）：点播机，违背实时流式，首启延迟不可接受。已多次否决。
- **服务端调 LLM**：personality 不是露娜生成的，失去"露娜在弹琴"的灵魂。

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
  "pedal_extend_ms": 0,            // 延音踏板延长毫秒数 0=不踩踏板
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

### 2026-08-16：真流式方案架构规划（未实现）

经架构讨论确认：「逐乐句推送」实为**模拟流式**——Hermes 工具调用是批量执行（等整个 turn 的 tool_calls 生成完才 dispatch），不存在流式工具执行，故逐句调工具只是退而求其次。真流式的方向是参照桌面版 TTS 的 `SentenceChunker`（流式文本 + 消费者分段 push），飞书 gateway 已有流式 tee 基础设施（`_stream_delta_cb`），加第三路消费者即可，不需要桌面版。

两种实现模式：模式一（LLM 流式吐 events+personality，自己分段）、模式二（parse 断句+缓存服务端，LLM 流式吐 personality+index）。都走流式、都不调工具；格式保证从工具 schema 硬约束换成「协议 + 消费者容错」。

接入方式：官方 upstream 已内置 `on_stream_delta` 插件流式 hook（`agent/plugin_stream_hooks.py`），插件注册即消费流式 delta，无需改 gateway 源码；本地需 `hermes update` 到最新（2026-08-16 落后 1392 commit）。注意 `on_stream_delta` 是 Observer 不拦截显示，JSON 糊脸问题需另行处理。

永久否决：预生成（点播机）、服务端调 LLM（非露娜）。

详见 [真流式方案](#真流式方案2026-08-16-架构规划未实现)。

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

**personality 范围限制移除**：代码本身只有 `clamp velocity [1,127]` 和 `time_ms >= 0` 防溢出，不限制方向。文档和注释中的范围限制（如 velvet_touch_bias `-15~0`）是过时文档，已全部删除。velvet_touch_bias 传正值可加重力度（已验证）。

### 2026-08-15：双 duration 架构 + 异步渲染

#### 问题：键盘蓝灯连成一片

**现象**：演奏中键盘蓝灯越来越多，20+ 键同时亮起。用户截图反馈"有这么多手指吗"。

**根因**：概念混淆。系统只有一个 `duration_ms`（note_on→note_off 间隔 = 声音持续时长），既用于音频 release 调度，又用于高亮灭灯计时。但 `duration_ms` 是**声音持续时长**（延音时长），不是**手指按键时长**。踩踏板时手指弹 100ms，音可延 1 秒。高亮跟 duration 走 = 键亮到声音消失，11 个长持续音叠加就"连成一片"。

**用户给出的正确架构**：系统需要两个 duration：
- `hold_ms`：手指按键时长，LLM 输出，控制高亮灭灯
- `sustain_ms`：实际发声时长 = hold_ms + pedal_extend_ms，scheduler 弹出时合成，控制 triggerRelease

用户原话："duration是钢琴延音的时长，不等于手指按在上面的时长"

#### 改动

| 文件 | 改动 |
|---|---|
| `controller.py` | `duration_ms` → `hold_ms`（note_on→note_off 间隔 = 手指按键时长） |
| `personality.py` | `pedal_blur`（空壳从未使用）→ `pedal_extend_ms`（int，毫秒，默认 0） |
| `scheduler.py` NoteEvent | `duration_ms` 拆为 `hold_ms` + `sustain_ms`；`to_dict()` 输出 `"h"` 和 `"s"` |
| `scheduler.py` _event_loop | 弹出事件时调 `_render_event()`：personality.apply() + `sustain_ms = hold_ms + pedal_extend_ms` |
| `api_handler.py` | 去掉 `interpreter.render()`，原始 events + personality 直接入队 |
| `index.html` noteOn() | 接收 `holdMs` + `sustainMs`；高亮 `setTimeout(holdMs)` 灭灯；音频 `triggerRelease` 在 `sustainMs` 时刻 |

**WS 事件格式**：`{"t":"on","n":pitch,"v":velocity,"h":hold_ms,"s":sustain_ms}`

**不传 note_off**：note_off 在 MIDI 协议里是"声音停止"，前端收到会调 triggerRelease 杀音。用 hold_ms + sustain_ms 替代，不翻倍 output。

#### 异步渲染优化

push 工具原来在 HTTP 路径里调 `interpreter.render()`（personality 加工），LLM 要等渲染完才能收到响应。

改为：api_handler 只做原始 events + personality 入队（微秒级），scheduler `_event_loop` 弹出事件时才做 personality 加工 + sustain_ms 计算。push 立即返回，LLM 可以立刻去加工下一段。

```
改造前：
  LLM 调 push → HTTP 等待 → interpreter.render() → feed_phrase → 返回
  （LLM 等渲染 + HTTP 往返）

改造后：
  LLM 调 push → HTTP 等待 → feed_phrase（原始 events + personality）→ 立即返回
  （LLM 只等入队，微秒级）
  后台 scheduler 播放线程：弹出事件 → _render_event() → 推给浏览器
```

### 2026-08-15：tempo_scale + parse短句合并 + 时钟对齐统一

#### tempo_scale 速度控制

**背景**：致爱丽丝每句 1.6-3.2s，glm-5.2 push 延迟 3-4s，队列被掏空断流。0.75 倍速使每句 4.3s > 3.5s 延迟，不断流。

**实现**：全链路透传 `tempo_scale` 参数。scheduler 入队时 `time_ms/hold_ms/sustain_ms` 除以 `tempo_scale`：
- `controller.py`：`push_seed`/`push_phrase` 加 `tempo_scale` 参数，payload 透传
- `__init__.py`：schema 加 `tempo_scale`，`pedal_blur` → `pedal_extend_ms` 修正
- `api_handler.py`：`handle_start_stream`/`handle_phrase` 读 `tempo_scale`，传给 scheduler
- `scheduler.py`：`start_stream`/`feed_phrase` 接收 `tempo_scale`，入队时缩放

#### parse 短句合并

**背景**：致爱丽丝原断句 59 句每句 3.2s，合并为 ≥8s 的段后约 20 句，push 延迟 < 段时长，不断流。

**实现**：`controller.py` `parse_section()` 断句后遍历 phrases，时长 <8000ms 的句继续吸收下一句，直到 ≥8s 或没有下一句。

#### 时钟对齐统一（合并 start_offset_ms 和断流恢复）

**背景**：之前从中间弹用 `start_offset_ms`（改事件数据：`time_ms -= offset`），断流恢复用 `phrase_start` 前移（改时钟）。两者本质相同——都是对齐事件 time_ms 和调度器时钟。

**合并后**：统一用 `phrase_start` 控制时钟，事件保持原始绝对时间不变。

| 场景 | 机制 | 公式 |
|---|---|---|
| 从中间弹 | `start_stream` 传 `start_offset_ms` → `_event_loop` 启动时设 `phrase_start` | `phrase_start = now - start_offset_ms/1000` |
| 断流恢复 | 队列空后新事件到达，`wait_ms < 0` → 前移 `phrase_start` | `phrase_start = now - ev.time_ms/1000 - 0.1` |

**数学等价性**：
```
方式A（改数据）：time_ms_new = time_ms - offset, phrase_start = now
  → wait_ms = (time_ms - offset) - (now - phrase_start) = time_ms - offset

方式B（改时钟）：time_ms 不变, phrase_start = now - offset/1000
  → wait_ms = time_ms - (now - phrase_start)*1000 = time_ms - offset
```

**优势**：事件数据不被修改，调试时 `time_ms` 就是 MIDI 原始值，日志更直观。`_time_offset` 变量替换为 `_play_offset_ms`。

**改动文件**：
- `scheduler.py`：`_time_offset` → `_play_offset_ms`；`start_stream`/`feed_phrase` 不再减 offset；`_event_loop` 用 `_play_offset_ms` 初始化 `phrase_start`
- `controller.py`：`push_seed` 仍传 `start_offset_ms`（LLM 侧不变），后端用 `_play_offset_ms` 接收

### 2026-08-15：曲目库更新（命运/龙猫/哆啦A梦/圣斗士）

本次无代码改动，仅曲目库（`presets/`，git 忽略）增删 + 即兴演奏。

**删除**：
- `beethoven_symphony5_fate_liszt.mid` — 李斯特改编版命运，低音（pitch<55）仅 1.7%、高音占 64%，用户反馈"缺左手和弦，都是高音，没有磅礴气势"
- `totoro_theme.mid` — BitMidi 下载损坏，mido 解析报 `data byte must be in range 0..127`
- `totoro_path_of_wind.mid` — 内容不对，parse 后大部分 phrase 只有 pitch 39+85 两音交替，像鼓点非钢琴

**新增**（均为 Acoustic Grand Piano 独奏，BitMidi 源）：
- `totoro_sanpo.mid` — 龙猫散步 Sanpo，19 句，max 同时 6 音
- `doraemon_theme.mid` — 哆啦A梦主题曲，13 句，max 同时 3 音，低音 31.7%
- `saint_seiya.mid` — 圣斗士 SeiyaLov，8 句，max 同时 7 音，低音 34.3%

**即兴**：D 宫五声音阶古风曲（D E F# A B），6 段 90 秒，seed/push/close 即兴流程，全程左手低音铺底。

**教训**：
- BitMidi 下载后必须 mido 验证可解析 + 检查 parse 返回的 phrase 0 events 是否有旋律性多 pitch 分布（对照 SKILL 原则 #41）
- "钢琴改编"类 MIDI 入库前查 pitch 分布，低音 <5% 说明左手声部缺失（对照 SKILL 原则 #39）
