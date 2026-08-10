"""
controller.py — HTTP 客户端（插件侧）
=====================================

职责: 调用独立钢琴房服务的 HTTP API，转发大脑的演奏指令。

接口:
  parse_section()        → 解析MIDI一段，返回原始音符
  push_seed()            → POST /api/start_stream
  push_phrase()          → POST /api/phrase
  close_stream()         → POST /api/close_stream
  pause()                → POST /api/pause
  stop()                 → POST /api/stop
  status()               → GET  /api/status
"""

import json
import urllib.request
import urllib.error
import os

API_BASE = "http://127.0.0.1:8768/api"
PIANO_DIR = "/mnt/piano-room"


def _post(path: str, data: dict = None) -> dict:
    url = f"{API_BASE}{path}"
    try:
        body = json.dumps(data or {}).encode()
        req = urllib.request.Request(
            url, data=body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.loads(resp.read())
    except urllib.error.HTTPError as e:
        return {"error": f"HTTP {e.code}: {e.read().decode()}"}
    except urllib.error.URLError as e:
        return {"error": str(e)}


def _get(path: str) -> dict:
    url = f"{API_BASE}{path}"
    try:
        with urllib.request.urlopen(url, timeout=5) as resp:
            return json.loads(resp.read())
    except urllib.error.URLError as e:
        return {"error": str(e)}


def parse_section(midi_path: str, start_ms: int, end_ms: int) -> dict:
    """
    解析 MIDI 的指定时间段，返回原始音符列表。
    输出: {note_ons, total_events, section_duration_ms, events: [...]}
    events 中的 time_ms 是绝对时间（0~60000），可用于直接推入手指队列。
    """
    import sys
    sys.path.insert(0, PIANO_DIR)
    import mido

    mid = mido.MidiFile(os.path.join(PIANO_DIR, midi_path))
    tpb = mid.ticks_per_beat
    tempo = 500000
    for t in mid.tracks:
        for m in t:
            if m.type == "set_tempo":
                tempo = m.tempo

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
        # 每个 track 独立配对 note_on/note_off，避免跨 track 串音
        at = 0
        track_active = {}
        track_events = []
        for m in track:
            at += m.time
            if m.type == "note_on" and m.velocity > 0:
                track_active[m.note] = {"n": m.note, "v": m.velocity, "tk": at}
            elif m.type == "note_off" or (m.type == "note_on" and m.velocity == 0):
                if m.note in track_active:
                    on = track_active.pop(m.note)
                    track_events.append({"t": "on", "n": on["n"], "v": on["v"], "tk": on["tk"]})
                    track_events.append({"t": "off", "n": m.note, "tk": at})
        raw.extend(track_events)
    raw.sort(key=lambda e: e["tk"])

    def tk2ms(tk):
        ms = 0
        tks = sorted(tempo_map.items())
        cur = 0
        for tk_at, t_tempo in tks:
            if tk_at > tk:
                break
            if tk_at > cur:
                ms += int((t_tempo / 1_000_000) * ((tk_at - cur) / tpb) * 1000)
                cur = tk_at
        if cur < tk:
            lt = tempo_map[0]
            for tk_at, t_tempo in tks:
                if tk_at <= cur:
                    lt = t_tempo
            ms += int((lt / 1_000_000) * ((tk - cur) / tpb) * 1000)
        return ms

    events = []
    for r in raw:
        if r["t"] == "on":
            on_ms = tk2ms(r["tk"])
            events.append({"type": "note_on", "pitch": r["n"],
                           "velocity": r["v"], "time_ms": on_ms, "duration_ms": 0})
        elif r["t"] == "off":
            off_ms = tk2ms(r["tk"])
            # 找到最近的同音高 on 事件，补上 duration
            for e in reversed(events):
                if e["pitch"] == r["n"] and e["duration_ms"] == 0:
                    e["duration_ms"] = max(off_ms - e["time_ms"], 30)
                    break
            events.append({"type": "note_off", "pitch": r["n"], "time_ms": off_ms})
    events.sort(key=lambda e: e["time_ms"])

    section = [e for e in events if start_ms <= e["time_ms"] < end_ms]
    return {
        "section_start_ms": start_ms,
        "section_end_ms": end_ms,
        "section_duration_ms": end_ms - start_ms,
        "note_ons": len([e for e in section if e["type"] == "note_on"]),
        "total_events": len(section),
        "events": section,
    }


def push_seed(events: list, personality: dict = None, interpretation_map: dict = None, tempo_scale: float = None) -> dict:
    """推第一段到手指队列（seed模式）。events用绝对时间。"""
    payload = {
        "seed_phrase": events,
    }
    if personality:
        payload["personality_params"] = personality
    if interpretation_map:
        payload["interpretation_map"] = interpretation_map
    if tempo_scale is not None:
        payload["tempo_scale"] = tempo_scale
    return _post("/start_stream", payload)


def push_phrase(events: list, personality: dict = None, interpretation_map: dict = None, tempo_scale: float = None) -> dict:
    """追加一段到手指队列。events用绝对时间。"""
    payload = {"events": events}
    if personality:
        payload["personality_params"] = personality
    if interpretation_map:
        payload["interpretation_map"] = interpretation_map
    if tempo_scale is not None:
        payload["tempo_scale"] = tempo_scale
    return _post("/phrase", payload)


def close_stream() -> dict:
    """收尾关闭流。"""
    return _post("/close_stream")


def pause() -> dict:
    return _post("/pause")


def stop() -> dict:
    return _post("/stop")


def status() -> dict:
    return _get("/status")

