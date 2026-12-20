"""
chord_theory.py — 和声理论库
============================

职责: 音阶、和弦、进行 — composer 的"词典"。

接口:
  notes = theory.scale_notes("Cm")          → [60, 62, 63, 65, 67, 68, 70]
  notes = theory.chord_notes("Cm")          → [60, 63, 67]
  prog  = theory.get_progression("Cm", "minor_sad") → ["Cm","Fm","G7","Cm"]
  is_in = theory.is_in_chord(60, "Cm")      → True
  is_in = theory.is_sixth_degree(68, "Cm")  → True (Ab is bVI in Cm)
"""

# MIDI note numbers: C=60, C#=61, D=62, D#=63, E=64, F=65, F#=66, G=67, G#=68, A=69, A#=70, B=71

# ========== 音程定义 ==========

INTERVALS = {
    "major":    [0, 2, 4, 5, 7, 9, 11],      # 大调: 全-全-半-全-全-全-半
    "natural_minor": [0, 2, 3, 5, 7, 8, 10],  # 自然小调: 全-半-全-全-半-全-全
    "harmonic_minor": [0, 2, 3, 5, 7, 8, 11], # 和声小调: 全-半-全-全-半-增-半
    "melodic_minor":  [0, 2, 3, 5, 7, 9, 11], # 旋律小调: 全-半-全-全-全-全-半
    "pentatonic_major": [0, 2, 4, 7, 9],       # 大五声
    "pentatonic_minor": [0, 3, 5, 7, 10],      # 小五声
    "blues": [0, 3, 5, 6, 7, 10],             # 蓝调
}

ROOTS = {
    "C": 60, "C#": 61, "Db": 61, "D": 62, "D#": 63, "Eb": 63,
    "E": 64, "F": 65, "F#": 66, "Gb": 66, "G": 67, "G#": 68,
    "Ab": 68, "A": 69, "A#": 70, "Bb": 70, "B": 71,
}


def _build_scale(root: int, intervals: list[int]) -> list[int]:
    """从根音和音程列表构建音阶"""
    return [root + i for i in intervals]


# ========== 音阶表（动态构建）==========

# 格式: key_name → [MIDI notes of one octave from root]
# 例: "Cm" → [60, 62, 63, 65, 67, 68, 70] (C D Eb F G Ab Bb)

SCALES: dict[str, list[int]] = {}
for root_name, root_midi in ROOTS.items():
    # 自然小调
    SCALES[f"{root_name}m"] = _build_scale(root_midi, INTERVALS["natural_minor"])
    # 大调
    SCALES[root_name] = _build_scale(root_midi, INTERVALS["major"])


# ========== 和弦表 ==========

def _chord(root: int, formula: list[int]) -> list[int]:
    return [root + i for i in formula]

CHORD_FORMULAS = {
    "":     [0, 4, 7],         # 大三和弦
    "m":    [0, 3, 7],         # 小三和弦
    "dim":  [0, 3, 6],         # 减三和弦
    "aug":  [0, 4, 8],         # 增三和弦
    "7":    [0, 4, 7, 10],     # 属七和弦
    "m7":   [0, 3, 7, 10],     # 小七和弦
    "M7":   [0, 4, 7, 11],     # 大七和弦
    "m7b5": [0, 3, 6, 10],     # 半减七和弦
    "dim7": [0, 3, 6, 9],      # 减七和弦
}

CHORDS: dict[str, list[int]] = {}
for root_name, root_midi in ROOTS.items():
    for suffix, formula in CHORD_FORMULAS.items():
        CHORDS[f"{root_name}{suffix}"] = _chord(root_midi, formula)


# ========== 和弦进行 ==========

