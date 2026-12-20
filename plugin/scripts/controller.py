"""
controller.py — HTTP 客户端（插件侧）
=====================================

职责: 调用独立钢琴房服务的 HTTP API，转发大脑的演奏指令。

接口:
  parse_section()        → 在 Hermes 本地解析 MIDI 全曲、分句和缓存
  push_seed()            → POST /api/start_stream
  push_phrase()          → POST /api/phrase
  close_stream()         → POST /api/close_stream
  pause()                → POST /api/pause
  stop()                 → POST /api/stop
  status()               → GET  /api/status
"""

import json
import os
import urllib.request
import urllib.error
from urllib.parse import urlsplit

DEFAULT_SERVER_URL = "http://127.0.0.1:8768"
DEFAULT_MUSIC_ROOT = "/mnt/piano-room"
API_BASE = DEFAULT_SERVER_URL + "/api"
PIANO_DIR = DEFAULT_MUSIC_ROOT

# 内存缓存：parse 解析后存这里，seed/push 按 phrase_index 从这里取 events
# 这样 LLM 的 push 调用只需传 phrase_index + personality，不用重写 events JSON
_last_parsed_phrases = None  # [{index, start_ms, end_ms, events: [...]}]


def configure(server_url=None, music_root=None):
    """使用 Hermes 当前插件配置。旧部署沿用原来的服务和乐谱位置。"""
    global API_BASE, PIANO_DIR
    url = (server_url or "").strip().rstrip("/") or DEFAULT_SERVER_URL
    parsed = urlsplit(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname or parsed.query or parsed.fragment:
        raise ValueError("server_url 应为 HTTP 或 HTTPS 服务地址，例如 http://127.0.0.1:8768")
    root = os.path.expanduser((music_root or "").strip() or DEFAULT_MUSIC_ROOT)
    if root != DEFAULT_MUSIC_ROOT and not os.path.isabs(root):
        raise ValueError("music_root 应为 Hermes 本机包含 presets 的绝对路径")
    API_BASE = url if url.endswith("/api") else url + "/api"
    PIANO_DIR = root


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


def parse_section(midi_path: str) -> dict:
    """
    解析 MIDI 全曲，自动断句，返回按乐句分组的 events。
    输出: {total_phrases, phrases: [{index, start_ms, end_ms, events: [...]}]}
    events 只含 note_on（带 hold_ms），不含 note_off。
    """
    import mido

    mid = mido.MidiFile(os.path.join(PIANO_DIR, midi_path))
    tpb = mid.ticks_per_beat
    tempo = 500000
    numerator = 4  # 默认 4/4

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
            if m.type == "time_signature":
                numerator = m.numerator
        if not is_piano:
            continue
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

    # 生成全曲 events（只有 note_on + hold_ms）
    # hold_ms = 手指按键时长（note_on 到 note_off 的间隔）
    # sustain_ms 不在这里算，留给 interpreter 加工 personality 时计算
    events = []
    for r in raw:
        if r["t"] == "on":
            on_ms = tk2ms(r["tk"])
            events.append({"type": "note_on", "pitch": r["n"],
                           "velocity": r["v"], "time_ms": on_ms, "hold_ms": 0})
        elif r["t"] == "off":
            off_ms = tk2ms(r["tk"])
            for e in reversed(events):
                if e["pitch"] == r["n"] and e["hold_ms"] == 0:
                    e["hold_ms"] = max(off_ms - e["time_ms"], 30)
                    break
    events.sort(key=lambda e: e["time_ms"])

    if not events:
        return {"total_phrases": 0, "phrases": []}

    total_ms = max(e["time_ms"] + e.get("hold_ms", 0) for e in events)

    # 断句：按小节边界，默认每 4 小节一句，长音优先断，兜底 8 小节
    bar_ticks = tpb * numerator
    bar_ms = tk2ms(bar_ticks)
    if bar_ms <= 0:
        bar_ms = 2000  # 兜底 2 秒/小节

    # 检测长音位置（>500ms 的音符结束时间，用于优先断句）
    long_note_ends = set()
    for e in events:
        if e.get("hold_ms", 0) > 500:
            end_ms = e["time_ms"] + e["hold_ms"]
            # 对齐到最近的小节边界
            bar_idx = round(end_ms / bar_ms)
            long_note_ends.add(bar_idx * bar_ms)

    total_bars = int(total_ms / bar_ms) + 1
    phrases = []
    bar_start = 0

    while bar_start < total_bars:
        # 默认 4 小节，兜底 8 小节
        bar_end = min(bar_start + 4, total_bars)
        if bar_end - bar_start > 8:
            bar_end = bar_start + 8

        # 长音优先：在 2~4 小节范围内找长音结束点
        for b in range(bar_start + 2, bar_end):
            bms = b * bar_ms
            if bms in long_note_ends:
                bar_end = b
                break

        start_ms = bar_start * bar_ms
        end_ms = min(bar_end * bar_ms, total_ms)
        phrase_events = [e for e in events if start_ms <= e["time_ms"] < end_ms]

        if phrase_events:
            phrases.append({
                "index": len(phrases),
                "start_ms": start_ms,
                "end_ms": end_ms,
                "events": phrase_events,
            })

        bar_start = bar_end

    # 断句后合并短句：如果某句时长 < 8000ms，继续吸收下一句直到 >= 8000ms 或没有下一句
    MIN_PHRASE_MS = 8000
    merged_phrases = []
    i = 0
    while i < len(phrases):
        cur = phrases[i]
        cur_events = list(cur["events"])
        cur_end = cur["end_ms"]
        # 不断吸收下一句直到时长 >= 8000ms 或没有下一句
        while (cur_end - cur["start_ms"]) < MIN_PHRASE_MS and i + 1 < len(phrases):
            nxt = phrases[i + 1]
            cur_events.extend(nxt["events"])
            cur_end = nxt["end_ms"]
            i += 1
        merged_phrases.append({
            "index": len(merged_phrases),
            "start_ms": cur["start_ms"],
            "end_ms": cur_end,
            "events": cur_events,
        })
        i += 1

    phrases = merged_phrases

    result = {
        "total_phrases": len(phrases),
        "phrases": phrases,
    }

    # 存内存缓存，供后续 seed/push 按 phrase_index 取 events
    global _last_parsed_phrases
    _last_parsed_phrases = phrases

    return result


def _get_phrase_events(phrase_index: int) -> list:
    """从内存缓存按 phrase_index 取 events。找不到时返回空列表。"""
    if _last_parsed_phrases is None:
        return []
    for p in _last_parsed_phrases:
        if p["index"] == phrase_index:
            return p["events"]
    return []


def push_seed(events: list = None, personality: dict = None, interpretation_map: dict = None, phrase_index: int = None, tempo_scale: float = 1.0) -> dict:
    """推第一段到手指队列（seed模式）。events用绝对时间。
    可传 events（旧模式），或传 phrase_index 从内存缓存自动取 events（新模式）。
    phrase_index 模式时自动计算 start_offset_ms（该句的 start_ms），后端据此做时间偏移，
    支持从任意位置开始弹。
    tempo_scale: 速度缩放因子（1.0=原速, 0.75=3/4速度, 0.5=半速, 2.0=倍速）。
    后端 scheduler 入队时 time_ms/hold_ms 除以 tempo_scale 实现变速。"""
    start_offset_ms = 0
    if events is None and phrase_index is not None:
        events = _get_phrase_events(phrase_index)
        # 查出该句的 start_ms 作为时间偏移
        if _last_parsed_phrases is not None:
            for p in _last_parsed_phrases:
                if p["index"] == phrase_index:
                    start_offset_ms = p["start_ms"]
                    break
    if not events:
        return {"error": "No events provided. Pass events directly or call piano_parse first."}
    payload = {
        "seed_phrase": events,
        "start_offset_ms": start_offset_ms,
        "tempo_scale": tempo_scale,
    }
    if personality:
        payload["personality_params"] = personality
    if interpretation_map:
        payload["interpretation_map"] = interpretation_map
    return _post("/start_stream", payload)


def push_phrase(events: list = None, personality: dict = None, interpretation_map: dict = None, phrase_index: int = None, tempo_scale: float = 1.0) -> dict:
    """追加一段到手指队列。events用绝对时间。
    可传 events（旧模式），或传 phrase_index 从内存缓存自动取 events（新模式）。
    tempo_scale: 速度缩放因子，与 seed 的 tempo_scale 保持一致。"""
    if events is None and phrase_index is not None:
        events = _get_phrase_events(phrase_index)
    if not events:
        return {"error": "No events provided. Pass events directly or call piano_parse first."}
    payload = {"events": events, "tempo_scale": tempo_scale}
    if personality:
        payload["personality_params"] = personality
    if interpretation_map:
        payload["interpretation_map"] = interpretation_map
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

