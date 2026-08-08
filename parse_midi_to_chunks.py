#!/usr/bin/env python3
"""
parse_midi_to_chunks.py — 确定性工具：解析MIDI → 按小节切段 → 输出JSON
不做诠释、不做渲染、不推送。纯数据提取。
输出: JSON {chunks: [...], total_ms, bpm, bars}
"""
import json, sys
sys.path.insert(0, "/mnt/piano-room")

import mido
from scheduler import NoteEvent

def parse(midi_path, chunk_bars=4):
    mid = mido.MidiFile(midi_path)
    tpb = mid.ticks_per_beat

    # 获取速度
    tempo = 500000
    for t in mid.tracks:
        for m in t:
            if m.type == "set_tempo":
                tempo = m.tempo
    bpm = 60_000_000 / tempo

    # 提取钢琴轨的原始事件
    raw = []
    tempo_map = {0: tempo}
    for track in mid.tracks:
        is_piano = False
        at = 0
        for m in track:
            at += m.time
            if m.type == "program_change" and m.program == 0:
                is_piano = True
            if m.type == "set_tempo":
                tempo_map[at] = m.tempo
        if not is_piano:
            continue
        at = 0
        for m in track:
            at += m.time
            if m.type == "note_on" and m.velocity > 0:
                raw.append({"t": "on", "n": m.note, "v": m.velocity, "tk": at})
            elif m.type == "note_off" or (m.type == "note_on" and m.velocity == 0):
                raw.append({"t": "off", "n": m.note, "tk": at})

    raw.sort(key=lambda e: e["tk"])

    # tick → ms
    def tk2ms(tk):
        ms = 0
        tks = sorted(tempo_map.items())
        cur_tk = 0
        for tk_at, t_tempo in tks:
            if tk_at > tk:
                break
            if tk_at > cur_tk:
                ms += int((t_tempo / 1_000_000) * ((tk_at - cur_tk) / tpb) * 1000)
                cur_tk = tk_at
        if cur_tk < tk:
            last_t = tempo_map[0]
            for tk_at, t_tempo in tks:
                if tk_at <= cur_tk:
                    last_t = t_tempo
            ms += int((last_t / 1_000_000) * ((tk - cur_tk) / tpb) * 1000)
        return ms

    total_tk = raw[-1]["tk"]
    total_ms = tk2ms(total_tk)
    ms_per_bar = int(60000 / bpm * 4)
    total_bars = total_ms / ms_per_bar

    # 配成 NoteEvent 对
    def pair_events(raw_events):
        active = {}
        events = []
        for r in raw_events:
            if r["t"] == "on":
                active[r["n"]] = r
            elif r["t"] == "off":
                if r["n"] in active:
                    on = active.pop(r["n"])
                    on_ms = tk2ms(on["tk"])
                    off_ms = tk2ms(r["tk"])
                    dur = max(off_ms - on_ms, 30)
                    events.append({"t": "on", "n": on["n"], "v": on["v"],
                                   "ms": on_ms, "d": dur})
                    events.append({"t": "off", "n": r["n"], "ms": off_ms})
        return events

    all_events = pair_events(raw)
    all_events.sort(key=lambda e: e["ms"])

    # 按小节切段
    chunk_ms = chunk_bars * ms_per_bar
    chunks = []
    current = []
    cur_start = 0
    cur_end = chunk_ms
    active_notes = set()

    for e in all_events:
        if e["ms"] >= cur_end and current:
            # 补跨段 note_off
            for n in sorted(active_notes):
                current.append({"t": "off", "n": n, "ms": current[-1]["ms"] + 5})
            chunks.append(current)
            carry = set(active_notes)
            current = []
            cur_start = cur_end
            cur_end += chunk_ms
            # 补跨段 note_on
            for n in sorted(carry):
                current.append({"t": "on", "n": n, "v": 60, "ms": 0, "d": chunk_ms})
        if e["t"] == "on":
            active_notes.add(e["n"])
        elif e["t"] == "off":
            active_notes.discard(e["n"])
        # 相对时间
        adj = dict(e)
        adj["ms"] = e["ms"] - cur_start
        current.append(adj)

    if current:
        chunks.append(current)

    # 输出结构
    result = {
        "bpm": round(bpm, 1),
        "total_ms": total_ms,
        "total_bars": round(total_bars, 1),
        "total_notes": len([e for e in all_events if e["t"] == "on"]),
        "chunk_bars": chunk_bars,
        "chunk_ms": chunk_ms,
        "chunks": [],
    }
    for i, c in enumerate(chunks):
        ons = [e for e in c if e["t"] == "on"]
        duration = c[-1]["ms"] if c else 0
        result["chunks"].append({
            "idx": i,
            "events": len(c),
            "note_ons": len(ons),
            "duration_ms": duration,
            "bars": f"{i*chunk_bars+1}-{min((i+1)*chunk_bars, int(total_bars))}",
            "avg_velocity": round(sum(e.get("v", 0) for e in ons) / len(ons)) if ons else 0,
        })

    print(json.dumps(result, ensure_ascii=False, indent=2))

if __name__ == "__main__":
    path = sys.argv[1] if len(sys.argv) > 1 else "/mnt/piano-room/presets/hanon_01.mid"
    bars = int(sys.argv[2]) if len(sys.argv) > 2 else 4
    parse(path, bars)
