#!/usr/bin/env python3
"""Attwood G大调小奏鸣曲 — 读谱生成 MIDI 事件并推送播放"""
import json, urllib.request

# 音符名 → MIDI 编号
NOTE = {
    'C3': 48, 'D3': 50, 'E3': 52, 'F3': 53, 'F#3': 54, 'G3': 55,
    'A3': 57, 'B3': 59, 'C4': 60, 'D4': 62, 'E4': 64, 'F4': 65,
    'F#4': 66, 'G4': 67, 'A4': 69, 'B4': 71, 'C5': 72, 'C#5': 73,
    'D5': 74, 'E5': 76, 'F#5': 78, 'G5': 79,
    'B2': 47,
}

# 时值 (ms) — 120 BPM
Q = 500      # 四分音符
E = 250      # 八分音符
H = 1000     # 二分音符
DH = 1500    # 附点二分音符

events = []

def add_note(pitch_name, start, dur, vel=80):
    p = NOTE.get(pitch_name, 60)
    events.append({"type": "note_on", "pitch": p, "velocity": vel, "time_ms": start, "duration_ms": dur})
    events.append({"type": "note_off", "pitch": p, "velocity": 0, "time_ms": start + dur, "duration_ms": 30})

# ========== 第一页 (M1-M15) ==========

# M1 (t=0): RH pickup: B4(8th), C5(8th) → D5, C5, B4 quarters
add_note('B4', 0, E, 70)
add_note('C5', E, E, 70)
add_note('D5', 2*E, Q, 75)
add_note('C5', 2*E+Q, Q, 72)
add_note('B4', 2*E+2*Q, Q, 70)
# LH: rest beat1, then G3-D4-G3 quarters
add_note('G3', Q, Q, 60)
add_note('D4', 2*Q, Q, 60)
add_note('G3', 3*Q, Q, 60)

# M2 (t=2000): RH: G4 dotted half + A4(8th), B4(8th)
add_note('G4', 2000, DH, 72)
add_note('A4', 2000+DH, E, 70)
add_note('B4', 2000+DH+E, E, 70)
# LH: Alberti G3-D4-B3-D4 x2
for i, n in enumerate(['G3','D4','B3','D4','G3','D4','B3','D4']):
    add_note(n, 2000 + i*E, E, 55)

# M3 (t=4000): RH: C5, B4, A4, G4 quarters (diminuendo)
for i, n in enumerate(['C5','B4','A4','G4']):
    add_note(n, 4000 + i*Q, Q, 70 - i*3)
# LH: Alberti C4-G4-E4-G4 x2
for i, n in enumerate(['C4','G4','E4','G4','C4','G4','E4','G4']):
    add_note(n, 4000 + i*E, E, 55)

# M4 (t=6000): RH: flowing 8ths, crescendo
for i, n in enumerate(['D5','C5','B4','C5','D5','C5','B4','C5']):
    add_note(n, 6000 + i*E, E, 60 + i*3)
# LH: G3 quarter, rest 3 beats
add_note('G3', 6000, Q, 55)

# M5 (t=8000): RH: D5, B4, A4, D5 quarters, f
for i, n in enumerate(['D5','B4','A4','D5']):
    add_note(n, 8000 + i*Q, Q, 90)
# LH: Alberti G3-D4-B3-D4 x2
for i, n in enumerate(['G3','D4','B3','D4','G3','D4','B3','D4']):
    add_note(n, 8000 + i*E, E, 65)

# M6 (t=10000): RH: G4 dotted half + F#4(8th), G4(8th), mp
add_note('G4', 10000, DH, 75)
add_note('F#4', 10000+DH, E, 68)
add_note('G4', 10000+DH+E, E, 65)
# LH: broken chord 8ths
for i, n in enumerate(['G3','D4','B3','D4','G3','D4','B3','D4']):
    add_note(n, 10000 + i*E, E, 55)

# M7 (t=12000): RH: rapid 8ths, fingering 1-3-2-3
for i, n in enumerate(['A4','B4','A4','B4','A4','B4','A4','B4']):
    add_note(n, 12000 + i*E, E, 70)
