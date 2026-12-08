/// <reference types="vite/client" />
import { useSessionStore, useFrameStore } from "@/stores"
import { useAuthStore } from "@/stores/auth"

// The backend serves the socket under the /api prefix: /api/ws/sessions/{id}?after=N
const WS_URL = import.meta.env.VITE_WS_URL || "ws://localhost:8000/api/ws"

/**
 * One live socket per open session view.
 *
 * - connect() starts from sequence 0, so a freshly mounted view replays the whole history.
 * - Automatic reconnects resume after the last sequence received, so nothing is shown twice.
 * - Handlers of a replaced or closed socket are ignored, so React's double mount in
 *   development cannot leave extra sockets reconnecting in the background.
 */
export class SessionWebSocket {
  private ws: WebSocket | null = null
  private sessionId: string | null = null
  private lastSequence = 0
  private reconnectAttempts = 0
  private reconnectTimer: ReturnType<typeof setTimeout> | null = null
  private readonly maxReconnect = 5

  connect(sessionId: string) {
    this.disconnect()
    this.sessionId = sessionId
    this.lastSequence = 0
    this.reconnectAttempts = 0
    this.open()
  }

  disconnect() {
    if (this.reconnectTimer) {
      clearTimeout(this.reconnectTimer)
      this.reconnectTimer = null
    }
    const socket = this.ws
    this.ws = null
    this.sessionId = null
    if (socket) {
      socket.onopen = null
      socket.onmessage = null
      socket.onclose = null
      socket.onerror = null
      socket.close()
    }
  }

  private open() {
    const sessionId = this.sessionId
    const token = useAuthStore.getState().token
    if (!sessionId || !token) return
    // The token goes in the first message, not the URL, so it never lands in server access logs.
    const url = `${WS_URL}/sessions/${sessionId}?after=${this.lastSequence}`
    const socket = new WebSocket(url)
    this.ws = socket

    socket.onopen = () => {
      if (socket !== this.ws) return
      this.reconnectAttempts = 0
      socket.send(JSON.stringify({ type: "auth", token }))
    }
    socket.onmessage = (event) => {
      if (socket !== this.ws) return
      try {
        const msg = JSON.parse(event.data)
        if (msg.event_type === "heartbeat") return
        if (msg.event_type === "browser_frame") {
          useFrameStore.getState().setFrame(msg.payload.image, msg.payload.url)
          return
        }
        if (typeof msg.sequence_number === "number") {
          if (msg.sequence_number <= this.lastSequence) return
          this.lastSequence = msg.sequence_number
        }
        useSessionStore.getState().addEvent(msg)
      } catch (e) {
        console.error("Failed to parse WS message", e)
      }
    }
    socket.onclose = (event) => {
      if (socket !== this.ws) return
      this.ws = null
      // 1008 = policy violation (bad token or wrong session): retrying cannot help.
      if (event.code === 1008 || this.reconnectAttempts >= this.maxReconnect) return
      this.reconnectAttempts++
      this.reconnectTimer = setTimeout(() => {
        this.reconnectTimer = null
        if (this.sessionId === sessionId) this.open()
      }, 1000 * this.reconnectAttempts)
    }
    socket.onerror = () => {
      // onclose follows and handles the retry.
    }
  }
}

export const sessionWS = new SessionWebSocket()
