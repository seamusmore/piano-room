"""
api_handler.py — HTTP API 端点
===============================

职责: 接收大脑（Hermes Agent / 插件）的 HTTP 控制指令。

端点列表:
  POST /start_stream  → 开启流模式，传入首个乐段
  POST /phrase        → 推送下一个乐段
  POST /close_stream  → 收尾
  POST /pause         → 暂停
  POST /stop          → 立即停止
  POST /reconfig      → 动态调整参数
  GET  /status        → 查询状态
  GET  /health        → 健康检查

请求/响应格式请参考方案文档 §三。
"""

import json
import asyncio
from aiohttp import web
from typing import Optional


class ApiHandler:
    """HTTP API 端点处理器"""

    # 当前演奏状态
    class _State:
        state: str = "idle"          # idle | streaming | paused
        session_id: Optional[str] = None
        personality_params: dict = {}
        development_map: Optional[dict] = None

    def __init__(self, scheduler, interpreter, personality, composer, ws_manager,
                 midi_parser=None, chord_theory=None):
        self.scheduler = scheduler
        self.interpreter = interpreter
        self.personality = personality
        self.composer = composer
        self.ws_manager = ws_manager
        self.midi_parser = midi_parser
        self.chord_theory = chord_theory
        self._state = self._State()

    # ========== 流模式 API ==========

    # ---------- helper ----------

    def _dicts_to_events(self, raw: list) -> list:
        """JSON dict 列表 → NoteEvent 列表（原始，未渲染）"""
        from scheduler import NoteEvent
        events = []
        for e in raw:
            ev = NoteEvent(
                type=e.get("type", "note_on"),
                pitch=e.get("pitch", 60),
                velocity=e.get("velocity", 64),
                time_ms=e.get("time_ms", 0),
                hold_ms=e.get("hold_ms", e.get("duration_ms", 500)),
            )
            events.append(ev)
        return events

    def _get_personality(self, body: dict):
        """从请求体创建 Personality，或返回 None（简单场景）"""
        params = body.get("personality_params")
        if params is None:
            return None
        from personality import Personality
        return Personality.from_dict(params)

    async def handle_start_stream(self, request: web.Request):
        """
        POST /start_stream
        请求: {
          "seed_phrase": [NoteEvent...],
          "personality_params": {...},
          "development_map": {...}    // 可选，即兴时传入
          "tempo_scale": 1.0          // 可选，速度缩放（1.0=原速, 0.75=3/4速度）
        }
        响应: {"status": "streaming", "session_id": "..."}
        """
        body = await request.json()

        # 1. 存全局状态
        self._state.personality_params = body.get("personality_params", {})
        self._state.development_map = body.get("development_map")

        # 2. 原始 seed events（不做 interpreter.render，延迟到 scheduler 弹出时渲染）
        raw_seed = body["seed_phrase"]
        seed_events = self._dicts_to_events(raw_seed)
        personality = self._get_personality(body)

        # 2.5 时间偏移：从中间开始弹时，seed 的 events 带绝对时间，
        #     需要减去 start_offset_ms 才能从 0 开始计时
        start_offset_ms = body.get("start_offset_ms", 0)

        # 2.6 tempo_scale: 速度缩放因子，传给 scheduler 在入队时缩放 time_ms/hold_ms
        tempo_scale = body.get("tempo_scale", 1.0)

        # 3. 拿到浏览器 WS session_id
        ws_sid = self.ws_manager.first_session_id
        if not ws_sid:
            return web.json_response(
                {"status": "error", "message": "浏览器还没连上来哦～先打开页面"},
                status=400,
            )

        # 4. 推 start 事件给浏览器（清空日志、重置状态、预热音频线程）
        from scheduler import NoteEvent
        await self.ws_manager.push_event(ws_sid, NoteEvent(type="start", pitch=0, velocity=0, time_ms=0, hold_ms=0))

        # 5. 起流模式，传给调度器（AC 预热在 scheduler._event_loop 内部做，
        #    不阻塞 HTTP 响应，LLM 可立即开始生成 push1）
        sid = await self.scheduler.start_stream(
            seed_events,
            self.ws_manager,
            personality=personality,
            session_id=ws_sid,
            start_offset_ms=start_offset_ms,
            tempo_scale=tempo_scale,
        )

        self._state.state = "streaming"
        self._state.session_id = sid

        return web.json_response({
            "status": "streaming",
            "session_id": sid,
        })

    async def handle_phrase(self, request: web.Request):
        """
        POST /phrase
        请求: {"events": [NoteEvent...], "tempo_scale": 1.0}
        响应: {"status": "buffered", "queue_depth": 1|2}
        """
        body = await request.json()
        raw_events = body["events"]
        events = self._dicts_to_events(raw_events)
        personality = self._get_personality(body)

        # tempo_scale: 与 seed 时一致，scheduler 用它缩放入队时间
        tempo_scale = body.get("tempo_scale", 1.0)

        # 原始 events + personality 直接入队，scheduler 弹出时才渲染（异步化）
        depth = await self.scheduler.feed_phrase(events, personality=personality, tempo_scale=tempo_scale)

        return web.json_response({
            "status": "buffered",
            "queue_depth": depth,
        })

    async def handle_close_stream(self, request: web.Request):
        """
        POST /close_stream
        响应: {"status": "closing"}
        注意：不立刻设 idle。close 只是标记"没有后续乐句了"，
        队列里可能还有音符在弹。等 scheduler 弹完后 /status 会自动反映 idle。
        """
        await self.scheduler.close_stream()
        return web.json_response({"status": "closing"})

    # ========== 控制指令 ==========

    async def handle_pause(self, request: web.Request):
        await self.scheduler.pause()
        self._state.state = "paused"
        return web.json_response({"status": "paused"})

    async def handle_stop(self, request: web.Request):
        await self.scheduler.stop()
        self._state.state = "idle"
        return web.json_response({"status": "stopped"})

    async def handle_reconfig(self, request: web.Request):
        """
        POST /reconfig
        请求: {"tempo": 90, "dynamics": "ff", ...}
        响应: {"status": "reconfigured"}
        """
        body = await request.json()
        if "tempo" in body:
            self._state.personality_params["base_tempo"] = body["tempo"]
        if "dynamics" in body:
            self._state.personality_params["dynamics"] = body["dynamics"]
        # TODO: flash model 补充其他参数更新逻辑

        return web.json_response({"status": "reconfigured"})

    async def handle_status(self, request: web.Request):
        """
        GET /status
        响应: {
          "state": "streaming|paused|idle",
          "buffer_level": 0|1|2,
          "ws_connected": true|false
        }
        state 判定逻辑：
          - paused: 手动暂停
          - streaming: scheduler 正在运行（_running=True）
          - idle: scheduler 未运行或已弹完（_running=False）
        """
        if not self.scheduler._running and self._state.state != "paused":
            self._state.state = "idle"
            self._state.session_id = None
        return web.json_response({
            "state": self._state.state,
            "buffer_level": self.scheduler.buffer_level,
            "ws_connected": self.ws_manager.active_count > 0,
        })

    async def handle_health(self, request: web.Request):
        return web.json_response({"ok": True})

    async def handle_play_events(self, request: web.Request):
        """
        POST /api/play_events
        请求: {
          "events": [{"type":"note_on","pitch":60,"velocity":80,"time_ms":0,"hold_ms":500}, ...],
          "session_id": "..."  // 可选，默认取第一个活跃 WS
        }
        响应: {"status": "streaming", "session_id": "...", "notes": N}
        """
        body = await request.json()
        raw = body["events"]

        sid = body.get("session_id") or self.ws_manager.first_session_id
        if not sid:
            return web.json_response(
                {"status": "error", "message": "浏览器没连上来"},
                status=400,
            )

        # 转成 NoteEvent
        from scheduler import NoteEvent
        events = []
        for e in raw:
            ev = NoteEvent(
                type=e.get("type", "note_on"),
                pitch=e.get("pitch", 60),
                velocity=e.get("velocity", 64),
                time_ms=e.get("time_ms", 0),
                hold_ms=e.get("hold_ms", e.get("duration_ms", 500)),
            )
            events.append(ev)

        # 渲染 + 推送
        personality = self._get_personality(body)
        rendered = self.interpreter.render(events, personality)

        if self._state.state == "streaming":
            await self.scheduler.stop()

        session_id = await self.scheduler.start_stream(
            rendered, self.ws_manager, self.personality, session_id=sid,
        )
        self._state.state = "streaming"
        self._state.session_id = session_id

        return web.json_response({
            "status": "streaming",
            "session_id": session_id,
            "notes": len(events),
        })

    async def handle_test(self, request: web.Request):
        """
        POST /api/test — 冒烟测试: C→G→Am→F 四个和弦各2拍
        """
        from scheduler import NoteEvent
        chords = [
            # C major: C-E-G
            (0,     [(60, 78), (64, 75), (67, 72)]),
            # G major: G-B-D
            (1000,  [(55, 78), (59, 75), (62, 72)]),
            # A minor: A-C-E
            (2000,  [(57, 78), (60, 75), (64, 72)]),
            # F major: F-A-C
            (3000,  [(53, 78), (57, 75), (60, 72)]),
        ]
        events = []
        for start_ms, notes in chords:
            for pitch, vel in notes:
                events.append(NoteEvent(
                    type="note_on", pitch=pitch, velocity=vel,
                    time_ms=start_ms, hold_ms=1000,
                ))

        # 拿到浏览器 WS session_id，否则事件推不出去
        sid = self.ws_manager.first_session_id
        if not sid:
            return web.json_response(
                {"status": "error", "message": "浏览器还没连上来哦～先打开页面"},
                status=400,
            )

        # 如果上次流还在跑，先停掉
        if self._state.state == "streaming":
            await self.scheduler.stop()

        # 原样透传（无 personality）
        session_id = await self.scheduler.start_stream(
            events, self.ws_manager, None, session_id=sid,
        )

        self._state.state = "streaming"
        self._state.session_id = sid

        return web.json_response({
            "status": "streaming",
            "notes": len(events),
            "session_id": sid,
        })