# LH: half notes
add_note('G3', 12000, H, 55)
add_note('D4', 12000+H, H, 55)

# M8 (t=14000): RH: 8ths slur, p, diminuendo
for i, n in enumerate(['G4','F#4','E4','F#4','G4','F#4','E4','F#4']):
    add_note(n, 14000 + i*E, E, 55 - i*2)
# LH: staccato quarters
add_note('C4', 14000, Q, 50)
add_note('E4', 14000+Q, Q, 50)
add_note('G4', 14000+2*Q, Q, 50)

# M9 (t=16000): RH: stepwise 8ths
for i, n in enumerate(['E4','F#4','G4','A4','B4','A4','G4','F#4']):
    add_note(n, 16000 + i*E, E, 55)
# LH: staccato quarters + rests
add_note('C4', 16000, Q, 50)
add_note('G3', 16000+2*Q, Q, 50)

# M10 (t=18000): RH: 8ths, cresc.
for i, n in enumerate(['E4','F#4','G4','A4','B4','C5','B4','A4']):
    add_note(n, 18000 + i*E, E, 55 + i*3)
# LH: staccato quarters
for i, n in enumerate(['C4','E4','G3','G3']):
    add_note(n, 18000 + i*Q, Q, 50)

# M11 (t=20000): RH: stepwise 8ths
for i, n in enumerate(['G4','F#4','E4','D4','E4','F#4','G4','A4']):
    add_note(n, 20000 + i*E, E, 60)
# LH: staccato quarters
add_note('C4', 20000, Q, 50)
add_note('G3', 20000+2*Q, Q, 50)

# M12 (t=22000): RH: f then p, quick 8ths
for i, n in enumerate(['D5','C5','B4','A4','G4','F#4','E4','D4']):
    v = 90 - i*5 if i < 4 else 55
    add_note(n, 22000 + i*E, E, v)
# LH: staccato quarter, rest, triplet
add_note('G3', 22000, Q, 60)
add_note('B3', 22000+2*Q, E, 55)
add_note('D4', 22000+2*Q+E, E, 55)
add_note('G4', 22000+2*Q+2*E, E, 55)

# M13 (t=24000): RH: running 8ths
for i, n in enumerate(['G4','A4','B4','C5','D5','C5','B4','A4']):
    add_note(n, 24000 + i*E, E, 70)
# LH: quarter notes
for i, n in enumerate(['G3','D4','G3','D4']):
    add_note(n, 24000 + i*Q, Q, 55)

# M14 (t=26000): RH: 8ths, cresc.
for i, n in enumerate(['B4','C5','D5','E5','D5','C5','B4','A4']):
    add_note(n, 26000 + i*E, E, 65 + i*3)
# LH: staccato quarters
for i, n in enumerate(['G3','D4','G3','D4']):
    add_note(n, 26000 + i*Q, Q, 55)

# M15 (t=28000): RH: 8ths with slurs
for i, n in enumerate(['B4','A4','G4','A4','B4','A4','G4','F#4']):
    add_note(n, 28000 + i*E, E, 65)
# LH
for i, n in enumerate(['G3','D4','B3','D4']):
    add_note(n, 28000 + i*Q, Q, 55)

# ========== 第二页 (M16-M27) ==========

# M16 (t=30000): RH: D5(half) + A4, B4, C#5 (8ths), f
add_note('D5', 30000, H, 90)
for i, n in enumerate(['A4','B4','C#5']):
    add_note(n, 30000+H + i*E, E, 85)
# LH: B2-G3-F#3-G3-B2 (8ths)
for i, n in enumerate(['B2','G3','F#3','G3','B2']):
    add_note(n, 30000 + i*E, E, 60)

# M17 (t=32000): RH: two groups of 4 8ths
for i, n in enumerate(['D5','A4','B4','C#5','D5','C5','B4','A4']):
    add_note(n, 32000 + i*E, E, 85)

# M18 (t=34000): RH: D5-C5 repeated, crescendo
for i, n in enumerate(['D5','C5','D5','C5','D5','C5','B4','C5']):
    add_note(n, 34000 + i*E, E, 80 + i*3)

