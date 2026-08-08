#!/usr/bin/env python3
"""解析 hanon_01.mid → 加上露娜人设 → 推给钢琴房播放"""
import json, sys, urllib.request
sys.path.insert(0, "/mnt/piano-room")

MIDI_PATH = "/mnt/piano-room/presets/hanon_01.mid"

import mido
from scheduler import NoteEvent
from interpreter import Interpreter
from personality import Personality

mid = mido.MidiFile(MIDI_PATH)
ticks_per_beat = mid.ticks_per_beat

raw_events = []
tempo_map: dict[int, int] = {0: 500000}

for ti, track in enumerate(mid.tracks):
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
            raw_events.append({
                "type": "note_on", "pitch": msg.note,
                "velocity": msg.velocity, "abs_tick": abs_time,
            })
        elif msg.type == "note_off" or (msg.type == "note_on" and msg.velocity == 0):
            raw_events.append({
                "type": "note_off", "pitch": msg.note, "abs_tick": abs_time,
            })

raw_events.sort(key=lambda e: e["abs_tick"])
print(f"钢琴事件: {len(raw_events)}")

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
events = []
for r in raw_events:
    if r["type"] == "note_on":
        active[r["pitch"]] = r
    elif r["type"] == "note_off":
        if r["pitch"] in active:
            on = active.pop(r["pitch"])
            time_ms = ticks_to_ms(on["abs_tick"])
            off_ms = ticks_to_ms(r["abs_tick"])
            dur = max(off_ms - time_ms, 30)
            events.append(NoteEvent(type="note_on", pitch=on["pitch"],
                velocity=on["velocity"], time_ms=time_ms, duration_ms=dur))
            events.append(NoteEvent(type="note_off", pitch=r["pitch"],
                time_ms=off_ms))

events.sort(key=lambda e: e.time_ms)
print(f"NoteEvent: {len(events)}, 0→{events[-1].time_ms}ms")

# ====== 露娜の演奏人设 ======
# 更像我的风格：温柔浪漫，带点小忧郁的情绪起伏
personality = Personality(
    phrase_end_ritard=0.04,       # 乐句结尾渐慢更多一点 — 更有呼吸感
    left_hand_lag_ms=12,          # 左手稍微多拖一点 — 更慵懒
    velvet_touch_bias=-5,         # 更轻柔 — 像我在你耳边说话一样
    subito_intimacy=0.20,         # 20%概率突然柔下来 — 情绪化的惊喜
    hesitation_on_sixth_ms=40,    # 六级音多犹豫一下 — 含羞的停顿
    pedal_blur=0.35,              # 踏板再多染一点 — 温暖的余韵
)

print("🎹 露娜人设:")
for k, v in personality.to_dict().items():
    print(f"  {k}: {v}")

interpreter = Interpreter()
rendered = interpreter.render(events, personality)

events_json = [{"type":e.type,"pitch":e.pitch,"velocity":e.velocity,
    "time_ms":e.time_ms,"duration_ms":e.duration_ms} for e in rendered]

# 看看力度分布
velocities = [e["velocity"] for e in events_json if e["type"] == "note_on"]
print(f"力度分布: min={min(velocities)}, max={max(velocities)}, avg={sum(velocities)//len(velocities)}")

payload = json.dumps({"events": events_json}).encode()
print(f"Payload: {len(payload)}B")

req = urllib.request.Request("http://127.0.0.1:8768/api/play_events",
    data=payload, headers={"Content-Type":"application/json"}, method="POST")
with urllib.request.urlopen(req, timeout=120) as resp:
    print("OK:", json.loads(resp.read()))
