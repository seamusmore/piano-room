"""
composer.py — 即兴演奏引擎
===========================

职责: 根据种子动机和展开地图，逐段生成即兴音符。

输入:
  seed_motif: {
    "notes": [
      {"pitch": 60, "duration": "♩", "velocity": 45, "articulation": "tenuto"},
      ...
    ],
    "character": "下行小调音阶，降六级折返"
  }
  development_map: {
    "sections": [
      {"name": "A",   "bars": 4, "key": "Cm", "instruction": "..."},
      {"name": "A'",  "bars": 4, "key": "Eb","instruction": "..."},
      ...
    ]
  }

核心方法:
  events = composer.generate_section(section_index)
"""

import random
from typing import Optional
from scheduler import NoteEvent


class Composer:
    """即兴演奏引擎"""

    # 持续时间映射 (4/4 拍, tempo=60 时 1♩=1000ms)
    DURATION_MS = {
        "𝅝":  4000,  # 全音符
        "𝅗𝅥.": 3000,
        "𝅗𝅥":  2000,  # 二分音符
        "♩.": 1500,
        "♩":  1000,  # 四分音符
        "♪.": 750,
        "♪":  500,   # 八分音符
        "𝅘𝅥𝅯": 250,   # 十六分音符
    }

    def __init__(self, chord_theory):
        self.theory = chord_theory
        self._seed_motif: Optional[dict] = None
        self._development_map: Optional[dict] = None

    def set_seed(self, seed_motif: dict, development_map: dict):
        self._seed_motif = seed_motif
        self._development_map = development_map

    def generate_section(self, section_index: int) -> list[NoteEvent]:
        """根据 section_index 生成一个乐段"""
        if not self._development_map:
            return []

        sections = self._development_map.get("sections", [])
        if section_index >= len(sections):
            return []

        section = sections[section_index]
        name = section.get("name", "A")

        if name == "A":
            return self._render_motif(self._seed_motif, section)
        elif name in ("A'", "A2"):
            transposed = self._transpose_motif(self._seed_motif, interval=3)
            return self._render_motif(transposed, section)
        elif name == "B":
            return self._develop(self._seed_motif, section)
        elif name in ("A''", "A3"):
            fragments = self._fragment_motif(self._seed_motif, density=0.4)
            return self._render_motif(fragments, section)
        elif name == "coda":
            return self._coda(self._seed_motif, section)
        else:
            return self._render_motif(self._seed_motif, section)

    def _render_motif(self, motif: Optional[dict], section: dict) -> list[NoteEvent]:
        """动机 → 完整乐段: 右手动机旋律 + 左手和声伴奏"""
        if not motif:
            return []

        events = []
        bars = section.get("bars", 4)
        key = section.get("key", "Cm")
        scale = self.theory.scale_notes(key)
        progression = self.theory.get_progression(key, "minor_sad")

        motif_notes = motif.get("notes", [])
        beat_duration = 1000  # ♩=1s at tempo=60
        time_ms = 0

        for bar in range(bars):
            chord = progression[bar % len(progression)]
            chord_notes = self.theory.chord_notes(chord)
            chord_set = {n % 12 for n in chord_notes}

            for beat in range(4):
                # === 右手: 旋律（从动机取音或即兴变化）===
                mi = (bar * 4 + beat) % max(len(motif_notes), 1)
                mnote = motif_notes[mi]
                pitch = mnote.get("pitch", 60)

                # 确保旋律音在和弦内
                if (pitch % 12) not in chord_set:
                    # 找最接近的 chord 内音
                    candidates = [n for n in chord_notes if n % 12 in chord_set]
                    if candidates:
                        pitch = candidates[(bar + beat) % len(candidates)]

                vel = max(25, int(mnote.get("velocity", 50)))

                events.append(NoteEvent(
                    type="note_on",
                    pitch=pitch,
                    velocity=vel,
                    time_ms=time_ms,
                    duration_ms=beat_duration - 50,
                ))
                events.append(NoteEvent(
                    type="note_off",
                    pitch=pitch,
                    time_ms=time_ms + beat_duration - 50,
                ))

                # === 左手: 低音伴奏（C4 以下）===
                if beat == 0:
                    # 第一拍: 和弦根音
                    bass = chord_notes[0] % 12 + 36  # 下移两个八度
                    events.append(NoteEvent(
                        type="note_on",
                        pitch=bass,
                        velocity=vel + 5,
                        time_ms=time_ms,
                        duration_ms=beat_duration * 4 - 100,
                    ))
                    events.append(NoteEvent(
                        type="note_off",
                        pitch=bass,
                        time_ms=time_ms + beat_duration * 4 - 100,
                    ))
                elif beat == 2:
                    # 第三拍: 轻和弦音
                    inner = (chord_notes[1] % 12 + 48) if len(chord_notes) > 1 else (chord_notes[0] % 12 + 48)
                    events.append(NoteEvent(
                        type="note_on",
                        pitch=inner,
                        velocity=vel - 10,
                        time_ms=time_ms,
                        duration_ms=beat_duration - 50,
                    ))
                    events.append(NoteEvent(
                        type="note_off",
                        pitch=inner,
                        time_ms=time_ms + beat_duration - 50,
                    ))

                time_ms += beat_duration

        return events

    def _transpose_motif(self, motif: Optional[dict], interval: int) -> Optional[dict]:
        """动机上移指定半音数"""
        if not motif:
            return None
        notes = motif.get("notes", [])
        new_notes = []
        for n in notes:
            new_n = dict(n)
            new_n["pitch"] = n["pitch"] + interval
            new_notes.append(new_n)
        return {"notes": new_notes, "character": motif.get("character", "")}

    def _develop(self, motif: Optional[dict], section: dict) -> list[NoteEvent]:
        """展开部: 节奏紧缩 + 半音上行"""
        if not motif:
            return self._render_motif(motif, section)

        notes = list(motif.get("notes", []))
        # 节奏紧缩: 八分音符化
        compact = []
        for n in notes:
            nc = dict(n)
            nc["duration"] = "♪"
            compact.append(nc)
            # 半音上行: 每个音加一个半音装饰
            nc2 = dict(n)
            nc2["pitch"] = nc["pitch"] + 1
            nc2["duration"] = "♪"
            nc2["velocity"] = max(20, nc["velocity"] - 10)
            compact.append(nc2)

        return self._render_motif({"notes": compact, "character": "展开"}, section)

    def _fragment_motif(self, motif: Optional[dict], density: float) -> Optional[dict]:
        """碎片化: 保留 density 比例的音符"""
        if not motif:
            return None
        notes = motif.get("notes", [])
        kept = [n for n in notes if random.random() < density]
        if not kept:
            kept = notes[:1]
        return {"notes": kept, "character": motif.get("character", "")}

    def _coda(self, motif: Optional[dict], section: dict) -> list[NoteEvent]:
        """尾声: 渐弱和弦"""
        key = section.get("key", "Cm")
        chord_notes = self.theory.chord_notes(key.split("m")[0] + "m")
        events = []
        time_ms = 0
        beat_ms = 2000  # 两秒一音，很慢

        # 低音 + 高音交替，逐步减弱
        velocities = [50, 40, 30, 20, 12, 8]
        for i, vel in enumerate(velocities):
            pitch = (chord_notes[i % len(chord_notes)] % 12) + 48 + (i % 2) * 24
            events.append(NoteEvent(
                type="note_on",
                pitch=pitch,
                velocity=vel,
                time_ms=time_ms,
                duration_ms=beat_ms - 100,
            ))
            events.append(NoteEvent(
                type="note_off",
                pitch=pitch,
                time_ms=time_ms + beat_ms - 100,
            ))
            time_ms += beat_ms

        return events
