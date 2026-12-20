# 露娜钢琴房的演奏流程

露娜在 Hermes 中读谱、理解全曲并逐句决定诠释方式。调度器负责手指动作，浏览器里的钢琴负责发声。前一句在执行时，露娜可以继续构思下一句。

```text
Hermes · plugin/
  piano_parse → 本地解析、分句、缓存音符
  露娜逐句决定 phrase_index、personality 和 tempo_scale
  piano_stream_seed → piano_stream_push … → piano_stream_close
                           │ 每次发送一段实际事件及参数
                           ▼
钢琴房 · server/
  API → Scheduler 队列 → 按时间弹出并应用诠释 → WebSocket
                                                │
                                                ▼
浏览器 · templates/index.html
  Tone.Sampler 发声，键盘按手指动作高亮
```

## 乐谱与缓存

- 曲库位于 Hermes 的 `music_root/presets/`。MIDI 文件可以来自本地乐谱或独立识谱工具的输出。
- 插件通过 `mido` 读取文件，按小节和长音分句，把较短的片段合并到至少 8 秒，尾段可更短。全曲事件缓存在插件进程中。
- 露娜按句调用工具。工具依据索引取回原始事件，服务端收到的是这一句的音符和诠释参数。各句可以独立诠释。
- 曲库与采样分开管理。服务端只需要浏览器用的钢琴采样，MIDI 文件保留在 Hermes 所在机器。

### 图片乐谱

现有部署使用独立的 Python 虚拟环境运行光学识谱工具。图片谱先经 homr 或 oemer 转为 MusicXML，再由 music21 或 mido 处理成曲库中的 MIDI 文件。识谱工具独立安装。原有部署的曲目和调试记录见[集成记录](hermes-integration-plan.md)。

## 调度和发声

调度器先将收到的乐句排队，弹出事件时应用诠释参数。队列缓冲让读谱和弹奏可以同时进行。结束推送后，调度器会执行完剩余事件。

| 时长 | 来源 | 用途 |
| --- | --- | --- |
| `hold_ms` | 插件从按下到松开的间隔计算 | 控制按键高亮时长 |
| `sustain_ms` | 调度器根据按键时长与 `pedal_extend_ms` 计算 | 决定浏览器何时触发释放，采样随后自然衰减 |

## 进一步阅读

[当前 API](api.md) · [Hermes 集成方案与演进记录](hermes-integration-plan.md) · [流式架构探索](piano-stream-architecture.html)
