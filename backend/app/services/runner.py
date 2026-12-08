"""Session runner: owns the background event loop that drives Playwright.

Playwright's async API needs a long-lived event loop. Requests run on FastAPI's
loop, so the runner keeps its own loop in a daemon thread. API endpoints call
the control methods (pause, resume, stop, takeover, approve), which only set
flags or resolve futures on that loop, so they return immediately.
"""

from __future__ import annotations

import asyncio
import logging
import threading
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import urlsplit

from fastapi import HTTPException, status
from sqlalchemy import func, select

from app.agents.workflow import RunContext, RunControl, build_graph
from app.browser import explorer, snapshot
from app.browser.automation import browser_manager
from app.core.config import settings
from app.core.database import SessionLocal
from app.models.config import ApprovalRequest, ExecutionEvent
from app.models.session import TestSession
from app.security.redaction import redact_text, redact_url
from app.security.url_policy import host_allowed
from app.services.events import EventWriter, writer_for
from app.services.frames import LIVE_FRAME_INTERVAL_SECONDS, stream_frames
from app.services.sessions import plan_ids

logger = logging.getLogger(__name__)

ACTIVE_STATUSES = {"running", "paused", "takeover", "awaiting_approval"}
INPUT_KINDS = {"click", "dblclick", "type", "key", "scroll", "navigate", "back", "forward", "reload"}


@dataclass
class LiveBrowser:
    """A browser kept open for the user between runs (interactive mode)."""

    session_pk: int
    allowed_hosts: List[str]
    target_url: str
    wake: asyncio.Event = field(default_factory=asyncio.Event)
    last_used: float = field(default_factory=time.monotonic)
    frame_task: Optional[asyncio.Task] = None
    last_allowed_url: Optional[str] = None


