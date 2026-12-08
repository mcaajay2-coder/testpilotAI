"""WebSocket endpoint for live session events and browser frames.

Connect to /api/ws/sessions/{session_id}?after=<sequence>, then send the token as
the first message: {"type": "auth", "token": "<jwt>"}. The token is not put in the
URL, because URLs end up in access logs and the requirements forbid tokens in logs.

After authentication the server subscribes first, then replays persisted events
with sequence_number > after, then streams live events. Live events already sent
during replay are skipped, so the client sees each sequence number once. Browser
frames are transient and are not persisted or sequenced.
"""

import asyncio

from fastapi import APIRouter, Query, WebSocket, WebSocketDisconnect, status
from sqlalchemy import select

from app.core.database import SessionLocal
from app.core.dependencies import user_from_token
from app.models.session import TestSession
from app.services.events import load_events
from app.websocket.manager import hub

router = APIRouter(prefix="/ws", tags=["websocket"])

HEARTBEAT_SECONDS = 20
AUTH_TIMEOUT_SECONDS = 10


async def _authenticate(websocket: WebSocket, db, session_id: str):
    """Read the auth message and return the session row, or None after closing the socket."""
    try:
        message = await asyncio.wait_for(websocket.receive_json(), timeout=AUTH_TIMEOUT_SECONDS)
        if not isinstance(message, dict) or message.get("type") != "auth":
            raise ValueError("first message must be an auth message")
        user = user_from_token(str(message.get("token", "")), db)
    except (asyncio.TimeoutError, WebSocketDisconnect):
        return None
    except Exception:
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION)
        return None
    session = db.scalar(select(TestSession).where(TestSession.session_id == session_id))
    if session is None or session.project.organization_id != user.organization_id:
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION)
        return None
    return session


@router.websocket("/sessions/{session_id}")
async def session_events(
    websocket: WebSocket,
    session_id: str,
    after: int = Query(0, ge=0),
):
    db = SessionLocal()
    try:
        await websocket.accept()
        session = await _authenticate(websocket, db, session_id)
        if session is None:
            return
        session_pk = session.id

        entry = hub.subscribe(session_id)
        last_sent = after
        try:
            for event in load_events(db, session_pk, session_id, after=after, limit=2000):
                await websocket.send_json(event)
                last_sent = event["sequence_number"]
            queue = entry[1]
            while True:
                try:
                    event = await asyncio.wait_for(queue.get(), timeout=HEARTBEAT_SECONDS)
                except asyncio.TimeoutError:
                    await websocket.send_json({"event_type": "heartbeat", "session_id": session_id})
                    continue
                if event.get("event_type") == "browser_frame":
                    await websocket.send_json(event)
                    continue
                if event["sequence_number"] <= last_sent:
                    continue
                last_sent = event["sequence_number"]
                await websocket.send_json(event)
        except WebSocketDisconnect:
            pass
        finally:
            hub.unsubscribe(session_id, entry)
    finally:
        db.close()
