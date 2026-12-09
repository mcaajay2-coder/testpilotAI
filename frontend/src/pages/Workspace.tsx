import { useEffect, useMemo, useRef, useState } from "react"
import { Link, useParams, useSearchParams } from "react-router-dom"
import { useFrameStore, useSessionStore } from "@/stores"
import { api } from "@/services/api"
import { sessionWS } from "@/services/websocket"
import { useToast } from "@/components/ui/use-toast"
import LiveBrowser from "@/components/LiveBrowser"
import { Button } from "@/components/ui/button"
import { Textarea } from "@/components/ui/textarea"
import { Badge } from "@/components/ui/badge"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { Play, Pause, Square, Hand, Download, Code2, Send, Trash2 } from "lucide-react"

// Live view of one testing session. Everything shown comes from the backend:
// persisted events (replayed on connect, then streamed), live browser frames,
// and the session API. Nothing is simulated.
//
// Flow: open the browser, navigate to the page to test, describe the test in the
// chat. The agent reads the page, plans test cases, and runs them in this browser.

interface SessionEvent {
  event_id: string
  sequence_number: number
  event_type: string
  timestamp: string
  payload: any
}

const ACTIVE = ["running", "paused", "takeover"]
const FINAL_STATES = ["completed", "stopped", "failed"]
const SESSION_LEVEL = [
  "session_started", "agent_paused", "agent_resumed", "manual_control_enabled", "approval_required",
  "session_completed", "execution_cancelled", "session_failed", "report_generated",
  "browser_opened", "browser_closed",
]
const CHAT_EVENTS = [
  "user_message", "agent_message", "plan_generated", "browser_opened", "browser_closed", "navigation_blocked",
  "test_case_completed", "session_completed", "execution_cancelled", "session_failed", "report_generated",
]

function verdictVariant(status: string): "default" | "secondary" | "destructive" | "outline" {
  if (status === "PASS") return "default"
  if (status === "FAIL") return "destructive"
  return "secondary"
}

function Evidence({ sessionId, file }: { sessionId: string; file: string }) {
  const [src, setSrc] = useState<string | null>(null)
  useEffect(() => {
    let url: string | null = null
    api.screenshotUrl(sessionId, file).then((u) => {
      url = u
      setSrc(u)
    }).catch(() => setSrc(null))
    return () => {
      if (url) URL.revokeObjectURL(url)
    }
  }, [sessionId, file])
  if (!src) return <div className="h-24 flex items-center justify-center text-xs text-muted-foreground border rounded">{file}</div>
  return <img src={src} alt={`Evidence ${file}`} className="rounded border max-h-48 object-contain bg-black" />
}

function ChatLine({ e, aiMissing }: { e: SessionEvent; aiMissing: boolean }) {
  const p = e.payload || {}
  switch (e.event_type) {
    case "user_message":
      return <div className="ml-8 rounded-lg bg-primary/15 p-2 whitespace-pre-wrap break-words">{p.text}</div>
    case "plan_generated":
      return (
        <div className="mr-8 rounded-lg border p-2 text-xs">
          Plan: {p.count} test case(s)
          <ul className="list-disc ml-4">{(p.titles || []).map((t: string, i: number) => <li key={i}>{t}</li>)}</ul>
        </div>
      )
    case "agent_message":
      return (
        <div className={`mr-8 rounded-lg border p-2 whitespace-pre-wrap break-words ${p.error ? "border-red-500" : ""} ${
          p.review ? (p.complete ? "border-green-500 bg-green-500/5" : "border-yellow-500 bg-yellow-500/5") : ""}`}>
          {p.review && <div className="text-xs font-semibold mb-1">Task check</div>}
          {p.text}
          {p.error && aiMissing && (
            <div className="mt-1"><Link to="/settings/ai" className="underline text-primary text-xs">Open AI Settings</Link></div>
          )}
          {p.error && !aiMissing && String(p.text).includes("AI Settings") && (
            <div className="mt-1"><Link to="/settings/ai" className="underline text-primary text-xs">Open AI Settings</Link></div>
          )}
        </div>
      )
    case "test_case_completed":
      return (
        <div className="mr-8 flex items-start gap-2 text-xs">
          <Badge variant={verdictVariant(p.status)}>{p.status}</Badge>
          <span className="text-muted-foreground break-words">{p.test_case_id}: {p.actual}</span>
        </div>
      )
    case "session_completed":
      return <p className="text-xs text-center text-muted-foreground">Run finished: {p.passed} passed, {p.failed} failed. The browser stays open.</p>
    case "execution_cancelled":
      return <p className="text-xs text-center text-muted-foreground">Run stopped: {p.message}</p>
    case "session_failed":
      return <p className="text-xs text-center text-red-500">Run failed: {p.error}</p>
    case "report_generated":
      return <p className="text-xs text-center text-muted-foreground">Report ready (pass rate {p.pass_rate}%) — download it below.</p>
    case "browser_opened":
      return <p className="text-xs text-center text-muted-foreground">Browser opened{p.warning ? ` — ${p.warning}` : ""}</p>
    case "browser_closed":
      return <p className="text-xs text-center text-muted-foreground">Browser closed ({p.reason})</p>
    case "navigation_blocked":
      return <p className="text-xs text-center text-yellow-600">Blocked {p.url}: {p.message}</p>
    default:
      return null
  }
}