class SessionRunner:
    def __init__(self) -> None:
        # Reentrant: start() holds the lock while _ensure_loop() also takes it.
        self._lock = threading.RLock()
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._thread: Optional[threading.Thread] = None
        self._controls: dict[str, RunControl] = {}
        self._live: dict[str, LiveBrowser] = {}
        self._idle_task: Optional[asyncio.Task] = None

    # ------------------------------------------------------------- loop

    def _ensure_loop(self) -> asyncio.AbstractEventLoop:
        with self._lock:
            if self._loop is not None and self._thread is not None and self._thread.is_alive():
                return self._loop
            loop = asyncio.new_event_loop()
            thread = threading.Thread(target=loop.run_forever, name="testpilot-runner", daemon=True)
            thread.start()
            self._loop, self._thread = loop, thread
            return loop

    # ------------------------------------------------------------ queries

    def is_active(self, session_id: str) -> bool:
        return session_id in self._controls

    def active_count(self) -> int:
        return len(self._controls)

    def shutdown(self, browser) -> None:
        """Stop running sessions and close Chromium on the runner's own loop."""
        loop = self._loop
        if loop is None:
            return
        for session_id in list(self._controls):
            control = self._controls.get(session_id)
            if control is not None:
                control.stop_requested = True
        for live in list(self._live.values()):
            if live.frame_task is not None:
                loop.call_soon_threadsafe(live.frame_task.cancel)
        self._live.clear()
        try:
            asyncio.run_coroutine_threadsafe(browser.shutdown(), loop).result(timeout=20)
        except Exception:
            logger.warning("Browser shutdown did not complete cleanly", exc_info=True)
        loop.call_soon_threadsafe(loop.stop)

    def _control(self, session_id: str) -> RunControl:
        control = self._controls.get(session_id)
        if control is None:
            raise HTTPException(status.HTTP_409_CONFLICT, "Session is not running")
        return control

    # ------------------------------------------------------------ lifecycle

    def start(self, session_id: str) -> None:
        with self._lock:
            if session_id in self._controls:
                raise HTTPException(status.HTTP_409_CONFLICT, "Session is already running")
            loop = self._ensure_loop()
            control = RunControl(loop=loop)
            self._controls[session_id] = control
        asyncio.run_coroutine_threadsafe(self._execute(session_id, control), loop)

    async def _execute(self, session_id: str, control: RunControl) -> None:
        db = SessionLocal()
        writer: Optional[EventWriter] = None
        try:
            session = db.scalar(select(TestSession).where(TestSession.session_id == session_id))
            if session is None:
                return
            last_seq = db.scalar(
                select(func.max(ExecutionEvent.sequence_number)).where(
                    ExecutionEvent.test_session_id == session.id
                )
            ) or 0
            writer = EventWriter(db, session.id, session_id, start_sequence=last_seq)
            ctx = RunContext(
                session_pk=session.id,
                session_id=session_id,
                project_id=session.project_id,
                user_id=session.created_by_id,
                target_url=session.target_url,
                case_ids=plan_ids(session),
                db=db,
                control=control,
                artifact_root=Path(settings.artifact_storage_path),
                writer=writer,
                live_browser=session_id in self._live,
            )
            graph = build_graph(ctx)
            await asyncio.wait_for(graph.ainvoke({"session_id": session_id}), timeout=settings.session_timeout_seconds)
        except asyncio.TimeoutError:
            logger.warning("Session %s exceeded the time limit", session_id)
            self._fail(db, session_id, writer, f"Session exceeded the {settings.session_timeout_seconds}s time limit")
        except Exception as exc:  # any unexpected failure ends the session with a clear status
            logger.exception("Session %s failed", session_id)
            self._fail(db, session_id, writer, f"{type(exc).__name__}: {exc}")
        finally:
            with self._lock:
                self._controls.pop(session_id, None)
            live = self._live.get(session_id)
            if live is None:
                await browser_manager.close(session_id)
            else:
                # Interactive mode: keep the browser open for the user and resume live frames.
                live.last_used = time.monotonic()
                handle = browser_manager.get(session_id)
                if handle is not None and (live.frame_task is None or live.frame_task.done()):
                    live.frame_task = asyncio.create_task(
                        stream_frames(session_id, lambda: handle.page, live.wake, LIVE_FRAME_INTERVAL_SECONDS)
                    )
            db.close()

    def _fail(self, db, session_id: str, writer: Optional[EventWriter], message: str) -> None:
        try:
            db.rollback()  # a failed transaction must not block recording the failure
            session = db.scalar(select(TestSession).where(TestSession.session_id == session_id))
            if session is not None:
                session.status = "failed"
                session.execution_status = "finished"
                session.completed_at = datetime.now(timezone.utc)
                db.commit()
            if writer is not None:
                writer.emit("session_failed", {"error": redact_text(message)})
        except Exception:  # pragma: no cover - last-resort logging
            logger.exception("Could not record failure for %s", session_id)

    # ------------------------------------------------------------ controls

    def pause(self, session_id: str) -> None:
        self._control(session_id).paused = True

    def resume(self, session_id: str) -> None:
        self._control(session_id).paused = False

    def takeover(self, session_id: str) -> None:
        self._control(session_id).takeover = True

    def release_control(self, session_id: str) -> None:
        self._control(session_id).takeover = False

    def stop(self, session_id: str) -> None:
        control = self._control(session_id)
        control.stop_requested = True
        control.paused = False
        control.takeover = False
        for future in list(control.approvals.values()):
            control.loop.call_soon_threadsafe(_resolve, future, False)

    def approve(self, session_id: str, request_id: str, approve: bool) -> None:
        control = self._control(session_id)
        future = control.approvals.get(request_id)
        if future is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "No pending approval with that id")
        control.loop.call_soon_threadsafe(_resolve, future, approve)

    # ------------------------------------------------------- live browser
    #
    # Interactive mode: the user opens a browser for a session, drives it from
    # the workspace (click, type, scroll, URL bar), and chat instructions run on
    # that same page. It stays open between runs until closed or idle.

    async def _on_runner_loop(self, coro, timeout: float = 90):
        """Await a coroutine on the runner loop from FastAPI's loop."""
        loop = self._ensure_loop()
        future = asyncio.run_coroutine_threadsafe(coro, loop)
        return await asyncio.wait_for(asyncio.wrap_future(future), timeout=timeout)

    def is_browser_open(self, session_id: str) -> bool:
        return session_id in self._live

    async def open_browser(self, session_id: str, session_pk: int, url: str,
                           allowed_hosts: List[str]) -> Dict[str, Any]:
        return await self._on_runner_loop(self._open_live(session_id, session_pk, url, allowed_hosts))

    async def _open_live(self, session_id: str, session_pk: int, url: str,
                         allowed_hosts: List[str]) -> Dict[str, Any]:
        live = self._live.get(session_id)
        if live is not None:
            live.last_used = time.monotonic()
            handle = browser_manager.get(session_id)
            return {"url": handle.page.url if handle else url, "warning": None}
        handle = await browser_manager.open(session_id)
        live = LiveBrowser(session_pk=session_pk, allowed_hosts=allowed_hosts, target_url=url)
        self._live[session_id] = live
        page = handle.page
        watch = lambda p: p.on("framenavigated", lambda frame: self._on_navigated(session_id, frame))  # noqa: E731
        watch(page)
        handle.page_hooks.append(watch)  # pages the site opens in a new tab are checked too
        warning = None
        if page.url in ("", "about:blank"):
            try:
                await page.goto(url, wait_until="domcontentloaded", timeout=settings.browser_timeout)
            except Exception as exc:  # the site may be down; keep the browser so the user can retry
                warning = f"Could not load {redact_url(url)}: {str(exc).splitlines()[0][:200]}"
        if session_id not in self._controls:  # a running session streams its own frames
            live.frame_task = asyncio.create_task(
                stream_frames(session_id, lambda: handle.page, live.wake, LIVE_FRAME_INTERVAL_SECONDS)
            )
        if self._idle_task is None or self._idle_task.done():
            self._idle_task = asyncio.create_task(self._idle_watch())
        return {"url": page.url, "warning": warning}

    def _on_navigated(self, session_id: str, frame) -> None:
        """Scope enforcement: leave any page outside the project's allowed domains."""
        live = self._live.get(session_id)
        if live is None or frame.parent_frame is not None:
            return
        parts = urlsplit(frame.url)
        if parts.scheme not in ("http", "https"):
            return
        if host_allowed(parts.hostname or "", live.allowed_hosts):
            live.last_allowed_url = frame.url
            return
        asyncio.ensure_future(self._leave_out_of_scope(session_id, frame.url, frame.page))

    async def _leave_out_of_scope(self, session_id: str, url: str, page=None) -> None:
        live = self._live.get(session_id)
        handle = browser_manager.get(session_id)
        if live is None or handle is None:
            return
        context_pages = [p for p in handle.context.pages if not p.is_closed()]
        if page is not None and len(context_pages) > 1 and page is not context_pages[0]:
            # An extra tab went off-site: close it and return to the previous page.
            self._emit(live.session_pk, session_id, "navigation_blocked",
                       {"url": redact_url(url), "message": "A new tab opened outside the project's allowed domains; closed it."})
            try:
                await page.close()
            except Exception:
                pass
            live.wake.set()
            return
        self._emit(live.session_pk, session_id, "navigation_blocked",
                   {"url": redact_url(url), "message": "Outside the project's allowed domains; went back."})
        try:
            await handle.page.goto(live.last_allowed_url or live.target_url, wait_until="domcontentloaded",
                                   timeout=settings.browser_timeout)
        except Exception:
            logger.warning("Could not return to an allowed page for %s", session_id, exc_info=True)
        live.wake.set()

    async def close_browser(self, session_id: str) -> None:
        if session_id in self._controls:
            raise HTTPException(status.HTTP_409_CONFLICT, "Stop the run before closing the browser")
        await self._on_runner_loop(self._close_live(session_id))

    async def _close_live(self, session_id: str) -> None:
        live = self._live.pop(session_id, None)
        if live is not None and live.frame_task is not None:
            live.frame_task.cancel()
        await browser_manager.close(session_id)

    async def _idle_watch(self) -> None:
        while self._live:
            await asyncio.sleep(30)
            now = time.monotonic()
            for session_id, live in list(self._live.items()):
                if session_id in self._controls:
                    live.last_used = now
                    continue
                if now - live.last_used > settings.live_browser_idle_seconds:
                    await self._close_live(session_id)
                    self._emit(live.session_pk, session_id, "browser_closed",
                               {"reason": f"Closed after {settings.live_browser_idle_seconds // 60} min without use"})

    async def browser_input(self, session_id: str, kind: str, **params: Any) -> str:
        """Click, type, scroll or navigate in the session's browser on behalf of the user.

        Allowed when no run is active, or during manual takeover of a run.
        URLs must already be scope-checked by the caller.
        """
        if kind not in INPUT_KINDS:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"Unknown browser action '{kind}'")
        control = self._controls.get(session_id)
        if control is not None and not control.takeover:
            raise HTTPException(status.HTTP_409_CONFLICT,
                                "The agent is running. Press Take over to use the browser, or wait for it to finish.")
        if browser_manager.get(session_id) is None:
            raise HTTPException(status.HTTP_409_CONFLICT, "The browser is not open. Press Open browser first.")
        try:
            return await self._on_runner_loop(self._input(session_id, kind, params), timeout=60)
        except HTTPException:
            raise
        except Exception as exc:
            message = str(exc).splitlines()[0] if str(exc) else type(exc).__name__
            raise HTTPException(status.HTTP_409_CONFLICT, f"Browser action failed: {message}") from exc

    async def _input(self, session_id: str, kind: str, p: Dict[str, Any]) -> str:
        handle = browser_manager.get(session_id)
        if handle is None:
            raise RuntimeError("the browser for this session is not open")
        page = handle.page
        nav_timeout = settings.browser_timeout
        if kind in ("click", "dblclick"):
            if p.get("x") is None or p.get("y") is None:
                raise RuntimeError("click needs x and y")
            await page.mouse.click(float(p["x"]), float(p["y"]), click_count=2 if kind == "dblclick" else 1)
        elif kind == "type":
            await page.keyboard.type(p.get("text") or "")
        elif kind == "key":
            await page.keyboard.press(p.get("key") or "Enter")
        elif kind == "scroll":
            if p.get("x") is not None and p.get("y") is not None:
                await page.mouse.move(float(p["x"]), float(p["y"]))
            await page.mouse.wheel(float(p.get("dx") or 0), float(p.get("dy") or 0))
        elif kind == "navigate":
            await page.goto(p["url"], wait_until="domcontentloaded", timeout=nav_timeout)
        elif kind == "back":
            await page.go_back(wait_until="domcontentloaded", timeout=nav_timeout)
        elif kind == "forward":
            await page.go_forward(wait_until="domcontentloaded", timeout=nav_timeout)
        elif kind == "reload":
            await page.reload(wait_until="domcontentloaded", timeout=nav_timeout)
        if kind in ("navigate", "back", "forward", "reload", "click", "dblclick", "key"):
            await handle.wait_for_idle(max_ms=1500, quiet_ms=250)
        else:
            await page.wait_for_timeout(60)
        page = handle.page  # a click may have opened a new tab
        live = self._live.get(session_id)
        if live is not None:
            live.last_used = time.monotonic()
            live.wake.set()
        return page.url

    async def page_snapshot(self, session_id: str) -> Optional[Dict[str, Any]]:
        """Snapshot of the page open in the session's browser, or None if none is open."""
        async def capture():
            handle = browser_manager.get(session_id)
            return await snapshot.capture(handle.page) if handle else None
        return await self._on_runner_loop(capture(), timeout=30)

    async def snapshot_url(self, url: str) -> Dict[str, Any]:
        """Open a URL in a throwaway isolated context and snapshot it (used to write test cases)."""
        async def capture():
            temp_id = f"snapshot-{uuid.uuid4().hex[:10]}"
            handle = await browser_manager.open(temp_id)
            try:
                await handle.page.goto(url, wait_until="domcontentloaded", timeout=settings.browser_timeout)
                await handle.wait_for_idle(max_ms=4000)  # let client-side apps render
                return await snapshot.capture(handle.page)
            finally:
                await browser_manager.close(temp_id)
        return await self._on_runner_loop(capture(), timeout=settings.browser_timeout / 1000 + 30)

    async def discover_modules(self, session_id: str, expand: bool = True) -> Optional[Dict[str, Any]]:
        """Find the site's navigation (modules and sub-modules) on the page open in the
        session's browser. Collapsed menus are expanded to reveal their items."""
        async def run():
            handle = browser_manager.get(session_id)
            if handle is None:
                return None
            return await explorer.discover(handle, expand=expand)
        return await self._on_runner_loop(run(), timeout=90)

    def _emit(self, session_pk: int, session_id: str, event_type: str, payload: Dict[str, Any]) -> None:
        db = SessionLocal()
        try:
            writer_for(db, session_pk, session_id).emit(event_type, payload)
        except Exception:
            logger.warning("Could not record %s for %s", event_type, session_id, exc_info=True)
        finally:
            db.close()


def _resolve(future: asyncio.Future, value: bool) -> None:
    if not future.done():
        future.set_result(value)


RUNNER = SessionRunner()
