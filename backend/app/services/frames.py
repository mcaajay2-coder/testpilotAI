"""Live browser frames.

Frames are published to subscribers as `browser_frame` messages. They are not
persisted: they are transient view data, not evidence. Evidence screenshots are
still saved and recorded as events.

Chromium's screencast is used when available: the browser pushes a JPEG only
when the page changes, which is much faster and lighter than taking a full
screenshot on a timer. Frames are capped at MAX_FPS, and the latest frame is
re-sent every KEEPALIVE_SECONDS so a viewer that joins late sees the page.
If screencast is unavailable, screenshots are taken on a timer instead.

The page to show can be given as a function, so the stream follows the
session's active page when the site opens a new tab.
"""

from __future__ import annotations

import asyncio
import base64
import logging
import time
from datetime import datetime, timezone
from typing import Callable, Optional, Union

from app.websocket.manager import hub

logger = logging.getLogger(__name__)

FRAME_INTERVAL_SECONDS = 1.0
LIVE_FRAME_INTERVAL_SECONDS = 0.5
JPEG_QUALITY = 60
MAX_FPS = 10
KEEPALIVE_SECONDS = 2.0


def _publish(session_id: str, image_b64: str, url: str) -> None:
    hub.publish(session_id, {
        "event_type": "browser_frame",
        "session_id": session_id,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "payload": {"image": image_b64, "url": url},
    })


async def stream_frames(session_id: str, page_source: Union[object, Callable[[], object]],
                        wake: Optional[asyncio.Event] = None,
                        interval: float = FRAME_INTERVAL_SECONDS) -> None:
    """Publish frames until the task is cancelled (or a fixed page closes)."""
    follows_active_page = callable(page_source)
    get_page = page_source if follows_active_page else (lambda: page_source)
    screencast_ok = True
    while True:
        page = get_page()
        if page is None or page.is_closed():
            if not follows_active_page:
                return
            await asyncio.sleep(0.2)
            continue
        if screencast_ok:
            try:
                await _screencast(session_id, page, get_page, wake)
                continue
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                if page.is_closed():
                    continue
                logger.info("Screencast unavailable for %s (%s); using screenshots", session_id, exc)
                screencast_ok = False
        await _poll(session_id, page, get_page, wake, interval)


async def _screencast(session_id: str, page, get_page, wake: Optional[asyncio.Event]) -> None:
    """Stream one page with Chromium's screencast until it closes or stops being active."""
    cdp = await page.context.new_cdp_session(page)
    latest = {"data": None}
    arrived = asyncio.Event()

    def on_frame(params) -> None:
        latest["data"] = params.get("data")
        arrived.set()
        asyncio.ensure_future(_ack(cdp, params.get("sessionId")))

    cdp.on("Page.screencastFrame", on_frame)
    size = page.viewport_size or {"width": 1280, "height": 800}
    await cdp.send("Page.startScreencast", {
        "format": "jpeg", "quality": JPEG_QUALITY,
        "maxWidth": size["width"], "maxHeight": size["height"], "everyNthFrame": 1,
    })
    last_sent = 0.0
    try:
        while get_page() is page and not page.is_closed():
            try:
                await asyncio.wait_for(arrived.wait(), timeout=KEEPALIVE_SECONDS)
            except asyncio.TimeoutError:
                pass
            if wake is not None:
                wake.clear()  # screencast already sends a frame whenever the page changes
            if latest["data"] is None:
                continue
            gap = time.monotonic() - last_sent
            if gap < 1 / MAX_FPS:
                await asyncio.sleep(1 / MAX_FPS - gap)
            arrived.clear()
            _publish(session_id, latest["data"], page.url)
            last_sent = time.monotonic()
    finally:
        try:
            await cdp.send("Page.stopScreencast")
            await cdp.detach()
        except Exception:  # the page may already be closed
            pass


async def _ack(cdp, frame_session_id) -> None:
    try:
        await cdp.send("Page.screencastFrameAck", {"sessionId": frame_session_id})
    except Exception:
        pass


async def _poll(session_id: str, page, get_page, wake: Optional[asyncio.Event], interval: float) -> None:
    """Fallback: a screenshot on a timer, sent at once when `wake` is set."""
    while get_page() is page and not page.is_closed():
        try:
            data = await page.screenshot(type="jpeg", quality=JPEG_QUALITY, timeout=5000)
            _publish(session_id, base64.b64encode(data).decode("ascii"), page.url)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            # The page may be navigating or closing; the next tick will retry.
            logger.warning("Live frame capture failed for %s: %s", session_id, exc)
        if wake is None:
            await asyncio.sleep(interval)
        else:
            try:
                await asyncio.wait_for(wake.wait(), timeout=interval)
            except asyncio.TimeoutError:
                pass
            wake.clear()
