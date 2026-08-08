#!/usr/bin/env python3
"""
stream_hanon.py — 真正的流式推送演示
====================================
按技术方案：大脑分段生成诠释 → 手指队列 → 钢琴逐音演奏

流程:
  1. 解析 MIDI 为 NoteEvent[]
  2. 按 10 秒/段 切成短语
  3. 第一段 → start_stream（手指启动）
  4. 后续每段 → phrase（喂入待命缓冲区）
  5. 当前段弹完 → 待命变活跃 → 继续弹
  6. 全部弹完 → close_stream
"""
import json, sys, time, urllib.request
sys.path.insert(0, "/mnt/piano-room")

MIDI_PATH = "/mnt/piano-room/presets/hanon_01.mid"
CHUNK_DURATION_MS = 8000  # 每段 8 秒

import mido
from scheduler import NoteEvent
from interpreter import Interpreter
from personality import Personality

BASE_URL = "http://127.0.0.1:8768"

# ====== 1. 解析 MIDI ======
mid = mido.MidiFile(MIDI_PATH)
ticks_per_beat = mid.ticks_per_beat

raw_events = []
tempo_map: dict[int, int] = {0: 500000}

for track in mid.tracks:
    is_piano = False
    abs_time = 0
    for msg in track:
        abs_time += msg.time
        if msg.type == "program_change" and msg.program == 0:
            is_piano = True
        if msg.type == "set_tempo":
            tempo_map[abs_time] = msg.tempo

    if not is_piano:
        continue
    abs_time = 0
    for msg in track:
        abs_time += msg.time
        if msg.type == "note_on" and msg.velocity > 0:
            raw_events.append({"type": "note_on", "pitch": msg.note,
                "velocity": msg.velocity, "abs_tick": abs_time})
        elif msg.type == "note_off" or (msg.type == "note_on" and msg.velocity == 0):
            raw_events.append({"type": "note_off", "pitch": msg.note, "abs_tick": abs_time})

raw_events.sort(key=lambda e: e["abs_tick"])

def ticks_to_ms(target_tick):
    ms = 0
    tempo_changes = sorted(tempo_map.items())
    tick = 0
    for tc_tick, tc_tempo in tempo_changes:
        if tc_tick > target_tick:
            break
        if tc_tick < tick:
            continue
        if tc_tick > tick:
            seg = tc_tick - tick
            ms += int((tc_tempo / 1_000_000) * (seg / ticks_per_beat) * 1000)
            tick = tc_tick
    if tick < target_tick:
        last_tempo = tempo_map[0]
        for tc_tick, tc_tempo in tempo_changes:
            if tc_tick <= tick:
                last_tempo = tc_tempo
        seg = target_tick - tick
        ms += int((last_tempo / 1_000_000) * (seg / ticks_per_beat) * 1000)
    return ms

active = {}
all_events = []
for r in raw_events:
    if r["type"] == "note_on":
        active[r["pitch"]] = r
    elif r["type"] == "note_off":
        if r["pitch"] in active:
            on = active.pop(r["pitch"])
            time_ms = ticks_to_ms(on["abs_tick"])
            off_ms = ticks_to_ms(r["abs_tick"])
            dur = max(off_ms - time_ms, 30)
            all_events.append(NoteEvent(type="note_on", pitch=on["pitch"],
                velocity=on["velocity"], time_ms=time_ms, duration_ms=dur))
            all_events.append(NoteEvent(type="note_off", pitch=r["pitch"],
                time_ms=off_ms))

all_events.sort(key=lambda e: e.time_ms)
total_ms = all_events[-1].time_ms
print(f"✅ 解析完成: {len(all_events)} 个事件, 总时长 {total_ms}ms (~{total_ms//1000}s)")

# ====== 2. 露娜人设 + 诠释渲染 ======
personality = Personality(
    phrase_end_ritard=0.04,
    left_hand_lag_ms=12,
    velvet_touch_bias=-5,
    subito_intimacy=0.20,
    hesitation_on_sixth_ms=40,
    pedal_blur=0.35,
)
interpreter = Interpreter()
all_rendered = interpreter.render(all_events, personality)