PROGRESSIONS: dict[str, list[str]] = {
    # 小调
    "minor_sad":      ["Cm", "Fm", "G7", "Cm"],
    "minor_longing":  ["Cm", "Ab", "Eb", "G7"],
    "minor_dramatic": ["Cm", "G7", "Cm", "Fm", "Cm", "G7", "Cm"],
    "minor_jazz":     ["Cm7", "Fm7", "Dm7b5", "G7"],
    # 大调
    "major_bright":   ["C", "F", "G7", "C"],
    "major_pop":      ["C", "Am", "F", "G7"],
    "major_canon":    ["C", "G", "Am", "Em", "F", "C", "F", "G7"],
    # 蓝调
    "blues":          ["C7", "F7", "C7", "G7", "F7", "C7"],
    "minor_blues":    ["Cm7", "Fm7", "Cm7", "G7", "Fm7", "Cm7"],
}

# 按调性转调的进行缓存
_progression_cache: dict[tuple[str, str], list[str]] = {}


class ChordTheory:
    """和声理论库"""

    def scale_notes(self, key: str) -> list[int]:
        return SCALES.get(key, SCALES.get("C", [60, 62, 64, 65, 67, 69, 71]))

    def chord_notes(self, chord_name: str) -> list[int]:
        return CHORDS.get(chord_name, [60, 64, 67])

    def get_progression(self, key: str, style: str) -> list[str]:
        """获取指定调性的和弦进行，自动转调"""
        cache_key = (key, style)
        if cache_key in _progression_cache:
            return _progression_cache[cache_key]

        template = PROGRESSIONS.get(style, PROGRESSIONS["minor_sad"])

        # 提取目标调性根音
        key_root_name = key.rstrip("mM7bdiaug0123456789")
        key_root = ROOTS.get(key_root_name, 60)

        # 提取模板调性根音（取第一个和弦的根音）
        first_ch = template[0]
        tmpl_root_name = first_ch.rstrip("mM7bdiaug0123456789")
        tmpl_root = ROOTS.get(tmpl_root_name, 60)

        delta = (key_root - tmpl_root) % 12
        prefer_flat = "b" in key

        if delta == 0:
            # 无需转调，直接返回
            result = list(template)
        else:
            result = []
            for ch in template:
                orig_root = ch.rstrip("mM7bdiaug0123456789")
                suffix = ch[len(orig_root):]
                new_midi = (ROOTS.get(orig_root, 60) + delta - 60) % 12 + 60
                new_name = self._nearest_root(new_midi, prefer_flat)
                result.append(f"{new_name}{suffix}")

        _progression_cache[cache_key] = result
        return result

    def _nearest_root(self, midi: int, prefer_flat: bool = False) -> str:
        """MIDI note → 最近的根音名"""
        midi_mod = midi % 12
        naturals = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}
        for name, note in naturals.items():
            if note == midi_mod:
                return name
        if prefer_flat:
            flats = {1: "Db", 3: "Eb", 6: "Gb", 8: "Ab", 10: "Bb"}
            if midi_mod in flats:
                return flats[midi_mod]
        sharps = {0: "C", 1: "C#", 2: "D", 3: "D#", 4: "E", 5: "F",
                   6: "F#", 7: "G", 8: "G#", 9: "A", 10: "A#", 11: "B"}
        return sharps.get(midi_mod, "C")

    def is_in_chord(self, pitch: int, chord_name: str) -> bool:
        chord = self.chord_notes(chord_name)
        return (pitch % 12) in [n % 12 for n in chord]

    def is_sixth_degree(self, pitch: int, key: str) -> bool:
        """判断 pitch 是否为指定调性的六级音"""
        scale = self.scale_notes(key)
        if len(scale) >= 6:
            sixth = scale[5] % 12  # 第6个音 (0-indexed: 5)
            return (pitch % 12) == sixth
        return False

    def scale_degree(self, pitch: int, key: str) -> int:
        """返回音阶级数 (1-7)，不在音阶内返回 -1"""
        scale = self.scale_notes(key)
        pitch_mod = pitch % 12
        for i, note in enumerate(scale):
            if (note % 12) == pitch_mod:
                return i + 1
        return -1