export default function Workspace() {
  const { session_id } = useParams<{ session_id: string }>()
  const [searchParams] = useSearchParams()
  const events = useSessionStore((s) => s.events) as SessionEvent[]
  const { toast } = useToast()
  const [session, setSession] = useState<any>(null)
  const [cases, setCases] = useState<any[]>([])
  const [selectedCaseId, setSelectedCaseId] = useState<number | null>(null)
  const [code, setCode] = useState<string>("")
  const [busy, setBusy] = useState(false)
  const [planning, setPlanning] = useState(false)
  const [tab, setTab] = useState<"actions" | "console" | "network" | "code">("actions")
  const [chatInput, setChatInput] = useState("")
  const [aiStatus, setAiStatus] = useState<{ configured: boolean; message: string } | null>(null)
  const chatEndRef = useRef<HTMLDivElement | null>(null)
  const autoOpened = useRef(false)

  const refresh = async () => {
    if (!session_id) return
    try {
      setSession(await api.getSession(session_id))
    } catch (err: any) {
      toast({ title: "Could not load session", description: err.message, variant: "destructive" })
    }
  }

  useEffect(() => {
    if (!session_id) return
    autoOpened.current = false
    useSessionStore.getState().clearEvents()
    useFrameStore.getState().clear()
    refresh()
    sessionWS.connect(session_id)
    return () => {
      sessionWS.disconnect()
      useFrameStore.getState().clear()
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [session_id])

  useEffect(() => {
    api.providerStatus().then(setAiStatus).catch(() => setAiStatus(null))
  }, [])

  useEffect(() => {
    if (!session) return
    api.listTestCases(session.project_id).then((c: any) => setCases(c || [])).catch(() => setCases([]))
  }, [session?.project_id])

  // Arriving from "New session → Live browser" opens the browser straight away.
  useEffect(() => {
    if (!session || autoOpened.current || searchParams.get("live") !== "1") return
    autoOpened.current = true
    if (!session.browser_open && !ACTIVE.includes(session.status)) openBrowser()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [session])

  // Session-level events change the session status; refresh it from the API.
  const lastEvent = events[events.length - 1]
  useEffect(() => {
    if (lastEvent && SESSION_LEVEL.includes(lastEvent.event_type)) refresh()
    if (lastEvent?.event_type === "test_case_completed" && session?.project_id) {
      api.listTestCases(session.project_id).then((c: any) => setCases(c || [])).catch(() => undefined)
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [lastEvent?.sequence_number])

  const derived = useMemo(() => {
    const actions = events.filter((e) => e.event_type === "action_executed")
    const consoleEvents = events.filter((e) => e.event_type === "console_error")
    const networkEvents = events.filter((e) => e.event_type === "network_error")
    const screenshots = events.filter((e) => e.event_type === "screenshot_captured")
    const bugs = events.filter((e) => e.event_type === "bug_detected")
    const progress = [...events].reverse().find((e) => e.event_type === "progress_updated")
    const currentCase = [...events].reverse().find((e) => e.event_type === "test_case_started")
    const currentStep = [...events].reverse().find((e) => e.event_type === "step_started")
    const report = [...events].reverse().find((e) => e.event_type === "report_generated")
    const browser = [...events].reverse().find((e) => e.event_type === "browser_ready")
    const chat = events.filter((e) => CHAT_EVENTS.includes(e.event_type))
    return { actions, consoleEvents, networkEvents, screenshots, bugs, progress, currentCase, currentStep, report, browser, chat }
  }, [events])

  useEffect(() => {
    chatEndRef.current?.scrollIntoView({ behavior: "smooth", block: "nearest" })
  }, [derived.chat.length, planning])

  const status: string = session?.status || "pending"
  const running = ACTIVE.includes(status)
  const finished = FINAL_STATES.includes(status)
  const takeover = status === "takeover"
  const browserOpen = Boolean(session?.browser_open) || running
  const interactive = Boolean(session?.browser_open) && (!running || takeover)
  const hasPlan = (session?.plan || []).length > 0
  const planned = (session?.plan || []) as number[]
  const planCases = planned.map((id) => cases.find((c) => c.id === id)).filter(Boolean) as any[]
  const pendingApprovals = (session?.pending_approvals || []) as any[]
  const reportId = derived.report?.payload?.report_id as string | undefined
  const viewport = derived.browser?.payload?.viewport

  const act = async (fn: () => Promise<any>, success: string) => {
    if (!session_id) return
    setBusy(true)
    try {
      await fn()
      toast({ title: success })
      await refresh()
    } catch (err: any) {
      toast({ title: "Action failed", description: err.message, variant: "destructive" })
    } finally {
      setBusy(false)
    }
  }

  const openBrowser = async () => {
    if (!session_id) return
    try {
      const res = await api.openBrowser(session_id)
      if (res.message) toast({ title: "Browser opened with a warning", description: res.message, variant: "destructive" })
      await refresh()
    } catch (err: any) {
      toast({ title: "Could not open the browser", description: err.message, variant: "destructive" })
    }
  }

  const closeBrowser = async () => {
    if (!session_id) return
    try {
      await api.closeBrowser(session_id)
      useFrameStore.getState().clear()
      await refresh()
    } catch (err: any) {
      toast({ title: "Could not close the browser", description: err.message, variant: "destructive" })
    }
  }

  const sendChat = async () => {
    const message = chatInput.trim()
    if (!message || !session_id || running || planning) return
    setChatInput("")
    setPlanning(true)
    try {
      const updated = await api.instructSession(session_id, message)
      setSession(updated)
    } catch (err: any) {
      // The backend also records the reason as an agent message in the chat.
      toast({ title: "Could not run that instruction", description: err.message, variant: "destructive" })
      refresh()
    } finally {
      setPlanning(false)
    }
  }

  const loadCode = async (caseId: number) => {
    setSelectedCaseId(caseId)
    setTab("code")
    try {
      setCode(await api.exportTestCase(caseId))
    } catch (err: any) {
      setCode(`# Could not export: ${err.message}`)
    }
  }

  const chatDisabled = running || planning
  const aiMissing = aiStatus?.configured === false

  return (
    <div className="space-y-4">
      {/* Header and run controls */}
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <h1 className="text-2xl font-bold">Live testing workspace</h1>
          <p className="text-xs text-muted-foreground break-all">Session {session_id} · Target {session?.target_url || "…"}</p>
          <div className="flex items-center gap-2 mt-2">
            <Badge variant={running ? "default" : "secondary"}>{status.toUpperCase()}</Badge>
            {session?.execution_status && <Badge variant="outline">{session.execution_status}</Badge>}
            {session?.browser_open && <Badge variant="outline">browser open</Badge>}
          </div>
        </div>
        <div className="flex flex-wrap gap-2">
          <Button size="sm" onClick={() => act(() => api.startSession(session_id!), "Session started")}
            disabled={busy || running || !hasPlan} title={hasPlan ? "Run the plan again" : "No plan yet"}>
            <Play className="w-3 h-3 mr-1" /> {finished && hasPlan ? "Run again" : "Start"}
          </Button>
          <Button size="sm" variant="outline" onClick={() => act(() => api.clearPlan(session_id!), "Plan cleared")}
            disabled={busy || running || !hasPlan} title={hasPlan ? "Remove all test cases from this session" : "No plan to clear"}>
            <Trash2 className="w-3 h-3 mr-1" /> Clear plan
          </Button>
          <Button size="sm" variant="outline" onClick={() => act(() => api.pauseSession(session_id!), "Pause requested")}
            disabled={busy || status !== "running"}>
            <Pause className="w-3 h-3 mr-1" /> Pause
          </Button>
          <Button size="sm" variant="outline" onClick={() => act(() => api.resumeSession(session_id!), "Resumed")}
            disabled={busy || status !== "paused"}>
            Resume
          </Button>
          <Button size="sm" variant="outline" onClick={() => act(() => api.takeoverSession(session_id!), "Manual control enabled")}
            disabled={busy || !(status === "running" || status === "paused")}>
            <Hand className="w-3 h-3 mr-1" /> Take over
          </Button>
          <Button size="sm" variant="outline" onClick={() => act(() => api.releaseControl(session_id!), "Control returned to the agent")}
            disabled={busy || !takeover}>
            Release control
          </Button>
          <Button size="sm" variant="destructive" onClick={() => act(() => api.stopSession(session_id!), "Stop requested")}
            disabled={busy || !running}>
            <Square className="w-3 h-3 mr-1" /> Stop
          </Button>
          {!hasPlan && session?.instruction && (
            <Button size="sm" variant="outline" onClick={() => act(() => api.planSession(session_id!), "Test plan generated")} disabled={busy}>
              Generate plan with AI
            </Button>
          )}
        </div>
      </div>

      {derived.progress && running && (
        <div className="space-y-1">
          <div className="flex justify-between text-xs text-muted-foreground">
            <span>Progress: {derived.progress.payload.completed}/{derived.progress.payload.total} test cases</span>
            <span>{derived.progress.payload.percent}%</span>
          </div>
          <div className="h-2 rounded bg-muted overflow-hidden">
            <div className="h-2 bg-primary" style={{ width: `${derived.progress.payload.percent}%` }} />
          </div>
        </div>
      )}

      {/* Browser + chat */}
      <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_400px]">
        <div className="space-y-4 min-w-0">
          <Card>
            <CardHeader className="pb-3">
              <CardTitle className="text-base flex items-center gap-2">
                Live browser
                {browserOpen && <span className="w-2 h-2 rounded-full bg-green-500 animate-pulse" />}
              </CardTitle>
              {derived.currentStep && running && (
                <CardDescription>
                  Now: {derived.currentCase?.payload?.test_case_id} step {derived.currentStep.payload.step_number} · {derived.currentStep.payload.action_type}
                  {derived.currentStep.payload.selector ? ` on ${derived.currentStep.payload.selector}` : ""}
                </CardDescription>
              )}
            </CardHeader>
            <CardContent>
              {session_id && (
                <LiveBrowser
                  sessionId={session_id}
                  open={browserOpen}
                  interactive={interactive}
                  running={running}
                  targetUrl={session?.target_url}
                  viewportLabel={viewport ? `Chromium ${viewport.width}×${viewport.height}, isolated context` : undefined}
                  onOpen={openBrowser}
                  onClose={closeBrowser}
                />
              )}
            </CardContent>
          </Card>

          {pendingApprovals.length > 0 && (
            <Card className="border-yellow-500">
              <CardHeader>
                <CardTitle className="text-base">Approval required</CardTitle>
                <CardDescription>The agent paused before a risky action. Approve only if it is safe in this environment.</CardDescription>
              </CardHeader>
              <CardContent className="space-y-2">
                {pendingApprovals.map((a) => (
                  <div key={a.request_id} className="flex flex-wrap items-center justify-between gap-2 text-sm">
                    <span>{a.description}</span>
                    <div className="flex gap-2">
                      <Button size="sm" onClick={() => act(() => api.approveSession(session_id!, a.request_id, true), "Approved")}>Approve</Button>
                      <Button size="sm" variant="outline" onClick={() => act(() => api.approveSession(session_id!, a.request_id, false), "Denied")}>Deny</Button>
                    </div>
                  </div>
                ))}
              </CardContent>
            </Card>
          )}
        </div>

        <aside className="min-w-0">
          <Card className="h-full flex flex-col">
            <CardHeader className="pb-3">
              <CardTitle className="text-base">Chat with the agent</CardTitle>
              <CardDescription>
                Go to the page you want in the browser, then paste what to test. The agent reads the page, writes the test cases and runs them here.
              </CardDescription>
            </CardHeader>
            <CardContent className="flex-1 flex flex-col gap-3 min-h-0">
              {aiMissing && (
                <div className="rounded border border-yellow-500 p-2 text-xs">
                  {aiStatus?.message}{" "}
                  <Link to="/settings/ai" className="underline text-primary">Add an API key in AI Settings</Link>
                </div>
              )}
              <div className="flex-1 min-h-[240px] max-h-[52vh] overflow-y-auto space-y-2 text-sm pr-1">
                {derived.chat.length === 0 && (
                  <div className="text-xs text-muted-foreground space-y-1">
                    <p>No messages yet. For example:</p>
                    <p className="italic">“Test the login form: valid login with email test@example.com password: secret123 should open the dashboard; a wrong password should show an error and stay on the login page.”</p>
                    <p>Passwords written as <code>password: …</code> are hidden from the AI and from the chat log.</p>
                  </div>
                )}
                {derived.chat.map((e) => <ChatLine key={e.event_id} e={e} aiMissing={aiMissing} />)}
                {planning && <div className="mr-8 rounded-lg border p-2 text-muted-foreground animate-pulse">Reading the page and planning…</div>}
                <div ref={chatEndRef} />
              </div>
              <form onSubmit={(e) => { e.preventDefault(); sendChat() }} className="space-y-2">
                <Textarea
                  value={chatInput}
                  onChange={(e) => setChatInput(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter" && !e.shiftKey) {
                      e.preventDefault()
                      sendChat()
                    }
                  }}
                  disabled={chatDisabled}
                  rows={4}
                  placeholder={running ? "The agent is running. Stop it to send a new instruction." : "Describe what to test on this page, or e.g. \"check all modules and sub-modules for error 500\"… (Enter to send, Shift+Enter for a new line)"}
                />
                <div className="flex justify-between items-center">
                  <span className="text-[11px] text-muted-foreground">
                    {session?.browser_open ? "Runs on the page open in the browser." : "Opens the browser at the target URL first."}
                  </span>
                  <Button type="submit" size="sm" disabled={chatDisabled || !chatInput.trim()}>
                    <Send className="w-3 h-3 mr-1" /> {planning ? "Planning…" : "Send"}
                  </Button>
                </div>
              </form>
            </CardContent>
          </Card>
        </aside>
      </div>

      {/* Plan, issues and evidence, activity */}
      <div className="grid gap-4 lg:grid-cols-3">
        <Card className="min-w-0">
          <CardHeader>
            <CardTitle className="text-base">Test plan</CardTitle>
            <CardDescription>{session?.plan_source ? `Source: ${session.plan_source}. Click a case to see its Playwright script.` : "No plan yet. Send an instruction in the chat, or select test cases."}</CardDescription>
          </CardHeader>
          <CardContent className="space-y-2">
            {planCases.length === 0 && <p className="text-sm text-muted-foreground">No test cases in this session.</p>}
            {planCases.map((c) => {
              const live = running && derived.currentCase?.payload?.test_case_id === c.test_case_id
              return (
                <button key={c.id} onClick={() => loadCode(c.id)}
                  className={`w-full flex items-center justify-between gap-2 rounded border p-2 text-left text-sm hover:border-primary ${live ? "border-primary" : ""}`}>
                  <span className="truncate">{c.test_case_id} · {c.title}</span>
                  <Badge variant={verdictVariant(c.status)}>{c.status}</Badge>
                </button>
              )
            })}
          </CardContent>
        </Card>

        <div className="space-y-4 min-w-0">
          <Card>
            <CardHeader>
              <CardTitle className="text-base">Detected issues ({derived.bugs.length})</CardTitle>
            </CardHeader>
            <CardContent className="space-y-3">
              {derived.bugs.length === 0 && <p className="text-sm text-muted-foreground">No issues detected yet.</p>}
              {derived.bugs.map((b) => (
                <div key={b.event_id} className="rounded border p-3 text-sm">
                  <div className="flex items-center gap-2">
                    <Badge variant="destructive">{b.payload.severity}</Badge>
                    <Badge variant="outline">{String(b.payload.bug_type).replace("_", " ")}</Badge>
                    <span className="font-medium">{b.payload.bug_id}</span>
                  </div>
                  <p className="mt-1">{b.payload.title}</p>
                </div>
              ))}
            </CardContent>
          </Card>

          {derived.screenshots.length > 0 && (
            <Card>
              <CardHeader>
                <CardTitle className="text-base">Latest evidence</CardTitle>
              </CardHeader>
              <CardContent>
                <Evidence sessionId={session_id!} file={derived.screenshots[derived.screenshots.length - 1].payload.file} />
              </CardContent>
            </Card>
          )}

          {!running && reportId && (
            <Card>
              <CardHeader>
                <CardTitle className="text-base">Report</CardTitle>
                <CardDescription>From the latest run.</CardDescription>
              </CardHeader>
              <CardContent className="flex gap-2">
                <Button size="sm" onClick={() => api.downloadReport(reportId, "html").catch((e) => toast({ title: "Download failed", description: e.message, variant: "destructive" }))}>
                  <Download className="w-3 h-3 mr-1" /> HTML
                </Button>
                <Button size="sm" variant="outline" onClick={() => api.downloadReport(reportId, "json").catch((e) => toast({ title: "Download failed", description: e.message, variant: "destructive" }))}>
                  <Download className="w-3 h-3 mr-1" /> JSON
                </Button>
              </CardContent>
            </Card>
          )}
        </div>

        <Card className="min-w-0">
          <CardHeader>
            <CardTitle className="text-base">Activity</CardTitle>
            <CardDescription>{events.length} event(s) · streamed live, persisted for replay</CardDescription>
          </CardHeader>
          <CardContent className="space-y-3">
            <div className="flex flex-wrap gap-1">
              {(["actions", "console", "network", "code"] as const).map((t) => (
                <Button key={t} size="sm" variant={tab === t ? "default" : "outline"} onClick={() => setTab(t)}>
                  {t === "code" ? <Code2 className="w-3 h-3 mr-1" /> : null}
                  {t}
                </Button>
              ))}
            </div>
            <div className="max-h-[40vh] overflow-y-auto space-y-2 text-xs">
              {tab === "actions" && (
                <>
                  {derived.actions.length === 0 && <p className="text-muted-foreground">No actions yet.</p>}
                  {[...derived.actions].reverse().map((e) => (
                    <div key={e.event_id} className="rounded border p-2">
                      <div className="flex justify-between gap-2">
                        <span className="font-medium">{e.payload.test_case_id} · step {e.payload.step_number} · {e.payload.action_type}</span>
                        <Badge variant={verdictVariant(e.payload.status)}>{e.payload.status}</Badge>
                      </div>
                      <p className="text-muted-foreground mt-1 break-words">{e.payload.actual}</p>
                      <p className="text-muted-foreground">{e.payload.duration_ms} ms</p>
                    </div>
                  ))}
                </>
              )}
              {tab === "console" && (
                <>
                  {derived.consoleEvents.length === 0 && <p className="text-muted-foreground">No console errors.</p>}
                  {derived.consoleEvents.map((e) => (
                    <pre key={e.event_id} className="rounded border p-2 whitespace-pre-wrap">{e.payload.text}</pre>
                  ))}
                </>
              )}
              {tab === "network" && (
                <>
                  {derived.networkEvents.length === 0 && <p className="text-muted-foreground">No failed responses (HTTP 400+).</p>}
                  {derived.networkEvents.map((e) => (
                    <div key={e.event_id} className="rounded border p-2 break-all">
                      <span className="font-medium">{e.payload.status}</span> {e.payload.method} {e.payload.url}
                    </div>
                  ))}
                </>
              )}
              {tab === "code" && (
                <>
                  {selectedCaseId === null && <p className="text-muted-foreground">Select a test case in the plan to export its Playwright script.</p>}
                  {selectedCaseId !== null && (
                    <>
                      <Button size="sm" variant="outline" className="mb-2" onClick={() => loadCode(selectedCaseId)}>Refresh</Button>
                      <pre className="rounded border p-2 whitespace-pre-wrap">{code}</pre>
                    </>
                  )}
                </>
              )}
            </div>
          </CardContent>
        </Card>
      </div>
    </div>
  )
}
