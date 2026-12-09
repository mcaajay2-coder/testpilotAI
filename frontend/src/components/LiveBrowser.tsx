import { useEffect, useRef, useState } from "react"
import { useFrameStore } from "@/stores"
import { api, type BrowserInput } from "@/services/api"
import { useToast } from "@/components/ui/use-toast"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { ArrowLeft, ArrowRight, RotateCw, Globe, X } from "lucide-react"

// The session's real Chromium page, streamed as frames, driven by the user.
//
// Clicks, scrolling, typing and pasting on the frame are sent to the backend in
// order (one request queue), so keystrokes never arrive out of order. Typed text
// is batched briefly so a word is one request, not one per letter.

const SPECIAL_KEYS = new Set([
  "Enter", "Backspace", "Tab", "Escape", "Delete", "ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight",
  "Home", "End", "PageUp", "PageDown",
])

interface Props {
  sessionId: string
  open: boolean
  // True when the user may drive the page: no run is active, or the run is under takeover.
  interactive: boolean
  running: boolean
  targetUrl?: string
  viewportLabel?: string
  onOpen: () => Promise<void>
  onClose: () => Promise<void>
}

export default function LiveBrowser({ sessionId, open, interactive, running, targetUrl, viewportLabel, onOpen, onClose }: Props) {
  const frame = useFrameStore((s) => s.image)
  const frameUrl = useFrameStore((s) => s.url)
  const { toast } = useToast()
  const [address, setAddress] = useState("")
  const [editing, setEditing] = useState(false)
  const [focused, setFocused] = useState(false)
  const [opening, setOpening] = useState(false)
  const imageRef = useRef<HTMLImageElement | null>(null)
  const surfaceRef = useRef<HTMLDivElement | null>(null)
  const queue = useRef<Promise<unknown>>(Promise.resolve())
  const textBuffer = useRef("")
  const flushTimer = useRef<ReturnType<typeof setTimeout> | null>(null)
  const scrollBuffer = useRef({ dx: 0, dy: 0, x: 0, y: 0 })
  const scrollTimer = useRef<ReturnType<typeof setTimeout> | null>(null)
  const lastError = useRef(0)

  useEffect(() => {
    if (!editing) setAddress(frameUrl || targetUrl || "")
  }, [frameUrl, targetUrl, editing])

  const send = (body: BrowserInput) => {
    queue.current = queue.current
      .then(() => api.browserInput(sessionId, body))
      .catch((err: Error) => {
        // One toast per burst of failures, not one per keystroke.
        if (Date.now() - lastError.current > 3000) {
          lastError.current = Date.now()
          toast({ title: "Browser action failed", description: err.message, variant: "destructive" })
        }
      })
    return queue.current
  }

  const flushText = () => {
    if (flushTimer.current) clearTimeout(flushTimer.current)
    flushTimer.current = null
    const text = textBuffer.current
    textBuffer.current = ""
    if (text) send({ kind: "type", text })
  }

  const toViewport = (clientX: number, clientY: number) => {
    const img = imageRef.current
    if (!img) return null
    const rect = img.getBoundingClientRect()
    const x = Math.round((clientX - rect.left) * (img.naturalWidth / rect.width))
    const y = Math.round((clientY - rect.top) * (img.naturalHeight / rect.height))
    if (x < 0 || y < 0 || x > img.naturalWidth || y > img.naturalHeight) return null
    return { x, y }
  }

  const onClick = (e: React.MouseEvent) => {
    surfaceRef.current?.focus()
    if (!interactive) return
    const point = toViewport(e.clientX, e.clientY)
    if (!point) return
    flushText()
    send({ kind: "click", ...point })
  }

  // Wheel over the page scrolls the remote page, never the workspace around it.
  // React registers wheel listeners as passive (preventDefault is ignored), so a
  // native non-passive listener is used. Horizontal wheel/trackpad movement and
  // Shift+wheel scroll sideways (wide tables).
  const wheelHandler = useRef<(e: WheelEvent) => void>(() => undefined)
  wheelHandler.current = (e: WheelEvent) => {
    if (!interactive || !open) return
    const point = toViewport(e.clientX, e.clientY)
    if (!point) return
    e.preventDefault()
    const unit = e.deltaMode === 1 ? 40 : e.deltaMode === 2 ? 600 : 1 // lines / pages -> pixels
    let dx = e.deltaX * unit
    let dy = e.deltaY * unit
    if (e.shiftKey && !dx) {
      dx = dy
      dy = 0
    }
    // Scale from displayed pixels to page pixels, like clicks.
    const img = imageRef.current
    const scale = img ? img.naturalWidth / img.getBoundingClientRect().width : 1
    scrollBuffer.current.dx += dx * scale
    scrollBuffer.current.dy += dy * scale
    scrollBuffer.current.x = point.x
    scrollBuffer.current.y = point.y
    if (scrollTimer.current) return
    scrollTimer.current = setTimeout(() => {
      scrollTimer.current = null
      const { dx: sx, dy: sy, x, y } = scrollBuffer.current
      scrollBuffer.current = { dx: 0, dy: 0, x, y }
      const clamp = (v: number) => Math.round(Math.max(-5000, Math.min(5000, v)))
      if (sx || sy) send({ kind: "scroll", dx: clamp(sx), dy: clamp(sy), x, y })
    }, 100)
  }

  useEffect(() => {
    const el = surfaceRef.current
    if (!el) return
    const listener = (e: WheelEvent) => wheelHandler.current(e)
    el.addEventListener("wheel", listener, { passive: false })
    return () => el.removeEventListener("wheel", listener)
  }, [])

  const onKeyDown = (e: React.KeyboardEvent) => {
    if (!interactive) return
    const mod = e.ctrlKey || e.metaKey
    if (mod && e.key.toLowerCase() === "v") return // let the paste event deliver the text
    if (mod && e.key.length === 1) {
      e.preventDefault()
      flushText()
      send({ kind: "key", key: `Control+${e.key.toLowerCase()}` })
      return
    }
    if (SPECIAL_KEYS.has(e.key)) {
      e.preventDefault()
      flushText()
      send({ kind: "key", key: e.shiftKey && e.key === "Tab" ? "Shift+Tab" : e.key })
      return
    }
    if (e.key.length === 1 && !e.altKey) {
      e.preventDefault()
      textBuffer.current += e.key
      if (flushTimer.current) clearTimeout(flushTimer.current)
      flushTimer.current = setTimeout(flushText, 150)
    }
  }

  const onPaste = (e: React.ClipboardEvent) => {
    if (!interactive) return
    const text = e.clipboardData.getData("text")
    if (!text) return
    e.preventDefault()
    flushText()
    send({ kind: "type", text: text.slice(0, 2000) })
  }

  const go = (e: React.FormEvent) => {
    e.preventDefault()
    setEditing(false)
    if (address.trim()) send({ kind: "navigate", url: address.trim() })
  }

  const openNow = async () => {
    setOpening(true)
    try {
      await onOpen()
    } finally {
      setOpening(false)
    }
  }

  return (
    <div className="space-y-2">
      <div className="flex items-center gap-1">
        <Button type="button" size="icon" variant="ghost" aria-label="Back" disabled={!open || !interactive}
          onClick={() => send({ kind: "back" })}><ArrowLeft className="w-4 h-4" /></Button>
        <Button type="button" size="icon" variant="ghost" aria-label="Forward" disabled={!open || !interactive}
          onClick={() => send({ kind: "forward" })}><ArrowRight className="w-4 h-4" /></Button>
        <Button type="button" size="icon" variant="ghost" aria-label="Reload" disabled={!open || !interactive}
          onClick={() => send({ kind: "reload" })}><RotateCw className="w-4 h-4" /></Button>
        <form onSubmit={go} className="flex-1 flex gap-1">
          <Input aria-label="Address" value={address} disabled={!open || !interactive}
            onFocus={() => setEditing(true)} onBlur={() => setEditing(false)}
            onChange={(e) => setAddress(e.target.value)} className="h-8 text-xs font-mono" />
          <Button type="submit" size="sm" variant="outline" disabled={!open || !interactive}>Go</Button>
        </form>
        {open ? (
          <Button type="button" size="sm" variant="ghost" disabled={running} onClick={() => onClose()}
            title={running ? "Stop the run first" : "Close the browser"}>
            <X className="w-4 h-4 mr-1" /> Close
          </Button>
        ) : (
          <Button type="button" size="sm" onClick={openNow} disabled={opening}>
            <Globe className="w-4 h-4 mr-1" /> {opening ? "Opening…" : "Open browser"}
          </Button>
        )}
      </div>

      <div
        ref={surfaceRef}
        tabIndex={0}
        role="application"
        aria-label="Live browser. Click to focus, then type."
        onKeyDown={onKeyDown}
        onPaste={onPaste}
        onFocus={() => setFocused(true)}
        onBlur={() => { setFocused(false); flushText() }}
        className={`relative rounded border bg-black min-h-[360px] flex items-center justify-center overflow-hidden outline-none ${focused && interactive ? "ring-2 ring-primary" : ""}`}
      >
        {frame ? (
          <div className="relative w-full aspect-video overflow-hidden bg-black">
            <img
              ref={imageRef}
              src={`data:image/jpeg;base64,${frame}`}
              alt="Live browser"
              draggable={false}
              onClick={onClick}
              className={`w-full h-full object-contain select-none ${interactive ? "cursor-pointer" : "cursor-not-allowed"}`}
            />
          </div>
        ) : (
          <div className="p-8 text-center space-y-3">
            <p className="text-sm text-muted-foreground">
              {open ? "Waiting for the first frame…" : "The browser is closed."}
            </p>
            {!open && (
              <Button type="button" onClick={openNow} disabled={opening}>
                <Globe className="w-4 h-4 mr-2" /> {opening ? "Opening…" : `Open ${targetUrl || "the target site"}`}
              </Button>
            )}
          </div>
        )}
        {frame && open && !interactive && (
          <div className="absolute bottom-2 left-2 right-2 rounded bg-background/90 px-3 py-1 text-xs text-center">
            The agent is using the browser. Press <b>Take over</b> to control it yourself.
          </div>
        )}
      </div>
      <p className="text-[11px] text-muted-foreground">
        {open
          ? interactive
            ? "Click the page to focus it, then type, paste (Ctrl+V), scroll (Shift+wheel scrolls sideways) and press keys as in a normal browser. Navigate to the page you want, then describe the test in the chat."
            : "Watching the agent. Frames refresh about twice a second."
          : "Open the browser to navigate to the page you want to test."}
        {viewportLabel ? ` · ${viewportLabel}` : ""}
      </p>
    </div>
  )
}
