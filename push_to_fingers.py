#!/usr/bin/env python3
"""
push_to_fingers.py — 诠释并推入手指队列

用法:
  # 第一次推送（seed模式）：
  ./venv/bin/python3 parse_midi_section.py <midi> <start> <end> |
    ./venv/bin/python3 push_to_fingers.py seed \
      --ritard 0.02 --lag 8 --velvet -6 --subito 0.10 --hesitate 20 --pedal 0.25

  # 后续追加（phrase模式）：
  ./venv/bin/python3 parse_midi_section.py <midi> <start> <end> |
    ./venv/bin/python3 push_to_fingers.py phrase \
      --ritard 0.03 --lag 10 --velvet -3 --subito 0.12 --hesitate 25 --pedal 0.30

  参数:
    --ritard   FLOAT  乐句结尾渐慢比例 (0.0~0.05, 默认0.03)
    --lag      INT    左手滞后毫秒数 (5~20, 默认10)
    --velvet   INT    力度偏柔偏移 (-15~0, 默认-3)
    --subito   FLOAT  突然柔和概率 (0.0~0.3, 默认0.15)
    --hesitate INT    六级音犹豫 (0~50, 默认30)
    --pedal    FLOAT  踏板模糊 (0.0~0.5, 默认0.3)

  注意: 所有时间保持绝对ms，不调整相对时间。
        手指队列统一按时间轴处理。
"""
import json, sys, argparse
sys.path.insert(0, "/mnt/piano-room")
from scheduler import NoteEvent
from interpreter import Interpreter
from personality import Personality
import urllib.request

BASE_URL = "http://127.0.0.1:8768"

# 解析参数
parser = argparse.ArgumentParser()
parser.add_argument("mode", choices=["seed", "phrase"], help="seed=首次, phrase=追加")
parser.add_argument("--ritard", type=float, default=0.03)
parser.add_argument("--lag", type=int, default=10)
parser.add_argument("--velvet", type=int, default=-3)
parser.add_argument("--subito", type=float, default=0.15)
parser.add_argument("--hesitate", type=int, default=30)
parser.add_argument("--pedal", type=float, default=0.3)
args = parser.parse_args()

# 从 stdin 读取 events JSON
if sys.stdin.isatty():
    print("错误: 请通过管道传入 events JSON", file=sys.stderr)
    sys.exit(1)

body = json.loads(sys.stdin.read())
raw_events = body.get("events", body)

# 构建 Personality
persona = Personality(
    phrase_end_ritard=args.ritard,
    left_hand_lag_ms=args.lag,
    velvet_touch_bias=args.velvet,
    subito_intimacy=args.subito,
    hesitation_on_sixth_ms=args.hesitate,
    pedal_blur=args.pedal,
)

# 转 NoteEvent
events = []
for e in raw_events:
    events.append(NoteEvent(
        type=e["type"], pitch=e["pitch"],
        velocity=e.get("velocity", 0),
        time_ms=e["time_ms"],
        duration_ms=e.get("duration_ms", 0),
    ))

# 诠释渲染
interpreter = Interpreter()
rendered = interpreter.render(events, persona)

# 序列化
out = [{"type":e.type,"pitch":e.pitch,"velocity":e.velocity,
        "time_ms":e.time_ms,"duration_ms":e.duration_ms} for e in rendered]

# 推
if args.mode == "seed":
    payload = json.dumps({"seed_phrase": out, "personality_params": persona.to_dict()}).encode()
    req = urllib.request.Request(f"{BASE_URL}/api/start_stream", data=payload,
        headers={"Content-Type":"application/json"}, method="POST")
else:
    payload = json.dumps({"events": out}).encode()
    req = urllib.request.Request(f"{BASE_URL}/api/phrase", data=payload,
        headers={"Content-Type":"application/json"}, method="POST")

with urllib.request.urlopen(req, timeout=30) as resp:
    result = json.loads(resp.read())

ons = [e for e in out if e["type"]=="note_on"]
vels = [e["velocity"] for e in ons] if ons else [0]
print(json.dumps({
    "status": "ok",
    "mode": args.mode,
    "note_ons": len(ons),
    "velocity_range": [min(vels), max(vels)],
    "response": result,
    "personality": persona.to_dict(),
}, ensure_ascii=False))
