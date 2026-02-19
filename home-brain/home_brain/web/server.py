"""aiohttp web server with WebSocket hub and static file serving."""

from __future__ import annotations

import asyncio
import json
import logging
from pathlib import Path
from typing import TYPE_CHECKING

import aiohttp
from aiohttp import web

from .api import build_routes

if TYPE_CHECKING:
    from ..config import Config
    from ..rooms.state import RoomState
    from ..thermal.model import BuildingThermalModel
    from ..weather.cache import ForecastCache
    from .history import CycleHistory

log = logging.getLogger(__name__)

STATIC_DIR = Path(__file__).parent.parent / "static"


class WebServer:
    """Dashboard web server with WebSocket push."""

    def __init__(
        self,
        config: Config,
        history: CycleHistory,
        thermal_model: BuildingThermalModel | None = None,
        room_states: list[RoomState] | None = None,
        weather_cache: ForecastCache | None = None,
    ) -> None:
        self.config = config
        self.history = history
        self.thermal_model = thermal_model
        self.room_states = room_states or []
        self.weather_cache = weather_cache
        self.ws_clients: set[web.WebSocketResponse] = set()
        self.cycle_trigger = asyncio.Event()
        self._runner: web.AppRunner | None = None

    async def start(self) -> None:
        app = web.Application()

        # API routes
        routes = build_routes(
            self.config, self.history, self.ws_clients, self.cycle_trigger,
            thermal_model=self.thermal_model,
            room_states=self.room_states,
            weather_cache=self.weather_cache,
        )
        app.add_routes(routes)

        # WebSocket endpoint
        app.router.add_get("/ws", self._ws_handler)

        # Static files
        if STATIC_DIR.is_dir():
            app.router.add_get("/", self._index_handler)
            app.router.add_get("/control", self._control_handler)
            app.router.add_get("/thermal", self._thermal_handler)
            app.router.add_get("/config", self._config_handler)
            app.router.add_static("/css", STATIC_DIR / "css")
            app.router.add_static("/js", STATIC_DIR / "js")
            dist_dir = STATIC_DIR / "dist"
            if dist_dir.is_dir():
                app.router.add_static("/dist", dist_dir)
        else:
            log.warning("Static dir not found: %s", STATIC_DIR)

        self._runner = web.AppRunner(app, access_log=None)
        await self._runner.setup()

        port = self.config.web_port
        site = web.TCPSite(self._runner, "0.0.0.0", port)
        await site.start()
        log.info("Web dashboard running on http://0.0.0.0:%d", port)

    async def stop(self) -> None:
        # Close all WebSocket connections
        for ws in list(self.ws_clients):
            await ws.close()
        self.ws_clients.clear()

        if self._runner:
            await self._runner.cleanup()

    async def broadcast(self, message: dict) -> None:
        """Push a JSON message to all connected WebSocket clients."""
        if not self.ws_clients:
            return
        text = json.dumps(message)
        closed = []
        for ws in list(self.ws_clients):
            try:
                await ws.send_str(text)
            except (ConnectionResetError, RuntimeError):
                closed.append(ws)
        for ws in closed:
            self.ws_clients.discard(ws)

    async def _index_handler(self, request: web.Request) -> web.FileResponse:
        return web.FileResponse(STATIC_DIR / "index.html")

    async def _control_handler(self, request: web.Request) -> web.FileResponse:
        return web.FileResponse(STATIC_DIR / "control.html")

    async def _thermal_handler(self, request: web.Request) -> web.FileResponse:
        return web.FileResponse(STATIC_DIR / "thermal.html")

    async def _config_handler(self, request: web.Request) -> web.FileResponse:
        return web.FileResponse(STATIC_DIR / "config.html")

    async def _ws_handler(self, request: web.Request) -> web.WebSocketResponse:
        ws = web.WebSocketResponse()
        await ws.prepare(request)

        self.ws_clients.add(ws)
        log.debug("WebSocket client connected (%d total)", len(self.ws_clients))

        # Send current state immediately on connect
        snap = self.history.latest()
        if snap is not None:
            await ws.send_str(json.dumps({"type": "cycle", **snap}))

        try:
            async for msg in ws:
                if msg.type == aiohttp.WSMsgType.TEXT:
                    # Client can send ping or config requests
                    pass
                elif msg.type == aiohttp.WSMsgType.ERROR:
                    break
        finally:
            self.ws_clients.discard(ws)
            log.debug("WebSocket client disconnected (%d remaining)", len(self.ws_clients))

        return ws
