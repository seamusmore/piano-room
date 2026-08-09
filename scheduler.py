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
    duration_ms: int = 0
    meta: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        d = {"t": self.type.replace("note_", "")}  # note_on → on, note_off → off
        if self.type in ("note_on", "note_off"):
            d["n"] = self.pitch
        if self.type == "note_on":
            d["v"] = self.velocity
            d["d"] = self.duration_ms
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
        self._queue: deque[NoteEvent] = deque()
        self._lock = asyncio.Lock()

        self._ws_manager = None
        self._session_id: Optional[str] = None

        # 运行状态
        self._running = False
        self._paused = asyncio.Event()
        self._paused.set()
        self._stopping = False
        self._last_push_time = 0
        self._last_duration = 0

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
        seed_events: 种子乐段（NoteEvent 列表）
        后续可用 feed_phrase 追加。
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
            self._queue.extend(seed_events)

        self._running = True
        self._stopping = False
        self._paused.set()
        self._loop_start = time_mod.monotonic()
        print(f"[SCHED] start_stream: {len(seed_events)} events, sid={session_id}", flush=True)
        for e in seed_events[:5]:
            print(f"[SCHED]   seed: type={e.type} pitch={e.pitch} time_ms={e.time_ms} dur={e.duration_ms}", flush=True)
        self._task = asyncio.create_task(self._event_loop())
        return self._session_id or ""

    async def feed_phrase(self, events) -> int:
        """
        大脑追加一个乐段到队列尾部。
        返回队列总深度。
        可以随时调用，手指会按时间顺序弹。
        """
        async with self._lock:
            self._queue.extend(events)
            depth = len(self._queue)
        return depth

    async def pause(self):
        self._paused.clear()

    async def resume(self):
        self._paused.set()

    async def stop(self):
        """立即停止演奏"""
        self._running = False
        async with self._lock:
            self._queue.clear()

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
        """手指主循环：从队列头部取事件 → 按时间推（同 time_ms 批量弹出）"""
        phrase_start = time_mod.monotonic()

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
                    ev = self._queue[0]
                    elapsed_ms = int((time_mod.monotonic() - phrase_start) * 1000)
                    wait_ms = ev.time_ms - elapsed_ms
                    if wait_ms <= 1:
                        # 批量弹出同一 time_ms 的所有事件
                        target_time = ev.time_ms
                        while self._queue and self._queue[0].time_ms == target_time:
                            batch.append(self._queue.popleft())

            # 推批量事件
            if batch:
                for ev in batch:
                    await self._push_event(ev)
                # 记录最后一批事件的最大 duration_ms
                max_dur = max((ev.duration_ms for ev in batch if ev.type == "note_on"), default=0)
                if max_dur > 0:
                    self._last_duration = max_dur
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

    async def _push_event(self, event: NoteEvent):
        """推送一个事件到浏览器 WS"""
        import time as _t
        _now = _t.monotonic()
        _elapsed = int((_now - getattr(self, '_loop_start', _now)) * 1000)
        print(f"[SCHED] push ev={event.type} pitch={event.pitch} time_ms={event.time_ms} elapsed={_elapsed}ms sid={self._session_id}", flush=True)
        if self._session_id and self._ws_manager:
            await self._ws_manager.push_event(self._session_id, event)
