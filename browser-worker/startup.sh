#!/bin/bash
# Browser worker startup: Xvfb + fluxbox + x11vnc + noVNC + websockify + streaming API

set -e

export DISPLAY=${DISPLAY:-:99}
VNC_PASSWORD=${VNC_PASSWORD:-testpilot}
NO_VNC_PORT=${NO_VNC_PORT:-6080}
VNC_PORT=${VNC_PORT:-5900}

# Start Xvfb virtual display
echo "Starting Xvfb on $DISPLAY..."
Xvfb $DISPLAY -screen 0 1280x720x24 &
sleep 2

# Start window manager
fluxbox &

# Start x11vnc
echo "Starting x11vnc on port $VNC_PORT..."
x11vnc -display $DISPLAY -port $VNC_PORT -forever -nopw -rfbport $VNC_PORT &
sleep 1

# Set VNC password
echo $VNC_PASSWORD | vncpasswd -f > /dev/null 2>&1 || true

# Start websockify for noVNC
echo "Starting websockify on port $NO_VNC_PORT..."
websockify --web /opt/noVNC $NO_VNC_PORT localhost:$VNC_PORT &
sleep 1

# Start streaming API (FastAPI) that bridges Playwright to VNC
echo "Starting streaming API on port 8080..."
cd /app && python -m streaming.server --port 8080 &

# Wait for background processes
wait
