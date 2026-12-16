from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Callable
from datetime import datetime, timezone
from pathlib import Path

from aiohttp import web

from rtls.events import LiveEventHub
from rtls.registry import (
    AnchorRegistry,
    ConfigurationError,
    RtlsConfiguration,
    configuration_to_dict,
)
from rtls.status import AnchorStatus, AnchorStatusTracker


def create_app(
    clock: Callable[[], datetime] | None = None,
    monotonic_clock: Callable[[], float] | None = None,
    assets_dir: Path | None = None,
    registry: AnchorRegistry | None = None,
    anchor_status: AnchorStatusTracker | None = None,
    live_events: LiveEventHub | None = None,
    diagnostics: Callable[[], dict[str, object]] | None = None,
    on_configuration_replaced: Callable[[RtlsConfiguration], None] | None = None,
) -> web.Application:
    now = clock or (lambda: datetime.now(timezone.utc))
    monotonic_now = monotonic_clock or time.monotonic
    static_files = assets_dir or Path(__file__).parents[2] / "assets"
    app = web.Application()

    async def health(_: web.Request) -> web.Response:
        return web.json_response({"status": "ok", "mode": "rtls-server"})

    async def get_configuration(_: web.Request) -> web.Response:
        if registry is None:
            raise web.HTTPServiceUnavailable(reason="configuration unavailable")
        try:
            return web.json_response(configuration_to_dict(registry.load()))
        except ConfigurationError as error:
            return web.json_response({"error": str(error)}, status=500)

    async def replace_configuration(request: web.Request) -> web.Response:
        if registry is None:
            raise web.HTTPServiceUnavailable(reason="configuration unavailable")
        try:
            candidate = await request.json()
            if not isinstance(candidate, dict):
                raise ConfigurationError("configuration must be a JSON object")
            saved = registry.replace(candidate)
            if anchor_status is not None:
                anchor_status.configure(
                    saved.status.uwb_fresh_seconds,
                    saved.status.keepalive_fresh_seconds,
                )
            if on_configuration_replaced is not None:
                on_configuration_replaced(saved)
            return web.json_response(configuration_to_dict(saved))
        except (ConfigurationError, json.JSONDecodeError) as error:
            return web.json_response({"error": str(error)}, status=400)

    async def get_diagnostics(_: web.Request) -> web.Response:
        if diagnostics is None:
            raise web.HTTPServiceUnavailable(reason="runtime diagnostics unavailable")
        return web.json_response(diagnostics())

    async def clear_latest_positions(_: web.Request) -> web.Response:
        if live_events is None:
            raise web.HTTPServiceUnavailable(reason="live events unavailable")
        live_events.clear_latest_positions()
        return web.json_response({"cleared": True})

    async def get_status(_: web.Request) -> web.Response:
        if registry is None or anchor_status is None:
            raise web.HTTPServiceUnavailable(reason="anchor status unavailable")
        try:
            configuration = registry.load()
        except ConfigurationError as error:
            return web.json_response({"error": str(error)}, status=500)
        observed = anchor_status.snapshot(monotonic_now())
        statuses = {
            anchor.id: observed.get(anchor.id, AnchorStatus.DOWN).value
            for anchor in configuration.anchors
        }
        statuses.update({anchor_id: status.value for anchor_id, status in observed.items()})
        return web.json_response({"anchors": statuses})

    async def index(_: web.Request) -> web.FileResponse:
        return web.FileResponse(
            static_files / "index.html",
            headers={"Cache-Control": "no-cache"},
        )

    async def websocket(request: web.Request) -> web.WebSocketResponse:
        ws = web.WebSocketResponse(heartbeat=20)
        await ws.prepare(request)
        subscription = live_events.subscribe() if live_events is not None else None
        await ws.send_json({"type": "ready", "at": now().isoformat()})
        if live_events is not None:
            for event in live_events.latest_positions():
                await ws.send_json(event)
        try:
            while not ws.closed:
                receive_task = asyncio.create_task(ws.receive())
                event_task = (
                    asyncio.create_task(subscription.queue.get())
                    if subscription is not None
                    else None
                )
                tasks = {receive_task, *(set() if event_task is None else {event_task})}
                done, pending = await asyncio.wait(
                    tasks,
                    timeout=1,
                    return_when=asyncio.FIRST_COMPLETED,
                )
                for task in pending:
                    task.cancel()
                if pending:
                    await asyncio.gather(*pending, return_exceptions=True)
                if not done:
                    await ws.send_json({"type": "heartbeat", "at": now().isoformat()})
                    continue
                if event_task is not None and event_task in done:
                    await ws.send_json(event_task.result())
                if receive_task in done and receive_task.result().type in {
                    web.WSMsgType.CLOSE,
                    web.WSMsgType.CLOSED,
                    web.WSMsgType.ERROR,
                }:
                    break
        except (ConnectionResetError, asyncio.CancelledError):
            pass
        finally:
            if subscription is not None:
                live_events.unsubscribe(subscription)
        return ws

    app.router.add_get("/health", health)
    app.router.add_get("/api/config", get_configuration)
    app.router.add_put("/api/config", replace_configuration)
    app.router.add_get("/api/status", get_status)
    app.router.add_get("/api/diagnostics", get_diagnostics)
    app.router.add_post("/api/positions/clear", clear_latest_positions)
    app.router.add_get("/ws", websocket)
    app.router.add_get("/", index)
    app.router.add_static("/", static_files)
    return app
