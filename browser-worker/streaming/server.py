"""Streaming server for browser worker - bridges Playwright to VNC/noVNC."""

import asyncio
import logging
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.staticfiles import StaticFiles
from fastapi.responses import HTMLResponse
import uvicorn
import argparse

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

app = FastAPI(title="TestPilot Browser Worker Streaming")

# Serve noVNC static files
app.mount("/vnc", StaticFiles(directory="/opt/noVNC", html=True), name="novnc")

@app.get("/")
async def root():
    return HTMLResponse(content="""
    <html><body>
    <h2>TestPilot Browser Worker</h2>
    <p>noVNC: <a href="/vnc/">/vnc/</a></p>
    <p>WebSocket streaming: ws://localhost:8080/stream/{session_id}</p>
    </body></html>
    """)

@app.websocket("/stream/{session_id}")
async def stream(websocket: WebSocket, session_id: str):
    await websocket.accept()
    logger.info(f"Stream connected for session {session_id}")
    try:
        while True:
            data = await websocket.receive_text()
            # Echo - actual frame relay would go here
            await websocket.send_text(data)
    except WebSocketDisconnect:
        logger.info(f"Stream disconnected for session {session_id}")

@app.get("/health")
async def health():
    return {"status": "ok"}

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8080)
    args = parser.parse_args()
    uvicorn.run(app, host="0.0.0.0", port=args.port)
