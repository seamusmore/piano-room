"""
interpreter.py — 诠释图谱渲染器
=================================

职责: 把大脑的"诠释意图"渲染到每个音符的 velocity 和 time 上。

输入:
  raw_events: list[NoteEvent]         # 原始音符事件
  personality: Personality             # 人格化参数引擎
  interpretation_map: dict | None     # 诠释图谱（可选）

输出:
  rendered_events: list[NoteEvent]    # velocity/time 已偏移

诠释图谱结构:
  {
    "global": {
      "base_tempo": 60,
      "randomization": {
        "velocity_jitter": 5,
        "timing_jitter_ms": 15
      }
    },
    "phrases": [
      {
        "bars": "1-4",
        "rubato": "start at 58, reach 62 by bar 4",
        "dynamics": "pp → mp",
        "key": "Cm",
        "moments": [
          {"bar": 7, "beat": 3, "pitch": 56,
           "velocity_override": 22,
           "articulation": "whispered"}
        ]
      },
      ...
    ]
  }

渲染管线:
  1. 定位事件所属 phrase
  2. 应用 rubato → 修正 time_ms
  3. 应用 dynamics → 修正 velocity
  4. 应用 moments 覆盖
  5. 人格化参数注入
  6. 随机化抖动
  7. clamp velocity [0, 127], time_ms >= 0
"""

import random
import re
from typing import Optional
from scheduler import NoteEvent


# dynamics 字符串 → velocity 范围映射
DYNAMICS_MAP = {
    "pppp": (5, 15),
    "ppp":  (10, 25),
    "pp":   (20, 40),
    "p":    (35, 55),
    "mp":   (50, 70),
    "mf":   (65, 85),
    "f":    (80, 100),
    "ff":   (95, 115),
    "fff":  (110, 127),
}


def _pick_dynamics(level: str) -> int:
    """从 dynamics 等级中取一个随机 velocity（避免所有同等级音符完全一致）"""
    rng = DYNAMICS_MAP.get(level, (60, 80))
    return random.randint(rng[0], rng[1])


