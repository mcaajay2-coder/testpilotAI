FROM mcr.microsoft.com/playwright/python:v1.45.0-jammy

WORKDIR /app

# Install VNC, noVNC, websockify, Xvfb
ENV DEBIAN_FRONTEND=noninteractive
ENV TZ=UTC

RUN apt-get update && apt-get install -y \
    xvfb \
    x11vnc \
    fluxbox \
    websockify \
    curl \
    && rm -rf /var/lib/apt/lists/* \
    && curl -sL https://github.com/novnc/noVNC/archive/refs/tags/v1.5.0.tar.gz | tar xz -C /opt/ \
    && mv /opt/noVNC-1.5.0 /opt/noVNC \
    && ln -s /opt/noVNC/vnc.html /opt/noVNC/index.html

# Install Python deps for streaming
COPY streaming/ ./streaming/
RUN pip install --no-cache-dir -r streaming/requirements.txt 2>/dev/null || true

COPY startup.sh ./startup.sh
RUN chmod +x ./startup.sh

EXPOSE 6080 5900 8080

ENV DISPLAY=:99
ENV VNC_PASSWORD=testpilot
ENV NO_VNC_PORT=6080
ENV VNC_PORT=5900

CMD ["./startup.sh"]
