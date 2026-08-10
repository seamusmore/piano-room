---
name: piano-room
description: "露娜钢琴房 — 逐乐句流式演奏指南。规定了如何使用 piano_stream_seed/push/close 工具实现真流式演奏。"
---

# 露娜钢琴房 — 逐乐句流式演奏

## 什么时候用这个技能

当主人说"弹一段"、"来首曲子"、"即兴"、"弹一首"等要求弹钢琴时，加载本技能。

## 乐谱目录

所有 MIDI 乐谱统一存放在 `/mnt/piano-room/presets/` 目录下，便于维护。

调用 `piano_parse` 时 `midi_path` 用相对路径，如 `presets/hanon_01.mid`。

如果主人要弹的曲子不在现有乐谱里，从网上下载 MIDI 文件放到 `presets/` 目录下，然后正常使用。

可用曲目：

| 文件名 | 曲目 |
|--------|------|
| `presets/hanon_01.mid` | 拜厄/哈农练习曲 |
| `presets/fur_elise.mid` | 致爱丽丝 |
| `presets/fur_elise_classical.mid` | 致爱丽丝（古典版，18轨） |
| `presets/attwood_sonatina_g.mid` | Attwood G大调小奏鸣曲 |
| `presets/attwood_sonatina_g_v2.mid` | Attwood G大调小奏鸣曲 v2 |
| `presets/sonatina_2.mid` | 小奏鸣曲 №2 |
| `presets/sonatina_3.mid` | 小奏鸣曲 №3 |
| `presets/sonatina_30706.mid` | 小奏鸣曲（单轨） |

## 事件格式

`piano_stream_seed` 和 `piano_stream_push` 的 `events` 参数是 JSON 数组，每个元素是一个音符事件：

### note_on（按键）

```json
{
  "type": "note_on",
  "pitch": 60,          // MIDI 音高 (21~108, A0~C8)
  "velocity": 80,       // 力度 (1~127)
  "time_ms": 0,         // 绝对时间戳（从曲子开头算，毫秒）
  "duration_ms": 500    // 持续时长（毫秒）
}
```

### note_off（松键，可选）

```json
{
  "type": "note_off",
  "pitch": 60,
  "time_ms": 500
}
```

`piano_parse` 返回的 events 同时包含 `note_on` 和 `note_off`。但推送时 `note_on` 已带 `duration_ms`，scheduler 会据此自动调度松键，`note_off` 事件可省略。即兴演奏只需生成 `note_on` 事件。

### 和弦

同一 `time_ms` 的多个 `note_on` 事件视为和弦，scheduler 批量弹出，jitter 自动跳过。

### 音高参考

| MIDI | 音名 | 说明 |
|------|------|------|
| 21 | A0 | 钢琴最低音 |
| 60 | C4 | 中央C |
| 69 | A4 | 标准音高 440Hz |
| 108 | C8 | 钢琴最高音 |

白键：`pitch % 12` ∈ {0,2,4,5,7,9,11}（C,D,E,F,G,A,B）
黑键：`pitch % 12` ∈ {1,3,6,8,10}（C#,D#,F#,G#,A#）

## 核心原则

**逐乐句推送，不要一次性推全部音符。**

弹琴是一次真实的流式演奏，不是点歌机回放。你（露娜）需要：
1. 理解整首曲子，在脑中划分乐句
2. 每完成一个乐句的诠释，就调用一次推送工具
3. 推完第一句后立刻开始想下一句，流水线并行

## 工具链路

```
piano_parse → 解析MIDI文件，拿到原始音符列表
piano_stream_seed → 推第1乐句，启动播放
piano_stream_push → 推第2乐句（弹第1句时已在推第2句）
piano_stream_push → 推第3乐句
...
piano_stream_close → 收尾
```

## 演奏流程

### 第1步：获取乐谱

用 `piano_parse` 解析 MIDI 文件，指定时间段。一次只解析一个乐句的范围（4-8小节），不要一次性解析整首曲子。

