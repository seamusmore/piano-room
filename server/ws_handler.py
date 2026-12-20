"""
ws_handler.py — WebSocket 连接管理
==================================

职责: 管理浏览器 WebSocket 会话，提供推流接口。

接口:
  sid = await ws_manager.register(ws)      # 注册浏览器连接
  await ws_manager.push_event(sid, event)  # 推单个 NoteEvent
  await ws_manager.push_json(sid, data)    # 推任意 JSON
  await ws_manager.unregister(sid)         # 注销连接
  count = ws_manager.active_count          # 活跃连接数
  ws_manager.sessions                     # dict[sid, WS] 供 scheduler 使用
"""

import asyncio
from uuid import uuid4
from aiohttp import web, WSMsgType
from scheduler import NoteEvent


class ConnectionManager:
    """管理浏览器 WebSocket 连接"""

    def __init__(self):
        self.sessions: dict[str, web.WebSocketResponse] = {}
        self._lock = asyncio.Lock()

    async def register(self, ws: web.WebSocketResponse) -> str:
        """注册新连接，返回 session_id"""
        sid = str(uuid4())
        async with self._lock:
            self.sessions[sid] = ws
        return sid

    async def unregister(self, sid: str):
        """注销连接"""
        async with self._lock:
            ws = self.sessions.pop(sid, None)
        if ws and not ws.closed:
            await ws.close()

    async def push_event(self, sid: str, event: NoteEvent):
        """推一个 NoteEvent 到指定浏览器"""
        ws = self.sessions.get(sid)
        if ws and not ws.closed:
            await ws.send_json(event.to_dict())

    async def push_json(self, sid: str, data: dict):
        """推任意 JSON 到指定浏览器"""
        ws = self.sessions.get(sid)
        if ws and not ws.closed:
            await ws.send_json(data)

    async def handle_ws(self, request):
        """WebSocket 握手 — 浏览器连接入口"""
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        sid = await self.register(ws)

        try:
            async for msg in ws:
                if msg.type == WSMsgType.TEXT:
                    # 浏览器上行消息（保留: 观众反馈、击掌等）
                    pass
                elif msg.type == WSMsgType.ERROR:
                    break
        except asyncio.CancelledError:
            pass
        finally:
            await self.unregister(sid)

        return ws

    @property
    def active_count(self) -> int:
        return sum(1 for ws in self.sessions.values() if not ws.closed)

    @property
    def first_session_id(self) -> str | None:
        """返回第一个活跃连接的 session_id"""
        for sid, ws in self.sessions.items():
            if not ws.closed:
                return sid
        return None
