"""Render va boshqa hostinglar uchun health-check server."""

from __future__ import annotations

import asyncio
import logging
import os

from aiohttp import ClientSession, ClientTimeout, web

logger = logging.getLogger("musicbot.health")


async def start_health_server() -> web.AppRunner | None:
    """PORT berilgan bo'lsa, HTTP health-check serverini ishga tushiradi."""
    port = (os.getenv("PORT") or "").strip()
    if not port.isdigit():
        return None

    async def health(request: web.Request) -> web.Response:
        return web.json_response({"ok": True, "service": "musicbot"})

    app = web.Application()
    app.router.add_get("/", health)
    app.router.add_get("/health", health)

    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "0.0.0.0", int(port))
    await site.start()
    logger.info("Health server %s-portda ishga tushdi", port)
    return runner


async def keep_alive() -> None:
    """Render bepul web service uxlab qolmasligi uchun o'zini ping qiladi."""
    base = (os.getenv("RENDER_EXTERNAL_URL") or "").strip().rstrip("/")
    if not base:
        return

    url = f"{base}/health"
    timeout = ClientTimeout(total=30)
    await asyncio.sleep(60)

    while True:
        try:
            async with ClientSession(timeout=timeout) as session:
                async with session.get(url) as response:
                    logger.info("Keep-alive: HTTP %s", response.status)
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.warning("Keep-alive xatosi", exc_info=True)
        await asyncio.sleep(600)