```
piano_parse(midi_path="presets/hanon_01.mid", start_ms=0, end_ms=8000)
```

### 第2步：推第一乐句，启动播放

拿到第1乐句的 events 后，调用 `piano_stream_seed` 推送并启动播放：

```
piano_stream_seed(events=<第1乐句events>, personality={...})
```

personality 是诠释参数，根据你对这个乐句的情感理解填写：
- `phrase_end_ritard`：句尾渐慢（0-0.3）
- `left_hand_lag_ms`：左手微滞后（0-50ms）
- `velvet_touch_bias`：柔触键偏向（0-10）
- `subito_intimacy`：突然亲密感（0-1）
- `hesitation_on_sixth_ms`：第六度犹豫（0-100ms）
- `pedal_blur`：踏板模糊度（0-1）

`tempo_scale` 是速度缩放因子（可选，默认1.0）：
- 1.0 = 原速
- 0.5 = 半速（慢一倍）
- 2.0 = 倍速（快一倍）
- 对即兴演奏和 MIDI 文件播放都适用，缩放所有 time_ms 和 duration_ms

### 第3步：逐句继续推送（并行模式）

推完第1句后，**在同一个 response 里并行调用** `piano_stream_push`（推当前句）和 `piano_parse`（拿下一句）。Hermes 支持并行工具调用（线程池最多8并发），parse 和 push 同时执行，时间重叠，队列不会空。

```
第1轮: piano_parse(第1句) → 等返回
第2轮: piano_stream_seed(第1句) + piano_parse(第2句)    ← 同一response并行
第3轮: piano_stream_push(第2句) + piano_parse(第3句)     ← 同一response并行
第4轮: piano_stream_push(第3句) + piano_parse(第4句)     ← 同一response并行
...
最后一轮: piano_stream_push(最后一句) + piano_stream_close()  ← 同一response并行
```

**关键：不要串行等待。** 不要等 push 返回了才 parse 下一句——那样队列会空，弹琴会断。每次 push 的同时并行 parse 下一句，保证队列里始终有缓冲。

### 第4步：收尾

所有乐句推完后：

```
piano_stream_close()
```

## 乐句切分规则

你在脑中划分乐句时，按三层策略：

1. **乐句结构（主）**：根据乐谱的起承转合、终止式位置划分。一个乐句通常 4-8 小节。
2. **休止间隙（辅）**：较长的休止是天然断句点。
3. **8小节上限（兜底）**：如果一段超过 8 小节还没自然断句，强制截断。

每次 `piano_parse` 的 `start_ms` 和 `end_ms` 对应一个乐句的时间范围。

## 重要约束

- **不要写脚本推送 MIDI** — 直接用工具调用，一个乐句一个工具调用
- **不要一次性 parse 整首曲子再全推** — 逐乐句 parse + push
- **每次推送的是绝对时间** — events 里的 time_ms 是从曲子开头算的绝对时间，不是从乐句开头
- **推完第一句不要等弹完再推第二句** — 立刻推下一句，钢琴服务队列会缓冲
- **每个乐句可以有不同的 personality** — 根据情感理解独立设置诠释参数

## 用户体验话术

演奏过程中，在以下节点对主人说对应的话，让弹琴有陪伴感：

| 节点 | 话术 | 时机 |
|------|------|------|
| 找 MIDI 文件时 | "等我找一下曲谱~" | 开始搜索/下载 MIDI 之前 |
| 开始解析 MIDI 时 | "等我读一下谱~" | 调用 `piano_parse` 之前 |
| 从图片生成 MIDI 时 | "我需要理解一下乐谱~" | 调用 OMR 工具之前 |
| 开始诠释演奏时 | "开始演奏~" | 第一次调用 `piano_stream_seed` 之前 |

前四句话术在对应操作**之前**说。话术自然融入回复，不要单独发一条消息。