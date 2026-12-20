"""
piano-room 独立服务入口
=======================

职责: 启动 aiohttp 应用，单端口同时服务 HTTP API + WebSocket。

  HTTP API   :8765  /api/start_stream  /api/phrase  /api/status ...
  WebSocket  :8765  /ws                   （钢琴连接）
  浏览器页面  :8765  /                     （index.html）

用法: python server.py

依赖: aiohttp, asyncio
"""

import asyncio
from aiohttp import web

from api_handler import ApiHandler
from ws_handler import ConnectionManager
from scheduler import Scheduler, NoteEvent
from interpreter import Interpreter
from personality import Personality
from composer import Composer
from chord_theory import ChordTheory
from midi_parser import MidiParser


class PianoServer:
    """钢琴房服务"""

    def __init__(self, port: int = 8768):
        self.port = port
        self.chord_theory = ChordTheory()
        self.personality = Personality()
        self.interpreter = Interpreter()
        self.composer = Composer(self.chord_theory)
        self.ws_manager = ConnectionManager()
        self.scheduler = Scheduler(self.interpreter, self.personality, self.chord_theory)
        self.midi_parser = MidiParser()
        self.api_handler = ApiHandler(
            scheduler=self.scheduler,
            interpreter=self.interpreter,
            personality=self.personality,
            composer=self.composer,
            ws_manager=self.ws_manager,
            midi_parser=self.midi_parser,
            chord_theory=self.chord_theory,
        )

    def build_app(self) -> web.Application:
        app = web.Application()

        # HTTP API 路由
        app.router.add_post("/api/start_stream", self.api_handler.handle_start_stream)
        app.router.add_post("/api/phrase",       self.api_handler.handle_phrase)
        app.router.add_post("/api/close_stream", self.api_handler.handle_close_stream)
        app.router.add_post("/api/pause",        self.api_handler.handle_pause)
        app.router.add_post("/api/stop",         self.api_handler.handle_stop)
        app.router.add_post("/api/reconfig",     self.api_handler.handle_reconfig)
        app.router.add_post("/api/test",         self.api_handler.handle_test)
        app.router.add_post("/api/play_events",  self.api_handler.handle_play_events)
        app.router.add_get("/api/status",        self.api_handler.handle_status)
        app.router.add_get("/api/health",        self.api_handler.handle_health)

        # WebSocket
        app.router.add_get("/ws", self.ws_manager.handle_ws)

        # 静态文件
        app.router.add_get("/", self._handle_index)
        import os
        samples_path = os.path.join(os.path.dirname(__file__), "static", "samples")
        app.router.add_static("/samples", samples_path)
        static_path = os.path.join(os.path.dirname(__file__), "static")
        app.router.add_static("/static", static_path)

        # favicon 消除 404
        app.router.add_get("/favicon.ico", self._handle_favicon)

        return app

    async def start(self):
        app = self.build_app()
        runner = web.AppRunner(app)
        await runner.setup()
        site = web.TCPSite(runner, "0.0.0.0", self.port, reuse_address=True)
        await site.start()
        print(f"🎹 露娜钢琴房已就绪  :{self.port}")

        # 保持事件循环
        await asyncio.Event().wait()

    async def _handle_index(self, request):
        import os
        path = os.path.join(os.path.dirname(__file__), "templates", "index.html")
        return web.FileResponse(path)

    async def _handle_favicon(self, request):
        return web.Response(status=204)


if __name__ == "__main__":
    server = PianoServer()
    asyncio.run(server.start())
