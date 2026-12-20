---
name: piano-room
description: "露娜钢琴房 — 逐乐句流式演奏指南。规定了如何使用 piano_stream_seed/push/close 工具实现真流式演奏。"
---

# 露娜钢琴房 — 逐乐句流式演奏

## 什么时候用这个技能

当主人说"弹一段"、"来首曲子"、"即兴"、"弹一首"等要求弹钢琴时，加载本技能。

## 乐谱目录

乐谱放在 Hermes 本机的 `music_root/presets/`，默认目录为 `/mnt/piano-room/presets/`。以当前插件设置和本地实际文件为准。

调用 `piano_parse` 时 `midi_path` 用相对路径，如 `presets/hanon_01.mid`。

曲库缺谱时，沿用找谱流程，将取得的可用 MIDI 文件保存到 Hermes 本机的 `presets/`，再调用 `piano_parse`。

以下是已有部署的曲库示例，安装插件时曲库由用户单独提供。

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
  "pitch": 60,
  "velocity": 80,
  "time_ms": 0,
  "hold_ms": 500
}
```

插件将 MIDI 的按下和松开合并成一个 `note_on` 事件，`hold_ms` 表示按键时长。调度器会根据踏板参数计算实际发声时长。乐谱演奏时使用缓存索引，插件负责组装事件。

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

露娜负责读谱和逐句诠释，钢琴房负责执行。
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

### 第1步：解析全曲

用 `piano_parse` 在 Hermes 本机解析 MIDI 全曲。插件自动断句，将 events 缓存在当前进程，返回全曲结构供露娜理解。切换曲目或重启插件后，先重新读谱再使用乐句索引。

```
piano_parse(midi_path="presets/hanon_01.mid")
```

### 第2步：推第一乐句，启动播放

为第0句生成 personality，用 phrase_index 模式推送（不传 events，工具从内存缓存取）：

```
piano_stream_seed(phrase_index=0, personality={...})
```

personality 是诠释参数，根据你对这个乐句的情感理解填写：
- `phrase_end_ritard`：句尾渐慢（0-0.3）
- `left_hand_lag_ms`：左手微滞后（0-50ms）
- `velvet_touch_bias`：力度偏移，负值偏柔，正值加重
- `subito_intimacy`：突然亲密感（0-1）
- `hesitation_on_sixth_ms`：第六度犹豫（0-100ms）
- `pedal_extend_ms`：踏板延音时长（毫秒）

### 第3步：逐句继续推送

推完第一句后，立即构思并推送下一句。**乐谱演奏按 `phrase_index` 选择乐句，通过 `personality` 表达诠释。** 需要变速时，首句和后续句使用相同的 `tempo_scale`，默认值为 1.0。

```
第1轮: piano_parse(midi_path) → 拿到全曲结构，events 缓存到内存
第2轮: piano_stream_seed(phrase_index=0, personality={...})
第3轮: piano_stream_push(phrase_index=1, personality={...})
第4轮: piano_stream_push(phrase_index=2, personality={...})
...
最后一轮: piano_stream_push(phrase_index=N, personality={...}) + piano_stream_close()
```

**按乐句顺序推送。** 服务端会缓冲已收到的乐句，前一句播放期间即可继续诠释和推送。

### 第4步：收尾

所有乐句推完后：

```
piano_stream_close()
```

## 乐句切分规则

插件按小节和长音位置初步断句，默认每四小节一段。短段会向后合并到至少 8 秒，尾段可以更短。以返回的 `phrases` 中每一项的 `index`、`start_ms` 和 `end_ms` 为准。

露娜结合全曲的起承转合、休止和终止式理解乐句，逐段诠释。按缓存中的实际索引推送，首句从 0 开始，末句索引为 `total_phrases - 1`。

## 重要约束

- **不要写脚本推送 MIDI** — 直接用工具调用，一个乐句一个工具调用
- **乐谱演奏只传 phrase_index，不传 events** — events 由 parse 存内存，push 工具自己取。只有即兴演奏才传 events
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
