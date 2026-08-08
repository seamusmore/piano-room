"""
midi_parser.py — MIDI 文件解析器
=================================

职责: .mid 文件 → raw NoteEvent[] （未经诠释的原始事件）

接口:
  events = parser.parse("/path/to/file.mid")  → list[NoteEvent]

依赖: mido
"""

import mido
from scheduler import NoteEvent


class MidiParser:
    """MIDI 文件解析器"""

    def __init__(self, ticks_per_beat: int = 480, tempo: int = 500000):
        """
        ticks_per_beat: MIDI 文件默认分辨率（会被文件头覆盖）
        tempo: 默认速度 (microseconds per beat, 500000 = 120 BPM)
        """
        self.ticks_per_beat = ticks_per_beat
        self.tempo = tempo

    def parse(self, filepath: str, track_index: int = 0) -> list[NoteEvent]:
        """
        解析 MIDI 文件 → NoteEvent[]

        合并所有 track 的事件，按时间排序。
        匹配 note_on (velocity>0) 和 note_off (velocity=0 或真正的 note_off)。
        """
        mid = mido.MidiFile(filepath)
        self.ticks_per_beat = mid.ticks_per_beat or self.ticks_per_beat

        # 收集所有事件（含绝对时间）
        raw_events = []
        tempo_map: dict[int, int] = {0: self.tempo}  # tick → tempo (us/beat)

        for track in mid.tracks:
            abs_time = 0
            for msg in track:
                abs_time += msg.time

                # 记录速度变化
                if msg.type == "set_tempo":
                    tempo_map[abs_time] = msg.tempo

                # 音符事件
                if msg.type == "note_on" and msg.velocity > 0:
                    raw_events.append({
                        "type": "note_on",
                        "pitch": msg.note,
                        "velocity": msg.velocity,
                        "abs_tick": abs_time,
                    })
                elif msg.type == "note_off" or (msg.type == "note_on" and msg.velocity == 0):
                    raw_events.append({
                        "type": "note_off",
                        "pitch": msg.note,
                        "abs_tick": abs_time,
                    })

        # 按绝对时间排序
        raw_events.sort(key=lambda e: e["abs_tick"])

        # note_on → note_off 配对，计算 duration_ms
        active: dict[int, dict] = {}  # pitch → {type, velocity, abs_tick}
        events: list[NoteEvent] = []

        for r in raw_events:
            if r["type"] == "note_on":
                active[r["pitch"]] = r
            elif r["type"] == "note_off":
                if r["pitch"] in active:
                    on = active.pop(r["pitch"])
                    time_ms = self._ticks_to_ms(0, on["abs_tick"], tempo_map)
                    off_time_ms = self._ticks_to_ms(0, r["abs_tick"], tempo_map)
                    duration_ms = off_time_ms - time_ms

                    events.append(NoteEvent(
                        type="note_on",
                        pitch=on["pitch"],
                        velocity=on["velocity"],
                        time_ms=time_ms,
                        duration_ms=duration_ms,
                    ))
                    events.append(NoteEvent(
                        type="note_off",
                        pitch=r["pitch"],
                        time_ms=off_time_ms,
                    ))

        return events

    def _ticks_to_ms(
        self,
        start_tick: int,
        target_tick: int,
        tempo_map: dict[int, int],
    ) -> int:
        """
        MIDI ticks → milliseconds，考虑中途速度变化
        """
        ms = 0
        tick = start_tick
        # 按 tick 排序的 tempo 变更点
        tempo_changes = sorted(tempo_map.items())

        for tc_tick, tc_tempo in tempo_changes:
            if tc_tick > target_tick:
                break
            if tc_tick < tick:
                continue
            if tc_tick > tick:
                segment_ticks = tc_tick - tick
                seconds = (tc_tempo / 1_000_000) * (segment_ticks / self.ticks_per_beat)
                ms += int(seconds * 1000)
                tick = tc_tick

        # 剩余段用最后一个 tempo
        if tick < target_tick:
            last_tempo = tempo_map[0]
            for tc_tick, tc_tempo in tempo_changes:
                if tc_tick <= tick:
                    last_tempo = tc_tempo
            segment_ticks = target_tick - tick
            seconds = (last_tempo / 1_000_000) * (segment_ticks / self.ticks_per_beat)
            ms += int(seconds * 1000)

        return ms
