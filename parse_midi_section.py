#!/usr/bin/env python3
"""
工具1: parse_midi_section.py — 从MIDI提取一段原始音符
用法: ./venv/bin/python3 parse_midi_section.py <midi_path> <start_ms> <end_ms>
输出: JSON {events: [{type, pitch, velocity, time_ms, duration_ms}, ...], total_in_section}
"""
import json, sys
sys.path.insert(0, "/mnt/piano-room")
import mido

MIDI_PATH = sys.argv[1]
start_ms = int(sys.argv[2])
end_ms = int(sys.argv[3])

mid = mido.MidiFile(MIDI_PATH)
tpb = mid.ticks_per_beat
tempo = 500000
for t in mid.tracks:
    for m in t:
        if m.type == "set_tempo": tempo = m.tempo

raw = []; tempo_map = {0: tempo}
for track in mid.tracks:
    is_piano = False; at = 0
    for m in track:
        at += m.time
        if m.type == "program_change" and m.program == 0: is_piano = True
        if m.type == "set_tempo": tempo_map[at] = m.tempo
    if not is_piano: continue
    at = 0
    for m in track:
        at += m.time
        if m.type == "note_on" and m.velocity > 0: raw.append({"t":"on","n":m.note,"v":m.velocity,"tk":at})
        elif m.type == "note_off" or (m.type == "note_on" and m.velocity == 0): raw.append({"t":"off","n":m.note,"tk":at})
raw.sort(key=lambda e: e["tk"])

def tk2ms(tk):
    ms = 0; tks = sorted(tempo_map.items()); cur = 0
    for tk_at, t_tempo in tks:
        if tk_at > tk: break
        if tk_at > cur: ms += int((t_tempo/1_000_000)*((tk_at-cur)/tpb)*1000); cur = tk_at
    if cur < tk:
        lt = tempo_map[0]
        for tk_at, t_tempo in tks:
            if tk_at <= cur: lt = t_tempo
        ms += int((lt/1_000_000)*((tk-cur)/tpb)*1000)
    return ms

active = {}; events = []
for r in raw:
    if r["t"] == "on": active[r["n"]] = r
    elif r["t"] == "off" and r["n"] in active:
        on = active.pop(r["n"]); on_ms = tk2ms(on["tk"]); off_ms = tk2ms(r["tk"])
        dur = max(off_ms - on_ms, 30)
        events.append({"type":"note_on","pitch":on["n"],"velocity":on["v"],"time_ms":on_ms,"duration_ms":dur})
        events.append({"type":"note_off","pitch":r["n"],"time_ms":off_ms})
events.sort(key=lambda e: e["time_ms"])

# 截取时间段内的（保持绝对时间）
section = [e for e in events if start_ms <= e["time_ms"] < end_ms]
# 转成适合序列化
out = []
for e in section:
    d = {"type": e["type"], "pitch": e["pitch"], "time_ms": e["time_ms"]}
    if e["type"] == "note_on":
        d["velocity"] = e["velocity"]
        d["duration_ms"] = e["duration_ms"]
    out.append(d)

info = {
    "section_start_ms": start_ms,
    "section_end_ms": end_ms,
    "section_duration_ms": end_ms - start_ms,
    "note_ons": len([e for e in out if e["type"]=="note_on"]),
    "total_events": len(out),
    "events": out,
}
print(json.dumps(info, ensure_ascii=False))