# M19 (t=36000): RH: similar, a tempo, poco rit., f
for i, n in enumerate(['D5','C5','B4','C5','D5','C5','B4','A4']):
    add_note(n, 36000 + i*E, E, 90 - i*2)

# M20 (t=38000): RH: D5, B4, A4, D5 quarters, f
for i, n in enumerate(['D5','B4','A4','D5']):
    add_note(n, 38000 + i*Q, Q, 90)
# LH: Alberti G3-D4-B3-D4 x2
for i, n in enumerate(['G3','D4','B3','D4','G3','D4','B3','D4']):
    add_note(n, 38000 + i*E, E, 65)

# M21 (t=40000): RH: G4(dotted half) + F#4, G4 (8ths)
add_note('G4', 40000, DH, 80)
add_note('F#4', 40000+DH, E, 72)
add_note('G4', 40000+DH+E, E, 72)
# LH: Alberti
for i, n in enumerate(['G3','D4','B3','D4','G3','D4','B3','D4']):
    add_note(n, 40000 + i*E, E, 60)

# M22 (t=42000): RH: C5, A4, B4, G4 quarters
for i, n in enumerate(['C5','A4','B4','G4']):
    add_note(n, 42000 + i*Q, Q, 80)
# LH: F#3-D4-A3-D4 x2
for i, n in enumerate(['F#3','D4','A3','D4','F#3','D4','A3','D4']):
    add_note(n, 42000 + i*E, E, 60)

# M23 (t=44000): RH: 8th notes
for i, n in enumerate(['D5','C5','B4','A4','B4','C5','D5','C5']):
    add_note(n, 44000 + i*E, E, 75)
# LH: D3 quarter, rest
add_note('D3', 44000, Q, 55)

# M24 (t=46000): RH: D5, B4, A4, D5 quarters, f
for i, n in enumerate(['D5','B4','A4','D5']):
    add_note(n, 46000 + i*Q, Q, 90)
# LH: Alberti
for i, n in enumerate(['G3','D4','B3','D4','G3','D4','B3','D4']):
    add_note(n, 46000 + i*E, E, 65)

# M25 (t=48000): RH: G4(dotted half+8th), A4, G4 (8ths), dim, mp
add_note('G4', 48000, DH+E, 75)
add_note('A4', 48000+DH+E, E, 68)
add_note('G4', 48000+DH+2*E, E, 65)
# LH: E3-G3-B3-G3 (8ths), B2(quarter)
for i, n in enumerate(['E3','G3','B3','G3']):
    add_note(n, 48000 + i*E, E, 55)
add_note('B2', 48000+4*E, Q, 55)

# M26 (t=50000): RH: A4-B4-A4-A4, G4-F#4-E4-F#4 (8ths), cresc
for i, n in enumerate(['A4','B4','A4','A4']):
    add_note(n, 50000 + i*E, E, 65 + i*3)
for i, n in enumerate(['G4','F#4','E4','F#4']):
    add_note(n, 50000 + 4*E + i*E, E, 70 + i*3)
# LH: C3(quarter), rest, D3(half)
add_note('C3', 50000, Q, 55)
add_note('D3', 50000+2*Q, H, 55)

# M27 (t=52000): RH: G4-F#4-G4-F#4 (8ths) + G4(quarter, fermata)
for i, n in enumerate(['G4','F#4','G4','F#4']):
    add_note(n, 52000 + i*E, E, 70)
add_note('G4', 52000+4*E, Q*2, 75)  # fermata
# LH: 3 quarters + fermata
for i, n in enumerate(['G3','B3','D4']):
    add_note(n, 52000 + i*Q, Q, 55)
add_note('G3', 52000+3*Q, Q*2, 55)  # fermata

# 排序
events.sort(key=lambda e: e['time_ms'])

print(f"总事件数: {len(events)}")
print(f"总时长: {events[-1]['time_ms']/1000:.1f}s")
print(f"小节数: 27")

# 推送
payload = json.dumps({"events": events}).encode()
req = urllib.request.Request(
    "http://localhost:8768/api/play_events",
    data=payload,
    headers={"Content-Type": "application/json"}
)
resp = urllib.request.urlopen(req, timeout=10)
print(resp.read().decode())