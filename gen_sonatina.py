#!/usr/bin/env python3
"""生成小奏鸣曲风格的 MIDI 并推给钢琴房"""
import mido, json, urllib.request, sys

out = mido.MidiFile(ticks_per_beat=480)
track = mido.MidiTrack()
out.tracks.append(track)

track.append(mido.MetaMessage('track_name', name='Piano', time=0))
track.append(mido.MetaMessage('time_signature', numerator=4, denominator=4, clocks_per_click=24, notated_32nd_notes=8, time=0))
track.append(mido.MetaMessage('key_signature', key='C', time=0))
track.append(mido.MetaMessage('set_tempo', tempo=500000, time=0))
track.append(mido.ProgramChangeEvent(program=0, time=0))

# 小奏鸣曲 Op.36 No.1 第一主题
# C大调，4/4拍，120 BPM
# 每个四分音符 = 480 ticks

T = 480  # 四分音符的 ticks

# 主题1: C E G C5 E5 G5 C6 ...
theme1 = [
    # 右手旋律
    (60, 72, T),  # C4-E4 八分音符
    (64, 72, T),  # E4
    (67, 72, T),  # G4
    (72, 80, T*2), # C5
    # 左手伴奏
    (48, 60, T*2), # C3
    (55, 60, T*2), # G3
    # 右手
    (76, 72, T),  # E5
    (72, 72, T),  # C5
    (79, 72, T),  # G5
    (84, 80, T*2), # C6
    # 左手
    (48, 60, T*2),
    (55, 60, T*2),
]

# 生成音符事件
def add_note(track, pitch, vel, dur_ticks, time_offset):
    track.append(mido.Message('note_on', note=pitch, velocity=vel, time=time_offset))
    track.append(mido.Message('note_off', note=pitch, velocity=0, time=dur_ticks))

t = 0
for pitch, vel, dur in theme1:
    add_note(track, pitch, vel, dur, t if t == 0 else 0)
    t += dur

# 结束
track.append(mido.MetaMessage('end_of_track', time=0))

# 保存
out.save('/mnt/piano-room/presets/sonatina_gen.mid')
print("✅ MIDI 生成完成")
print(f"音符数: {len(theme1)}")
