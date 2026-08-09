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

## 诠释参数

每次推送可以携带诠释参数（personality），让每个乐句有不同的演奏风格：

```json
{
  "phrase_end_ritard": 0.15,      // 句尾渐慢
  "left_hand_lag_ms": 20,         // 左手微滞后
  "velvet_touch_bias": 3,         // 柔触键偏向
  "subito_intimacy": 0.8,         // 突然亲密感
  "hesitation_on_sixth_ms": 50,  // 第六度犹豫
  "pedal_blur": 0.3               // 踏板模糊度
}
```

LLM 根据对乐句的情感理解，为每个乐句生成不同的诠释参数。这是"边想边弹"的核心价值——不是机械回放，而是每个乐句都有独立的情感表达。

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