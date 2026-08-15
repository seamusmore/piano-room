"""
scheduler.py — 事件队列调度器（重写）
======================================

架构：
  手指 = 一个不断增长的 FIFO 队列（deque）
  大脑往队列里塞事件，手指从队列头部逐条弹出并推送

手指规则极其简单：
  - 队列里有音符 → 按时间弹
  - 队列为空 → 休息
  - 不等大脑、不等分段、不管什么 chunk

接口不变（兼容旧调用方）：
  sid = await scheduler.start_stream(seed_events, ...)
  depth = await scheduler.feed_phrase(events)
  await scheduler.pause() / resume() / stop() / close_stream()
  level = scheduler.buffer_level
"""

import asyncio
import time as time_mod
from collections import deque
from typing import Optional
from dataclasses import dataclass, field


@dataclass
class NoteEvent:
    type: str
    pitch: int = 0
    velocity: int = 0
    time_ms: int = 0
    hold_ms: int = 0        # 手指按键时长（控制高亮灭灯）
    sustain_ms: int = 0     # 实际发声时长（控制 triggerRelease 时机 = hold_ms + pedal_extend_ms）
    meta: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        d = {"t": self.type.replace("note_", "")}  # note_on → on, note_off → off
        if self.type in ("note_on", "note_off"):
            d["n"] = self.pitch
        if self.type == "note_on":
            d["v"] = self.velocity
            d["h"] = self.hold_ms
            d["s"] = self.sustain_ms
        if self.type == "pedal":
            d["v"] = 1 if self.velocity > 0 else 0
        return d