# ====== 3. 按时间切片（安全处理跨段长音） ======
def slice_into_chunks(events, chunk_ms):
    """
    把事件按时间切成 chunks。
    问题：note_on 在 chunk A，note_off 在 chunk B → 左手音"死了"
    修复：跨段时追踪活跃的 pitch，在段尾补 note_off，段首补 note_on
    """
    chunks = []
    current = []
    chunk_start = 0
    chunk_end = chunk_ms
    active_pitches: set[int] = set()  # 当前段内还"按着"的音

    # 先按原始时间排序
    sorted_events = sorted(events, key=lambda e: e.time_ms)

    def finalize_chunk():
        nonlocal current, chunk_start, chunk_end, active_pitches
        # 为还在按着的音补 note_off
        chunk_duration = current[-1].time_ms if current else 0
        for p in sorted(active_pitches):
            current.append(NoteEvent(
                type="note_off", pitch=p,
                time_ms=chunk_duration + 5,  # 比最后一个事件略晚
            ))
        chunks.append(current)
        current = []
        chunk_start = chunk_end
        chunk_end += chunk_ms
        # 这些活跃音要在下一段开头重新按
        carry_over = set(active_pitches)
        active_pitches.clear()
        return carry_over

    carry_pitches: set[int] = set()
    for e in sorted_events:
        if e.time_ms >= chunk_end and current:
            carry_pitches = finalize_chunk()
            # 在下一段开头插入 note_on（继承跨段长音）
            for p in sorted(carry_pitches):
                current.append(NoteEvent(
                    type="note_on", pitch=p,
                    velocity=60,  # 柔和力度，避免突兀
                    time_ms=0,
                    duration_ms=chunk_end - chunk_start,
                ))

        # 追踪活跃音
        if e.type == "note_on":
            active_pitches.add(e.pitch)
        elif e.type == "note_off":
            active_pitches.discard(e.pitch)

        # 调整事件相对时间
        adjusted = NoteEvent(
            type=e.type, pitch=e.pitch, velocity=e.velocity,
            time_ms=e.time_ms - chunk_start,
            duration_ms=e.duration_ms,
            meta=e.meta.copy() if hasattr(e, 'meta') and e.meta else {},
        )
        current.append(adjusted)

    if current:
        # 收尾段不需要补 note_off（close_stream 会发 end）
        chunks.append(current)

    return chunks

chunks = slice_into_chunks(all_rendered, CHUNK_DURATION_MS)
print(f"📦 切成 {len(chunks)} 段, 每段 ~{CHUNK_DURATION_MS//1000}s")

for i, chunk in enumerate(chunks):
    real_start = chunk[0].time_ms if i == 0 else all_rendered[
        next(j for j, e in enumerate(all_rendered) if e.time_ms >= i * CHUNK_DURATION_MS)
    ].time_ms if any(e.time_ms >= i * CHUNK_DURATION_MS for e in all_rendered) else 0
    real_end = chunk[-1].time_ms
    print(f"  chunk[{i}]: {len(chunk)} 个事件, 相对时长 ~{chunk[-1].time_ms}ms")

def post_json(path, data, timeout=30):
    """POST JSON 到钢琴房 API"""
    payload = json.dumps(data).encode()
    req = urllib.request.Request(f"{BASE_URL}{path}",
        data=payload, headers={"Content-Type": "application/json"},
        method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read())

def events_to_json(events):
    return [{"type": e.type, "pitch": e.pitch, "velocity": e.velocity,
             "time_ms": e.time_ms, "duration_ms": e.duration_ms} for e in events]

# ====== 4. 流式推送 ======
print(f"\n🎹 === 开始流式推送 ===")

# 4a. 第一段 → start_stream（启动手指）
seed_events_json = events_to_json(chunks[0])
print(f"\n▶ 推送 seed chunk[0]: {len(chunks[0])} 个事件")
resp = post_json("/api/start_stream", {
    "seed_phrase": seed_events_json,
    "personality_params": personality.to_dict(),
})
print(f"  → {resp}")
session_id = resp.get("session_id", "")
print(f"  ✨ 大脑启动, 手指开始弹奏 chunk[0]...")

# 4b. 后续段落 → phrase
for i in range(1, len(chunks)):
    chunk_events = chunks[i]
    chunk_duration = chunk_events[-1].time_ms
    
    # 等上一段的待命缓冲区开始弹奏（约 chunk 时长的一半）
    # 实际中大脑是离线生成，这里模拟延迟
    wait_ms = CHUNK_DURATION_MS // 2
    print(f"\n⏳ 大脑思考中... 等待 {wait_ms//1000}.{wait_ms%1000:03d}s "
          f"（此时手指正在弹 chunk[{i-1}]）")
    time.sleep(wait_ms / 1000)
    
    print(f"▶ 推送 phrase chunk[{i}]: {len(chunk_events)} 个事件")
    resp = post_json("/api/phrase", {
        "events": events_to_json(chunk_events),
    })
    print(f"  → {resp} (队列深度: {resp.get('queue_depth', '?')})")
    print(f"  ✨ 大脑生成完成, 塞入待命缓冲区")

# 4c. 最后一段的余韵
total_chunks_time = len(chunks) * CHUNK_DURATION_MS
remaining = total_ms - total_chunks_time
if remaining > 0:
    wait = remaining // 1000 + 1
    print(f"\n⏳ 等尾巴弹完 (~{wait}s)...")
    time.sleep(wait)

# 4d. 收尾
print(f"\n🛑 关闭流...")
resp = post_json("/api/close_stream", {})
print(f"  → {resp}")
print(f"\n🎉 === 流式推送完成! ===")
print(f"   共计 {len(chunks)} 段, {len(all_rendered)} 个音符事件")
print(f"   大脑=露娜(生成), 手指=调度器(弹奏), 钢琴=Tone.js(发声)")
