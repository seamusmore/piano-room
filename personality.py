"""
personality.py — 人格化参数引擎
=================================

职责: 露娜的"口音"——持续生效的风格倾向，逐音符注入。

8 个参数（值不做范围限制，由 LLM 根据演奏意图决定）:
  phrase_end_ritard: float   乐句结尾微微渐慢比例
  left_hand_lag_ms: int      左手比右手晚触键毫秒数
  velvet_touch_bias: int     力度偏移（负=偏柔，正=加重）
  subito_intimacy: float     突然降到 pp 的概率
  hesitation_on_sixth_ms: int 六级音犹豫毫秒数
  pedal_extend_ms: int       延音踏板延长毫秒数（0=不踩踏板）
  velocity_jitter: int       力度随机抖动幅度
  timing_jitter_ms: int      时值随机抖动毫秒

接口:
  event = personality.apply(event, phrase_key, chord_theory)
  → 修改 event.velocity 和 event.time_ms
"""

import random
from scheduler import NoteEvent


# MIDI 左手区域分界: C4 以下视为左手
LEFT_HAND_THRESHOLD = 60


class Personality:
    """露娜的演奏指纹"""

    def __init__(
        self,
        phrase_end_ritard: float = 0.03,
        left_hand_lag_ms: int = 10,
        velvet_touch_bias: int = -3,
        subito_intimacy: float = 0.15,
        hesitation_on_sixth_ms: int = 30,
        pedal_extend_ms: int = 0,
        velocity_jitter: int = 0,
        timing_jitter_ms: int = 0,
    ):
        self.phrase_end_ritard = phrase_end_ritard
        self.left_hand_lag_ms = left_hand_lag_ms
        self.velvet_touch_bias = velvet_touch_bias
        self.subito_intimacy = subito_intimacy
        self.hesitation_on_sixth_ms = hesitation_on_sixth_ms
        self.pedal_extend_ms = pedal_extend_ms
        self.velocity_jitter = velocity_jitter
        self.timing_jitter_ms = timing_jitter_ms

    def to_dict(self) -> dict:
        return {
            "phrase_end_ritard": self.phrase_end_ritard,
            "left_hand_lag_ms": self.left_hand_lag_ms,
            "velvet_touch_bias": self.velvet_touch_bias,
            "subito_intimacy": self.subito_intimacy,
            "hesitation_on_sixth_ms": self.hesitation_on_sixth_ms,
            "pedal_extend_ms": self.pedal_extend_ms,
            "velocity_jitter": self.velocity_jitter,
            "timing_jitter_ms": self.timing_jitter_ms,
        }

    @classmethod
    def from_dict(cls, d: dict) -> "Personality":
        defaults = cls()
        return cls(
            phrase_end_ritard=d.get("phrase_end_ritard", defaults.phrase_end_ritard),
            left_hand_lag_ms=d.get("left_hand_lag_ms", defaults.left_hand_lag_ms),
            velvet_touch_bias=d.get("velvet_touch_bias", defaults.velvet_touch_bias),
            subito_intimacy=d.get("subito_intimacy", defaults.subito_intimacy),
            hesitation_on_sixth_ms=d.get("hesitation_on_sixth_ms", defaults.hesitation_on_sixth_ms),
            pedal_extend_ms=d.get("pedal_extend_ms", defaults.pedal_extend_ms),
            velocity_jitter=d.get("velocity_jitter", defaults.velocity_jitter),
            timing_jitter_ms=d.get("timing_jitter_ms", defaults.timing_jitter_ms),
        )

    def apply(
        self,
        event: NoteEvent,
        phrase_key: str = "Cm",
        chord_theory=None,
    ) -> NoteEvent:
        """
        对单个音符注入人格化参数。修改 velocity 和 time_ms。

        phrase_key: 当前乐段的调性（如 "Cm"），用于六级音判断
        chord_theory: ChordTheory 实例，用于判断音阶级数（可选）
        """

        # 1. velvet_touch_bias — 所有音符力度整体偏柔
        event.velocity += self.velvet_touch_bias

        # 2. left_hand_lag — 左手区域（C4 以下）延迟触键
        if event.pitch < LEFT_HAND_THRESHOLD:
            event.time_ms += self.left_hand_lag_ms

        # 3. hesitation_on_sixth — 六级音犹豫
        if chord_theory and chord_theory.is_sixth_degree(event.pitch, phrase_key):
            event.time_ms += self.hesitation_on_sixth_ms

        # 4. subito_intimacy — 随机突然降到 pp
        if random.random() < self.subito_intimacy:
            event.velocity = max(10, event.velocity - random.randint(30, 50))

        # 5. pedal_extend_ms — 延音踏板延长（由 interpreter 在算 sustain_ms 时使用）
        # sustain_ms = hold_ms + pedal_extend_ms
        # 前端收到 sustain_ms 后调度 triggerRelease，release 后 Sampler 自然衰减 1.2s
        event.meta = getattr(event, 'meta', {})
        event.meta["pedal_extend_ms"] = self.pedal_extend_ms

        return event

    def apply_phrase_end_ritard(
        self,
        time_ms: int,
        position_in_phrase: float,    # 0.0 ~ 1.0, 在乐句中的位置
        phrase_duration_ms: int,
    ) -> int:
        """
        乐句结尾渐慢：在位置 > 0.8 时逐渐拉长时间
        
        position_in_phrase: 0.0=开头, 1.0=结尾
        """
        if position_in_phrase > 0.8:
            # 在最后 20% 区域线性渐慢
            factor = (position_in_phrase - 0.8) / 0.2  # 0→1
            slowdown = self.phrase_end_ritard * factor * phrase_duration_ms
            return int(time_ms + slowdown)
        return time_ms