class Scheduler:
    """
    手指调度器

    脑子（Agent/Luna）调用 start_stream / feed_phrase 往队列里塞事件。
    手指（_event_loop）从队列头部逐条弹出，按 time_ms 精确推送到浏览器。

    队列可以无限增长，大脑推得快、手指弹得慢 → 队列积累。
    大脑推得慢、手指弹得快 → 队列空了就休息。
    大脑可以在任意时刻继续追加事件。
    """

    def __init__(self, interpreter, personality, chord_theory=None):
        self.interpreter = interpreter
        self.personality = personality
        self.chord_theory = chord_theory

        # 手指唯一的工作队列
        # 每个元素是 (NoteEvent, personality) 元组
        # personality 是该事件所属 phrase 的情感参数，弹出时用于渲染
        self._queue: deque = deque()
        self._lock = asyncio.Lock()

        self._ws_manager = None
        self._session_id: Optional[str] = None

        # 运行状态
        self._running = False
        self._paused = asyncio.Event()
        self._paused.set()
        self._stopping = False
        self._last_push_time = 0
        self._last_hold = 0

        # 后台任务
        self._task: Optional[asyncio.Task] = None

    # ========================
    # 大脑调用的 API
    # ========================

    async def start_stream(
        self, seed_events, ws_manager, personality=None, session_id=None,
    ) -> str:
        """
        大脑启动一次演奏。
        seed_events: 种子乐段（NoteEvent 列表，原始未渲染）
        后续可用 feed_phrase 追加。
        personality 随事件存入队列，_event_loop 弹出时才渲染（异步化）。
        """
        # 防重入
        if self._task and not self._task.done():
            self._running = False
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass

        if personality:
            self.personality = personality
        self._ws_manager = ws_manager
        self._session_id = session_id
        self._last_push_time = 0

        async with self._lock:
            self._queue.clear()
            # 每个事件附带当前 personality，弹出时渲染
            for ev in seed_events:
                self._queue.append((ev, self.personality))

        self._running = True
        self._stopping = False
        self._paused.set()
        self._loop_start = time_mod.monotonic()
        print(f"[SCHED] start_stream: {len(seed_events)} events, sid={session_id}", flush=True)
        for e in seed_events[:5]:
            print(f"[SCHED]   seed: type={e.type} pitch={e.pitch} time_ms={e.time_ms} hold={e.hold_ms}", flush=True)
        self._task = asyncio.create_task(self._event_loop())
        return self._session_id or ""

    async def feed_phrase(self, events, personality=None) -> int:
        """
        大脑追加一个乐段到队列尾部。
        events: 原始 NoteEvent 列表（未经 interpreter 渲染）
        personality: 该 phrase 的情感参数（可选，不传则用 scheduler 默认）
        返回队列总深度。
        personality 随事件存入队列，_event_loop 弹出时才渲染——push 立即返回，不等渲染。
        """
        p = personality if personality else self.personality
        async with self._lock:
            for ev in events:
                self._queue.append((ev, p))
            depth = len(self._queue)
        return depth

    async def pause(self):
        self._paused.clear()

    async def resume(self):
        self._paused.set()

    async def stop(self):
        """立即停止演奏：清队列 + 通知前端释放所有音符"""
        self._running = False
        async with self._lock:
            self._queue.clear()
        # 通知前端立即停止（releaseAll 清空 AudioContext 已调度的音符）
        if self._session_id and self._ws_manager:
            await self._push_event(NoteEvent(type="stop"))

    async def close_stream(self):
        """收尾：标记停止，队列空后自动结束"""
        self._stopping = True

    @property
    def buffer_level(self) -> int:
        """队列中剩余事件数"""
        return len(self._queue)

    # ========================
    # 手指内部循环
    # ========================

    async def _event_loop(self):
        """手指主循环：从队列头部取事件 → 渲染(personality加工) → 按时间推"""
        # AC 预热：浏览器收到 start 事件后音频线程爬坡需要 1~2 秒，
        # 在这里 sleep 1.5s 再开始弹，不阻塞 HTTP 响应（LLM 可立即生成 push1）
        await asyncio.sleep(1.5)
        phrase_start = time_mod.monotonic()
        self._loop_start = time_mod.monotonic()

        while self._running:
            # 暂停检查
            if not self._paused.is_set():
                await asyncio.sleep(0.01)
                continue

            # 检查队列
            batch = []
            wait_ms = 10  # 默认轮询间隔
            async with self._lock:
                if self._queue:
                    ev, _personality = self._queue[0]
                    elapsed_ms = int((time_mod.monotonic() - phrase_start) * 1000)
                    wait_ms = ev.time_ms - elapsed_ms
                    if wait_ms <= 1:
                        # 批量弹出同一 time_ms 的所有事件
                        target_time = ev.time_ms
                        while self._queue and self._queue[0][0].time_ms == target_time:
                            batch.append(self._queue.popleft())

            # 推批量事件
            if batch:
                for raw_ev, p in batch:
                    # 弹出时渲染：personality 加工 + sustain_ms 计算
                    rendered = self._render_event(raw_ev, p)
                    await self._push_event(rendered)
                # 记录最后一批事件的最大 hold_ms
                max_hold = max((ev.hold_ms for ev, _ in batch if ev.type == "note_on"), default=0)
                if max_hold > 0:
                    self._last_hold = max_hold
                continue
            elif self._queue and wait_ms > 1:
                await asyncio.sleep(wait_ms / 1000)
                continue

            # 队列空
            if self._stopping:
                await self._push_event(NoteEvent(type="end"))
                self._running = False
                break

            await asyncio.sleep(0.01)

    def _render_event(self, raw_event: NoteEvent, personality) -> NoteEvent:
        """弹出时渲染：personality 加工 + sustain_ms 计算"""
        if personality is None:
            # 无 personality → 原样返回，sustain_ms = hold_ms
            ev = NoteEvent(
                type=raw_event.type, pitch=raw_event.pitch,
                velocity=raw_event.velocity, time_ms=raw_event.time_ms,
                hold_ms=raw_event.hold_ms, sustain_ms=raw_event.hold_ms,
            )
            return ev

        # personality 加工（velocity/time_ms 修饰）
        ev = NoteEvent(
            type=raw_event.type, pitch=raw_event.pitch,
            velocity=raw_event.velocity, time_ms=raw_event.time_ms,
            hold_ms=raw_event.hold_ms,
        )
        ev = personality.apply(ev)

        # sustain_ms = hold_ms + pedal_extend_ms
        pedal_extend = personality.pedal_extend_ms
        ev.sustain_ms = ev.hold_ms + pedal_extend

        return ev

    async def _push_event(self, event: NoteEvent):
        """推送一个事件到浏览器 WS"""
        import time as _t
        _now = _t.monotonic()
        _elapsed = int((_now - getattr(self, '_loop_start', _now)) * 1000)
        print(f"[SCHED] push ev={event.type} pitch={event.pitch} time_ms={event.time_ms} elapsed={_elapsed}ms sid={self._session_id}", flush=True)
        if self._session_id and self._ws_manager:
            await self._ws_manager.push_event(self._session_id, event)
