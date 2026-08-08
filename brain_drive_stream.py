#!/usr/bin/env python3
"""
大脑驱动 vs 脚本驱动：区别在哪？

脚本驱动：脚本自己决定诠释参数、自己切段、自己推。
大脑驱动：大脑（我）根据对音乐的理解，**决定**每段的诠释参数，
           然后让工具去执行。
           这里的每段参数是我写的——不是算法算出来的。

哈农第1号，5段 × 不同诠释：
  段0 bars 1-3:  温柔进入   pp→mp
  段1 bars 4-6:  推上去     mp→mf  
  段2 bars 7-9:  高点展开   mf→f w/ dramatic contrast
  段3 bars 10-12: 收回来     mf→mp
  段4 bars 13-15: 渐慢收尾   p→pp ritardando
"""

import json, sys, urllib.request
sys.path.insert(0, "/mnt/piano-room")

import mido
from scheduler import NoteEvent
from interpreter import Interpreter
from personality import Personality

MIDI_PATH = "/mnt/piano-room/presets/hanon_01.mid"
BASE_URL = "http://127.0.0.1:8768"

# ====== 1. 解析 MIDI 原始事件 ======
mid = mido.MidiFile(MIDI_PATH)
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
    at = 0
    for m in track:
        at += m.time
        if m.type == "note_on" and m.velocity > 0:
            raw.append({"t": "on", "n": m.note, "v": m.velocity, "tk": at})
        elif m.type == "note_off" or (m.type == "note_on" and m.velocity == 0):
            raw.append({"t": "off", "n": m.note, "tk": at})
raw.sort(key=lambda e: e["tk"])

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

# 配对
active = {}
all_events = []
for r in raw:
    if r["t"] == "on":
        active[r["n"]] = r
    elif r["t"] == "off":
        if r["n"] in active:
            on = active.pop(r["n"])
            on_ms = tk2ms(on["tk"])
            off_ms = tk2ms(r["tk"])
            dur = max(off_ms - on_ms, 30)
            all_events.append(NoteEvent(type="note_on", pitch=on["n"],
                velocity=on["v"], time_ms=on_ms, duration_ms=dur))
            all_events.append(NoteEvent(type="note_off", pitch=r["n"],
                time_ms=off_ms))
all_events.sort(key=lambda e: e.time_ms)
total_ms = all_events[-1].time_ms

# ====== 大脑决定分段点（绝对时间ms） ======
# 15个小节 ÷ 5段 = 3小节/段 = 12000ms/段
CHUNK_MS = 12000
chunk_boundaries = list(range(0, total_ms + CHUNK_MS, CHUNK_MS))

# ====== 大脑决定每段的诠释 ======
# 这里每个Personality参数是我（LLM）根据音乐理解写的
BRAIN_PERSONAS = [
    # 段[0] bars 1-3 — 温柔进入
    #   C大调上行引入，轻手起，不要用力
    Personality(
        phrase_end_ritard=0.02,    # 略渐慢，像在呼吸
        left_hand_lag_ms=8,        # 左手轻拖
        velvet_touch_bias=-6,      # 明显偏柔
        subito_intimacy=0.10,      # 偶尔轻轻一下
        hesitation_on_sixth_ms=20,
        pedal_blur=0.25,           # 干净一点的声音
    ),
    # 段[1] bars 4-6 — 推上去
    #   上行继续，积蓄能量
    Personality(
        phrase_end_ritard=0.03,
        left_hand_lag_ms=10,
        velvet_touch_bias=-3,      # 没那么柔了
        subito_intimacy=0.12,
        hesitation_on_sixth_ms=25,
        pedal_blur=0.30,
    ),
    # 段[2] bars 7-9 — 高点展开
    #   最高音区，全曲高潮。放开声音，但留对比
    Personality(
        phrase_end_ritard=0.04,
        left_hand_lag_ms=12,
        velvet_touch_bias=-1,      # 近乎原始力度
        subito_intimacy=0.20,      # 但突然柔下来制造对比感
        hesitation_on_sixth_ms=30,
        pedal_blur=0.35,           # 踏板饱满
    ),
    # 段[3] bars 10-12 — 收回来
    #   往下走了，温柔回去
    Personality(
        phrase_end_ritard=0.04,
        left_hand_lag_ms=12,
        velvet_touch_bias=-4,      # 柔回去
        subito_intimacy=0.22,
        hesitation_on_sixth_ms=35,
        pedal_blur=0.30,
    ),
    # 段[4] bars 13-15 — 渐慢收尾
    #   结尾下行回中音C，渐慢消散
    Personality(
        phrase_end_ritard=0.06,    # 明显渐慢
        left_hand_lag_ms=15,
        velvet_touch_bias=-7,      # 最轻柔
        subito_intimacy=0.25,
        hesitation_on_sixth_ms=45,
        pedal_blur=0.40,           # 踏板染开散去
    ),
]

interpreter_obj = Interpreter()

def post_json(path, data):
    payload = json.dumps(data).encode()
    req = urllib.request.Request(f"{BASE_URL}{path}",
        data=payload, headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read())

NAMES = ["温柔的进入", "推上去", "高点展开", "收回来", "渐慢收尾"]

for i in range(len(chunk_boundaries) - 1):
    start_ms = chunk_boundaries[i]
    end_ms = chunk_boundaries[i + 1]

    # 取该时间段的原始事件（保持绝对时间）
    chunk = [e for e in all_events if start_ms <= e.time_ms < end_ms]
    if not chunk:
        continue

    persona = BRAIN_PERSONAS[i]
    rendered = interpreter_obj.render(chunk, persona)

    events_json = [{"type": e.type, "pitch": e.pitch, "velocity": e.velocity,
                    "time_ms": e.time_ms, "duration_ms": e.duration_ms} for e in rendered]

    ons = [e for e in events_json if e["type"] == "note_on"]
    vels = [e["velocity"] for e in ons]
    dur = chunk[-1].time_ms - chunk[0].time_ms

    print(f"🧠 段[{i}] {NAMES[i]}  |  {len(ons)}音  {dur}ms  "
          f"vel[{min(vels)}-{max(vels)}]  "
          f"lag={persona.left_hand_lag_ms}ms  "
          f"柔={persona.velvet_touch_bias}  "
          f"踏板={persona.pedal_blur*100:.0f}%")

    if i == 0:
        resp = post_json("/api/start_stream", {
            "seed_phrase": events_json,
            "personality_params": persona.to_dict(),
        })
        print(f"  → start_stream ✓ sid={resp.get('session_id','?')[:8]}...")
    else:
        # 注意：这里喂的是绝对时间，手指的队列统一按 phrase_start 计算
        resp = post_json("/api/phrase", {"events": events_json})
        print(f"  → phrase ✓ depth={resp.get('queue_depth','?')}")

# 收尾
print(f"🧠 close_stream", end="")
resp = post_json("/api/close_stream", {})
print(f"  ✓ {resp}")

print()
print(f"🎉 === 完成 ===")
print(f"手指队列：大脑推了 {len(chunk_boundaries)-1} 段, 共 {len(all_events)} 个事件")
print(f"手指逻辑：有音符就弹，没音符就休息。不管段不段的。")
