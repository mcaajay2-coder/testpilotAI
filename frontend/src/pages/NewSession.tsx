import { useEffect, useState } from "react"
import { useNavigate } from "react-router-dom"
import { useToast } from "@/components/ui/use-toast"
import { api } from "@/services/api"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Textarea } from "@/components/ui/textarea"
import { Label } from "@/components/ui/label"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { Play } from "lucide-react"

// A session runs selected test cases, or an AI plan generated from the instruction.
// It cannot start without at least one test case in its plan.

export default function NewSession() {
  const navigate = useNavigate()
  const { toast } = useToast()
  const [projects, setProjects] = useState<any[]>([])
  const [cases, setCases] = useState<any[]>([])
  const [projectId, setProjectId] = useState<number | null>(null)
  const [targetUrl, setTargetUrl] = useState("")
  const [instruction, setInstruction] = useState("")
  const [selected, setSelected] = useState<number[]>([])
  // live: open the browser and test by chatting; cases: run saved test cases; ai: plan from an instruction first.
  const [mode, setMode] = useState<"live" | "cases" | "ai">("live")
  const useAi = mode === "ai"
  const [loading, setLoading] = useState(false)

  useEffect(() => {
    api.listProjects().then((ps: any[]) => {
      setProjects(ps || [])
      if (ps?.length) setProjectId(ps[0].id)
    }).catch((e: Error) => toast({ title: "Could not load projects", description: e.message, variant: "destructive" }))
  }, [toast])

  useEffect(() => {
    if (projectId === null) return
    api.listTestCases(projectId).then((c: any[]) => setCases(c || [])).catch(() => setCases([]))
    setSelected([])
  }, [projectId])

  const toggle = (id: number) =>
    setSelected((prev) => (prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]))

  const create = async (e: React.FormEvent) => {
    e.preventDefault()
    if (projectId === null) return
    if (mode === "cases" && selected.length === 0) {
      toast({ title: "Select at least one test case", description: "Or use the live browser, or the AI planner.", variant: "destructive" })
      return
    }
    if (useAi && !instruction.trim()) {
      toast({ title: "Enter an instruction for the AI planner", variant: "destructive" })
      return
    }
    setLoading(true)
    try {
      const session = await api.createSession({
        project_id: projectId,
        target_url: targetUrl || undefined,
        instruction: mode === "live" ? undefined : instruction.trim() || undefined,
        test_case_ids: mode === "cases" ? selected : [],
        use_ai_planner: useAi,
      })
      if (mode === "live") {
        navigate(`/workspace/${session.session_id}?live=1`)
        return
      }
      toast({ title: "Session created", description: "Press Start in the workspace to run it." })
      navigate(`/workspace/${session.session_id}`)
    } catch (err: any) {
      toast({ title: "Could not create session", description: err.message, variant: "destructive" })
    } finally {
      setLoading(false)
    }
  }

  return (
    <div className="max-w-3xl mx-auto space-y-6">
      <h1 className="text-2xl font-bold">New test session</h1>
      <form onSubmit={create} className="space-y-6">
        <Card>
          <CardHeader>
            <CardTitle className="text-base">Scope</CardTitle>
            <CardDescription>The target must be inside the project's allowed domains.</CardDescription>
          </CardHeader>
          <CardContent className="space-y-4">
            <div className="space-y-2">
              <Label htmlFor="project">Project</Label>
              <select
                id="project"
                className="w-full rounded-md border border-input bg-background px-3 py-2 text-sm"
                value={projectId ?? ""}
                onChange={(e) => setProjectId(Number(e.target.value))}
              >
                {projects.length === 0 && <option value="">No projects — create one first</option>}
                {projects.map((p) => (
                  <option key={p.id} value={p.id}>{p.name} {p.target_url ? `(${p.target_url})` : ""}</option>
                ))}
              </select>
            </div>
            <div className="space-y-2">
              <Label htmlFor="target">Target URL (optional, defaults to the project's)</Label>
              <Input id="target" type="url" placeholder="http://localhost:8001" value={targetUrl} onChange={(e) => setTargetUrl(e.target.value)} />
            </div>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle className="text-base">What to test</CardTitle>
            <CardDescription>
              Open a live browser and test by chatting, run saved test cases (no AI needed), or let the AI planner write cases first.
            </CardDescription>
          </CardHeader>
          <CardContent className="space-y-4">
            <div className="flex flex-wrap gap-2">
              <Button type="button" variant={mode === "live" ? "default" : "outline"} size="sm" onClick={() => setMode("live")}>Live browser + chat</Button>
              <Button type="button" variant={mode === "cases" ? "default" : "outline"} size="sm" onClick={() => setMode("cases")}>Select test cases</Button>
              <Button type="button" variant={mode === "ai" ? "default" : "outline"} size="sm" onClick={() => setMode("ai")}>AI planner</Button>
            </div>
            {mode === "live" && (
              <div className="rounded border p-3 text-sm text-muted-foreground space-y-1">
                <p>The browser opens at the target URL inside the workspace. Click and type in it to reach the page you want to test.</p>
                <p>Then paste what to test in the chat and press Send: the agent reads the page, writes the test cases and runs them in that browser while you watch.</p>
              </div>
            )}
            {mode === "cases" && (
              <div className="space-y-2 max-h-72 overflow-y-auto">
                {cases.length === 0 && (
                  <p className="text-sm text-muted-foreground">
                    No test cases in this project yet. Load the demo suite from Projects, or create test cases.
                  </p>
                )}
                {cases.map((c) => (
                  <label key={c.id} className="flex items-center gap-2 rounded border p-2 text-sm cursor-pointer">
                    <input type="checkbox" checked={selected.includes(c.id)} onChange={() => toggle(c.id)} />
                    <span className="truncate">{c.test_case_id} · {c.title}</span>
                    <span className="ml-auto text-xs text-muted-foreground">{c.priority}</span>
                  </label>
                ))}
              </div>
            )}
            {mode !== "live" && (
              <div className="space-y-2">
                <Label htmlFor="instruction">{useAi ? "Testing instruction (required for AI planning)" : "Notes (optional)"}</Label>
                <Textarea id="instruction" rows={5} value={instruction} onChange={(e) => setInstruction(e.target.value)}
                  placeholder="Open the registration page. Check field alignment, verify required-field validation, and try an invalid email." />
                {useAi && (
                  <p className="text-xs text-muted-foreground">
                    The AI planner needs a configured provider (AI Settings). The model gets this instruction, the URL and a list of the page's fields and buttons; passwords written as "password: …" are replaced with placeholders.
                  </p>
                )}
              </div>
            )}
          </CardContent>
        </Card>

        <div className="flex justify-end">
          <Button type="submit" disabled={loading || projectId === null}>
            <Play className="w-4 h-4 mr-2" /> {loading ? (useAi ? "Planning…" : "Creating…") : mode === "live" ? "Open live browser" : "Create session"}
          </Button>
        </div>
      </form>
    </div>
  )
}
