#!/usr/bin/env python3
"""
parse_and_play.py — 解析 MIDI → 推给钢琴房播放
只保留钢琴音轨（program_change=0）
"""
import json, sys, urllib.request
sys.path.insert(0, "/mnt/piano-room")

MIDI_PATH = "/mnt/piano-room/presets/fur_elise_classical.mid"

# 1. 用 mido 直接解析，只取钢琴音轨
import mido
from scheduler import NoteEvent
from interpreter import Interpreter
from personality import Personality

mid = mido.MidiFile(MIDI_PATH)
ticks_per_beat = mid.ticks_per_beat

# 收集钢琴轨（program=0）的原始事件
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

    # 只取钢琴轨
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

# 2. tick → ms 转换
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

# 3. 配对 note_on/off → NoteEvent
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
            dur = off_ms - time_ms
            events.append(NoteEvent(type="note_on", pitch=on["pitch"],
                velocity=on["velocity"], time_ms=time_ms, duration_ms=dur))
            events.append(NoteEvent(type="note_off", pitch=r["pitch"],
                time_ms=off_ms))

events.sort(key=lambda e: e.time_ms)
print(f"NoteEvent: {len(events)}, 0→{events[-1].time_ms}ms")

# 4. 渲染 + 推送
personality = Personality()
interpreter = Interpreter()
rendered = interpreter.render(events, personality)

events_json = [{"type":e.type,"pitch":e.pitch,"velocity":e.velocity,
    "time_ms":e.time_ms,"duration_ms":e.duration_ms} for e in rendered]

payload = json.dumps({"events": events_json}).encode()
print(f"Payload: {len(payload)}B")

req = urllib.request.Request("http://127.0.0.1:8768/api/play_events",
    data=payload, headers={"Content-Type":"application/json"}, method="POST")
with urllib.request.urlopen(req, timeout=60) as resp:
    print("OK:", json.loads(resp.read()))
