"""Playwright browser management.

One Chromium process is shared by the runner. Each testing session gets its own
browser context, so cookies and storage are isolated between sessions. Console
and network events are captured per session and redacted before they are stored.

Network events are captured on the whole context, so requests made by pages the
site opens in a new tab are recorded too. When the site opens a new tab, it
becomes the session's active page (the live view and the next steps follow it);
when that tab closes, the previous page becomes active again.
"""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

from playwright.async_api import Browser, BrowserContext, Page, Playwright, async_playwright

from app.core.config import settings
from app.security.redaction import redact_text, redact_url

logger = logging.getLogger(__name__)

# Requests that never finish on their own (streams, sockets, polling) must not keep
# "wait until the page is idle" waiting forever.
_LONG_LIVED = ("eventsource", "websocket")


@dataclass
class BrowserSessionHandle:
    session_id: str
    context: BrowserContext
    page: Page
    console_logs: List[Dict[str, Any]] = field(default_factory=list)
    network_logs: List[Dict[str, Any]] = field(default_factory=list)
    page_errors: List[str] = field(default_factory=list)
    viewport: Dict[str, int] = field(default_factory=dict)
    # Pages the site opened in a new tab: {"url", "opened_at", "closed"}.
    popups: List[Dict[str, Any]] = field(default_factory=list)
    inflight: int = 0
    last_network_activity: float = field(default_factory=time.monotonic)
    # Called with each new page (e.g. to attach scope enforcement).
    page_hooks: List[Callable[[Page], None]] = field(default_factory=list)

    async def wait_for_idle(self, max_ms: int = 6000, quiet_ms: int = 500) -> int:
        """Wait until no request is in flight (or the network has been quiet for
        `quiet_ms`), up to `max_ms`. Returns the time waited in ms.

        This replaces fixed sleeps: a fast page continues after ~quiet_ms, a slow
        one gets up to max_ms.
        """
        start = time.monotonic()
        # Give a click or navigation a moment to start its requests.
        await asyncio.sleep(0.12)
        while True:
            now = time.monotonic()
            quiet_for = (now - self.last_network_activity) * 1000
            if (self.inflight <= 0 and quiet_for >= 150) or quiet_for >= quiet_ms:
                break
            if (now - start) * 1000 >= max_ms:
                break
            await asyncio.sleep(0.05)
        return int((time.monotonic() - start) * 1000)


class BrowserManager:
    def __init__(self) -> None:
        self._playwright: Optional[Playwright] = None
        self._browser: Optional[Browser] = None
        self._handles: Dict[str, BrowserSessionHandle] = {}

    async def _ensure_browser(self) -> Browser:
        if self._browser is None or not self._browser.is_connected():
            self._playwright = await async_playwright().start()
            self._browser = await self._playwright.chromium.launch(
                headless=settings.browser_headless,
                args=[
                    "--no-sandbox",
                    "--disable-dev-shm-usage",
                    "--disable-gpu",
                    "--no-first-run",
                    "--disable-background-timer-throttling",
                    "--disable-renderer-backgrounding",
                    "--disable-backgrounding-occluded-windows",
                ],
            )
            logger.info("Chromium launched (headless=%s)", settings.browser_headless)
        return self._browser

    async def open(self, session_id: str, width: int | None = None, height: int | None = None) -> BrowserSessionHandle:
        if session_id in self._handles:
            return self._handles[session_id]
        browser = await self._ensure_browser()
        viewport = {
            "width": width or settings.browser_viewport_width,
            "height": height or settings.browser_viewport_height,
        }
        context = await browser.new_context(viewport=viewport, ignore_https_errors=False)
        context.set_default_timeout(settings.action_timeout)
        page = await context.new_page()
        handle = BrowserSessionHandle(session_id=session_id, context=context, page=page, viewport=viewport)

        def touch() -> None:
            handle.last_network_activity = time.monotonic()

        def on_request(req) -> None:
            touch()
            if req.resource_type not in _LONG_LIVED:
                handle.inflight += 1
            handle.network_logs.append(
                {
                    "type": "request",
                    "method": req.method,
                    "url": redact_url(req.url),
                    "resource_type": req.resource_type,
                    "timestamp": time.time(),
                }
            )

        def on_request_done(req) -> None:
            touch()
            if req.resource_type not in _LONG_LIVED:
                handle.inflight = max(0, handle.inflight - 1)

        def on_request_failed(req) -> None:
            on_request_done(req)
            failure = req.failure or ""
            if "ERR_ABORTED" in failure:  # navigation away cancels pending requests; not a site error
                return
            handle.network_logs.append(
                {
                    "type": "failed",
                    "method": req.method,
                    "url": redact_url(req.url),
                    "resource_type": req.resource_type,
                    "error": redact_text(failure) or "",
                    "timestamp": time.time(),
                }
            )

        def on_response(res) -> None:
            touch()
            handle.network_logs.append(
                {
                    "type": "response",
                    "method": res.request.method,
                    "url": redact_url(res.url),
                    "status": res.status,
                    "resource_type": res.request.resource_type,
                    "timestamp": time.time(),
                }
            )

        def watch_page(p: Page) -> None:
            def on_console(msg) -> None:
                handle.console_logs.append(
                    {
                        "type": msg.type,
                        "text": redact_text(msg.text) or "",
                        "timestamp": time.time(),
                        "location": redact_url(msg.location.get("url", "")) if msg.location else "",
                    }
                )

            p.on("console", on_console)
            p.on("pageerror", lambda exc: handle.page_errors.append(redact_text(str(exc)) or ""))
            for hook in handle.page_hooks:
                try:
                    hook(p)
                except Exception:  # a hook must never break page tracking
                    logger.warning("Page hook failed for %s", session_id, exc_info=True)

        def on_new_page(p: Page) -> None:
            # A link or script opened a new tab: follow it, as a user would.
            record = {"url": "", "opened_at": time.time(), "closed": False, "opener_url": redact_url(handle.page.url)}
            handle.popups.append(record)
            previous = handle.page
            watch_page(p)
            handle.page = p

            def on_load(_=None) -> None:
                record["url"] = redact_url(p.url)

            def on_close(_=None) -> None:
                record["closed"] = True
                if handle.page is p:
                    open_pages = [x for x in context.pages if not x.is_closed() and x is not p]
                    handle.page = previous if not previous.is_closed() else (open_pages[-1] if open_pages else previous)

            p.on("domcontentloaded", on_load)
            p.on("close", on_close)

        context.on("request", on_request)
        context.on("requestfinished", on_request_done)
        context.on("requestfailed", on_request_failed)
        context.on("response", on_response)
        watch_page(page)
        context.on("page", lambda p: on_new_page(p) if p is not page else None)
        self._handles[session_id] = handle
        return handle

    def get(self, session_id: str) -> Optional[BrowserSessionHandle]:
        return self._handles.get(session_id)

    async def close(self, session_id: str) -> None:
        handle = self._handles.pop(session_id, None)
        if handle is not None:
            try:
                await handle.context.close()
            except Exception:  # context may already be gone if the browser crashed
                logger.warning("Failed to close context for %s", session_id, exc_info=True)

    async def shutdown(self) -> None:
        for session_id in list(self._handles):
            await self.close(session_id)
        if self._browser is not None:
            await self._browser.close()
            self._browser = None
        if self._playwright is not None:
            await self._playwright.stop()
            self._playwright = None


browser_manager = BrowserManager()