class Interpreter:
    """诠释图谱渲染器"""

    def render(
        self,
        raw_events: list[NoteEvent],
        personality,
        interpretation_map: Optional[dict] = None,
        tempo_scale: float = 1.0,
    ) -> list[NoteEvent]:
        """主渲染入口
        
        三层渲染（从粗到细）：
        1. interpretation_map：乐句级（rubato/dynamics/moments）
        2. personality：逐音级（velvet_touch/left_hand_lag/sixth_hesitation/subito_intimacy）
        3. jitter：随机抖动（非和弦事件），参数来自 personality
        
        tempo_scale: 速度缩放因子（1.0=原速, 0.5=半速, 2.0=倍速）。
        在所有渲染步骤之前统一缩放 time_ms 和 duration_ms。
        
        简单场景（personality=None 且无 interpretation_map）→ 原样透传（含 tempo_scale）
        """
        # tempo_scale 缩放（在渲染之前，让 rubato/jitter 基于缩放后的时间）
        if tempo_scale != 1.0 and tempo_scale > 0:
            raw_events = [NoteEvent(
                type=e.type, pitch=e.pitch, velocity=e.velocity,
                time_ms=int(e.time_ms / tempo_scale),
                duration_ms=int(e.duration_ms / tempo_scale),
            ) for e in raw_events]

        # 简单场景：无 personality 无 interpretation_map → 原样透传
        if personality is None and not interpretation_map:
            return [NoteEvent(
                type=e.type, pitch=e.pitch, velocity=e.velocity,
                time_ms=e.time_ms, duration_ms=e.duration_ms,
            ) for e in raw_events]

        if not interpretation_map:
            return self._render_minimal(raw_events, personality)

        # 复杂场景：interpretation_map + personality + jitter
        # personality 为 None 时用全0默认值（不修饰，但结构完整）
        if personality is None:
            from personality import Personality
            personality = Personality()
        global_cfg = interpretation_map.get("global", {})
        phrases = interpretation_map.get("phrases", [])
        base_tempo = global_cfg.get("base_tempo", 60)

        # 确定乐段范围（每小节的 ms 边界）
        phrase_ranges = self._build_phrase_ranges(phrases, base_tempo)

        # 预计算和弦时间点（同 time_ms 多事件 → 和弦，不加 jitter）
        chord_times = set()
        time_counts = {}
        for e in raw_events:
            time_counts[e.time_ms] = time_counts.get(e.time_ms, 0) + 1
        for t, c in time_counts.items():
            if c > 1:
                chord_times.add(t)

        jitter_cfg = {"velocity_jitter": personality.velocity_jitter,
                      "timing_jitter_ms": personality.timing_jitter_ms}

        rendered = []
        for event in raw_events:
            ev = NoteEvent(
                type=event.type,
                pitch=event.pitch,
                velocity=event.velocity,
                time_ms=event.time_ms,
                duration_ms=event.duration_ms,
            )

            phrase = self._find_phrase(ev.time_ms, phrases, phrase_ranges)

            if phrase:
                ev = self._apply_rubato(ev, phrase, base_tempo)
                ev = self._apply_dynamics(ev, phrase)
                ev = self._apply_moments(ev, phrase)

            ev = personality.apply(ev, phrase.get("key", "Cm") if phrase else "Cm")
            if ev.time_ms not in chord_times:
                ev = self._apply_jitter(ev, jitter_cfg)
            ev = self._clamp(ev)

            rendered.append(ev)

        return rendered

    def _render_minimal(self, events, personality) -> list[NoteEvent]:
        """无诠释图谱 — 人格参数注入 + 非和弦 jitter"""
        rendered = []
        i = 0
        while i < len(events):
            # 找出同一 time_ms 的所有事件（和弦检测）
            j = i
            while j < len(events) and events[j].time_ms == events[i].time_ms:
                j += 1
            is_chord = (j - i) > 1
            for e in events[i:j]:
                ev = NoteEvent(
                    type=e.type,
                    pitch=e.pitch,
                    velocity=e.velocity,
                    time_ms=e.time_ms,
                    duration_ms=e.duration_ms,
                )
                ev = personality.apply(ev)
                if not is_chord:
                    ev = self._apply_jitter(ev, {
                        "velocity_jitter": personality.velocity_jitter,
                        "timing_jitter_ms": personality.timing_jitter_ms,
                    })
                ev = self._clamp(ev)
                rendered.append(ev)
            i = j
        return rendered

    # ====== phrase 定位 ======

    def _build_phrase_ranges(self, phrases: list[dict], tempo: int) -> list[tuple[int, int]]:
        """计算每个 phrase 的时间范围 (start_ms, end_ms)"""
        ranges = []
        ms_per_bar = int(60000 / tempo * 4)  # 4/4 拍
        for ph in phrases:
            bar_str = ph.get("bars", "1-4")
            parts = bar_str.split("-")
            if len(parts) == 2:
                start_bar = int(parts[0]) - 1
                end_bar = int(parts[1])
            else:
                start_bar = int(parts[0]) - 1
                end_bar = start_bar + 4
            ranges.append((start_bar * ms_per_bar, end_bar * ms_per_bar))
        return ranges

    def _find_phrase(self, time_ms: int, phrases: list[dict],
                     ranges: list[tuple[int, int]]) -> Optional[dict]:
        for i, (start, end) in enumerate(ranges):
            if start <= time_ms < end and i < len(phrases):
                return phrases[i]
        return None

    # ====== rubato 曲线 ======

    def _apply_rubato(self, event: NoteEvent, phrase: dict, base_tempo: int) -> NoteEvent:
        rubato = phrase.get("rubato", "")
        if not rubato:
            return event

        ms_per_bar = int(60000 / base_tempo * 4)

        # "start at 58, reach 62 by bar 4"
        m = re.search(r"start at (\d+).*?reach (\d+).*?bar (\d+)", rubato)
        if m:
            start_bpm = int(m.group(1))
            end_bpm = int(m.group(2))
            bars = int(m.group(3))
            total_ms = bars * ms_per_bar
            if total_ms > 0:
                progress = min(event.time_ms / total_ms, 1.0)
                current_bpm = start_bpm + (end_bpm - start_bpm) * progress
                ratio = base_tempo / current_bpm
                event.time_ms = int(event.time_ms * ratio)

        # "hold bar N beat M +Xms"
        m = re.search(r"hold bar (\d+) beat (\d+) \+(\d+)ms", rubato)
        if m:
            hold_bar = int(m.group(1)) - 1
            hold_beat = int(m.group(2)) - 1
            extra = int(m.group(3))
            hold_time = hold_bar * ms_per_bar + hold_beat * (ms_per_bar // 4)
            if event.time_ms >= hold_time:
                event.time_ms += extra

        # "ritardando X% over N beats"
        m = re.search(r"ritardando (\d+)%.*?(\d+)\s*beats?", rubato)
        if m:
            pct = float(m.group(1)) / 100
            n_beats = int(m.group(2))
            window = n_beats * (ms_per_bar // 4)
            # 只对乐段最后 window 区域渐慢
            phrase_start = phrase.get("_start_ms", 0)
            phrase_dur = phrase.get("_duration_ms", ms_per_bar * 4)
            if phrase_dur > 0:
                pos = (event.time_ms - phrase_start) / phrase_dur
                if pos > (1.0 - window / phrase_dur):
                    factor = (pos - (1.0 - window / phrase_dur)) / (window / phrase_dur)
                    event.time_ms = int(event.time_ms * (1 + pct * factor))

        return event

    # ====== dynamics ======

    def _apply_dynamics(self, event: NoteEvent, phrase: dict) -> NoteEvent:
        dynamics = phrase.get("dynamics", "")
        if not dynamics:
            return event

        # "pp" 或 "mf" 等单一等级
        single = re.match(r"^p{1,3}$|^mp$|mf$|^f{1,3}$", dynamics.strip())
        if single:
            event.velocity = _pick_dynamics(dynamics.strip())
            return event

        # "pp → mp" 渐变
        m = re.match(r"(p{1,3}|mp|mf|f{1,3})\s*→\s*(p{1,3}|mp|mf|f{1,3})", dynamics)
        if m:
            start_lvl = m.group(1)
            end_lvl = m.group(2)
            start_v = _pick_dynamics(start_lvl)
            end_v = _pick_dynamics(end_lvl)
            phrase_dur = phrase.get("_duration_ms", 4000)
            if phrase_dur > 0:
                pos = (event.time_ms - phrase.get("_start_ms", 0)) / phrase_dur
                pos = max(0, min(1, pos))
                event.velocity = int(start_v + (end_v - start_v) * pos)
            return event

        return event

    # ====== moments ======

    def _apply_moments(self, event: NoteEvent, phrase: dict) -> NoteEvent:
        moments = phrase.get("moments", [])
        for m in moments:
            if m.get("pitch") == event.pitch:
                if "velocity_override" in m:
                    event.velocity = m["velocity_override"]
        return event

    # ====== jitter ======

    def _apply_jitter(self, event: NoteEvent, rand_cfg: dict) -> NoteEvent:
        v_jitter = rand_cfg.get("velocity_jitter", 0)
        t_jitter = rand_cfg.get("timing_jitter_ms", 0)
        if v_jitter:
            event.velocity += random.randint(-v_jitter, v_jitter)
        if t_jitter:
            event.time_ms += random.randint(-t_jitter, t_jitter)
        return event

    def _clamp(self, event: NoteEvent) -> NoteEvent:
        event.velocity = max(1, min(127, event.velocity))
        event.time_ms = max(0, event.time_ms)
        return event
