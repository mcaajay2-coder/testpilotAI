import { useEffect, useState } from "react"
import { useNavigate } from "react-router-dom"
import { useToast } from "@/components/ui/use-toast"
import { Badge } from "@/components/ui/badge"
import { api } from "@/services/api"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Textarea } from "@/components/ui/textarea"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { Plus, Play, Code2, Trash2 } from "lucide-react"

const EXAMPLE_STEPS = `[
  {"action_type": "navigate", "value": "/"},
  {"action_type": "assert_title", "value": "DemoTest", "expected_result": "Title contains DemoTest"}
]`

// One readable line per step. Values typed into password-like fields are not shown.
function stepText(s: any): string {
  const secret = s.action_type === "fill" && /pass|pwd|secret|otp|pin/i.test(String(s.selector || ""))
  const value = s.value === null || s.value === undefined ? "" : secret ? "••••••" : JSON.stringify(s.value)
  return [s.action_type, s.selector, value].filter(Boolean).join("  ")
}

export default function TestCases() {
  const navigate = useNavigate()
  const { toast } = useToast()
  const [testCases, setTestCases] = useState<any[]>([])
  const [projects, setProjects] = useState<any[]>([])
  const [loading, setLoading] = useState(true)
  const [showForm, setShowForm] = useState(false)
  const [projectId, setProjectId] = useState<number | null>(null)
  const [title, setTitle] = useState("")
  const [priority, setPriority] = useState("medium")
  const [steps, setSteps] = useState(EXAMPLE_STEPS)
  const [script, setScript] = useState<{ id: number; text: string } | null>(null)
  const [runningId, setRunningId] = useState<number | null>(null)
  // describe: plain-language description written into steps by the AI; json: steps written by hand.
  const [formMode, setFormMode] = useState<"describe" | "json">("describe")
  const [description, setDescription] = useState("")
  const [startUrl, setStartUrl] = useState("")
  const [generating, setGenerating] = useState(false)
  const [generated, setGenerated] = useState<any[]>([])

  const generate = async (e: React.FormEvent) => {
    e.preventDefault()
    if (projectId === null || !description.trim()) return
    setGenerating(true)
    try {
      const cases = await api.generateTestCases({
        project_id: projectId,
        instruction: description.trim(),
        start_url: startUrl.trim() || undefined,
      })
      setGenerated(cases || [])
      toast({ title: `${cases.length} test case(s) written`, description: "Review the steps below, then press Run." })
      setDescription("")
      load()
    } catch (err: any) {
      toast({ title: "Could not write test cases", description: err.message, variant: "destructive" })
    } finally {
      setGenerating(false)
    }
  }

  const load = async () => {
    setLoading(true)
    try {
      const [tcs, ps] = await Promise.all([api.listTestCases(), api.listProjects()])
      setTestCases(tcs || [])
      setProjects(ps || [])
      if (ps?.length && projectId === null) setProjectId(ps[0].id)
    } catch (err: any) {
      toast({ title: "Could not load test cases", description: err.message, variant: "destructive" })
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    load()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  const create = async (e: React.FormEvent) => {
    e.preventDefault()
    let parsed: unknown
    try {
      parsed = JSON.parse(steps)
    } catch {
      toast({ title: "Steps must be valid JSON", variant: "destructive" })
      return
    }
    try {
      await api.createTestCase({ project_id: projectId, title, priority, steps: parsed })
      toast({ title: "Test case created" })
      setTitle("")
      setShowForm(false)
      load()
    } catch (err: any) {
      toast({ title: "Could not create test case", description: err.message, variant: "destructive" })
    }
  }

  const run = async (id: number) => {
    setRunningId(id)
    try {
      const session = await api.executeTestCase(id)
      navigate(`/workspace/${session.session_id}`)
    } catch (err: any) {
      toast({ title: "Could not start the run", description: err.message, variant: "destructive" })
    } finally {
      setRunningId(null)
    }
  }

  const exportScript = async (id: number) => {
    try {
      setScript({ id, text: await api.exportTestCase(id) })
    } catch (err: any) {
      toast({ title: "Export failed", description: err.message, variant: "destructive" })
    }
  }

  const remove = async (id: number) => {
    if (!window.confirm("Delete this test case?")) return
    try {
      await api.deleteTestCase(id)
      toast({ title: "Test case deleted" })
      load()
    } catch (err: any) {
      toast({ title: "Delete failed", description: err.message, variant: "destructive" })
    }
  }

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <h1 className="text-2xl font-bold">Test Cases</h1>
        <Button onClick={() => setShowForm((v) => !v)}>
          <Plus size={18} /> New Test Case
        </Button>
      </div>

      {showForm && (
        <Card>
          <CardHeader>
            <CardTitle className="text-base">New test case</CardTitle>
            <CardDescription>
              {formMode === "describe"
                ? "Say what to test in your own words. The page is opened, its fields and buttons are read, and the AI writes the steps with real selectors."
                : "Steps use the platform's action vocabulary (navigate, click, fill, assert_text, assert_visible, …). The backend rejects unknown actions."}
            </CardDescription>
            <div className="flex gap-2 pt-2">
              <Button type="button" size="sm" variant={formMode === "describe" ? "default" : "outline"} onClick={() => setFormMode("describe")}>Describe it (AI)</Button>
              <Button type="button" size="sm" variant={formMode === "json" ? "default" : "outline"} onClick={() => setFormMode("json")}>Write steps (JSON)</Button>
            </div>
          </CardHeader>
          <CardContent>
            {formMode === "describe" && (
              <form onSubmit={generate} className="space-y-4">
                <div className="grid gap-4 md:grid-cols-2">
                  <div className="space-y-2">
                    <Label htmlFor="gen-project">Project</Label>
                    <select id="gen-project" className="w-full rounded-md border border-input bg-background px-3 py-2 text-sm"
                      value={projectId ?? ""} onChange={(e) => setProjectId(Number(e.target.value))}>
                      {projects.map((p) => <option key={p.id} value={p.id}>{p.name} ({p.target_url})</option>)}
                    </select>
                  </div>
                  <div className="space-y-2">
                    <Label htmlFor="gen-start">Start page (optional)</Label>
                    <Input id="gen-start" value={startUrl} onChange={(e) => setStartUrl(e.target.value)}
                      placeholder="/login, or a full URL on the project's domain" />
                  </div>
                </div>
                <div className="space-y-2">
                  <Label htmlFor="gen-description">What to test</Label>
                  <Textarea id="gen-description" rows={6} value={description} onChange={(e) => setDescription(e.target.value)}
                    placeholder={"Check the login page:\n- a wrong password (email: ajay@gmail.com password: wrongpass) shows an error and stays on the login page\n- empty fields cannot be submitted"} />
                  <p className="text-xs text-muted-foreground">
                    Needs an AI provider (AI Settings). Values written as "password: …" are sent to the AI only as placeholders.
                    For pages behind a login, use New Session → Live browser + chat: log in there, then describe the test.
                  </p>
                </div>
                <div className="flex justify-end gap-2">
                  <Button type="button" variant="outline" onClick={() => setShowForm(false)}>Cancel</Button>
                  <Button type="submit" disabled={projectId === null || generating || !description.trim()}>
                    {generating ? "Reading the page and writing…" : "Write test cases"}
                  </Button>
                </div>
              </form>
            )}
            {formMode === "json" && (
            <form onSubmit={create} className="space-y-4">
              <div className="grid gap-4 md:grid-cols-3">
                <div className="space-y-2">
                  <Label htmlFor="tc-project">Project</Label>
                  <select id="tc-project" className="w-full rounded-md border border-input bg-background px-3 py-2 text-sm"
                    value={projectId ?? ""} onChange={(e) => setProjectId(Number(e.target.value))}>
                    {projects.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
                  </select>
                </div>
                <div className="space-y-2">
                  <Label htmlFor="tc-title">Title</Label>
                  <Input id="tc-title" value={title} onChange={(e) => setTitle(e.target.value)} required />
                </div>
                <div className="space-y-2">
                  <Label htmlFor="tc-priority">Priority</Label>
                  <select id="tc-priority" className="w-full rounded-md border border-input bg-background px-3 py-2 text-sm"
                    value={priority} onChange={(e) => setPriority(e.target.value)}>
                    {["critical", "high", "medium", "low"].map((p) => <option key={p} value={p}>{p}</option>)}
                  </select>
                </div>
              </div>
              <div className="space-y-2">
                <Label htmlFor="tc-steps">Steps (JSON)</Label>
                <Textarea id="tc-steps" rows={8} className="font-mono text-xs" value={steps} onChange={(e) => setSteps(e.target.value)} />
              </div>
              <div className="flex justify-end gap-2">
                <Button type="button" variant="outline" onClick={() => setShowForm(false)}>Cancel</Button>
                <Button type="submit" disabled={projectId === null}>Create</Button>
              </div>
            </form>
            )}
          </CardContent>
        </Card>
      )}

      {generated.length > 0 && (
        <Card>
          <CardHeader className="flex flex-row items-center justify-between">
            <div>
              <CardTitle className="text-base">Just written</CardTitle>
              <CardDescription>Check the steps, then run them. They are saved in the list below.</CardDescription>
            </div>
            <Button size="sm" variant="outline" onClick={() => setGenerated([])}>Hide</Button>
          </CardHeader>
          <CardContent className="space-y-4">
            {generated.map((tc) => (
              <div key={tc.id} className="rounded border p-3 text-sm space-y-2">
                <div className="flex items-center justify-between gap-2">
                  <span className="font-medium">{tc.test_case_id} · {tc.title}</span>
                  <Button size="sm" onClick={() => run(tc.id)} disabled={runningId === tc.id}>
                    <Play className="w-3 h-3 mr-1" /> Run
                  </Button>
                </div>
                {tc.expected_result && <p className="text-xs text-muted-foreground">Expected: {tc.expected_result}</p>}
                <ol className="list-decimal ml-5 text-xs space-y-0.5 font-mono">
                  {(tc.steps || []).map((s: any) => (
                    <li key={s.step_number}>{stepText(s)}</li>
                  ))}
                </ol>
              </div>
            ))}
          </CardContent>
        </Card>
      )}

      <Card>
        <CardHeader>
          <CardTitle>Test Cases</CardTitle>
          <CardDescription>Run a case to watch it live in the workspace, or export it as a Playwright script.</CardDescription>
        </CardHeader>
        <CardContent>
          {loading ? (
            <div className="h-64 flex items-center justify-center">Loading...</div>
          ) : testCases.length === 0 ? (
            <div className="text-center py-10 text-muted-foreground">No test cases yet. Load the demo suite from Projects, or create one.</div>
          ) : (
            <div className="overflow-x-auto">
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead>ID</TableHead>
                    <TableHead>Title</TableHead>
                    <TableHead>Category</TableHead>
                    <TableHead>Priority</TableHead>
                    <TableHead>Status</TableHead>
                    <TableHead className="text-right">Actions</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {testCases.map((tc) => (
                    <TableRow key={tc.id}>
                      <TableCell className="font-medium">{tc.test_case_id}</TableCell>
                      <TableCell>{tc.title}{tc.generated_by_ai ? <Badge variant="outline" className="ml-2">AI</Badge> : null}</TableCell>
                      <TableCell>{tc.test_category}</TableCell>
                      <TableCell><Badge variant="outline">{tc.priority}</Badge></TableCell>
                      <TableCell>
                        <Badge variant={tc.status === "PASS" ? "success" : tc.status === "FAIL" ? "destructive" : "default"}>{tc.status}</Badge>
                      </TableCell>
                      <TableCell className="text-right space-x-1 whitespace-nowrap">
                        <Button size="sm" onClick={() => run(tc.id)} disabled={runningId === tc.id}>
                          <Play className="w-3 h-3 mr-1" /> {runningId === tc.id ? "Starting…" : "Run"}
                        </Button>
                        <Button size="sm" variant="outline" onClick={() => exportScript(tc.id)}>
                          <Code2 className="w-3 h-3 mr-1" /> Export
                        </Button>
                        <Button size="sm" variant="outline" onClick={() => remove(tc.id)} aria-label={`Delete ${tc.test_case_id}`}>
                          <Trash2 className="w-3 h-3" />
                        </Button>
                      </TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </div>
          )}
        </CardContent>
      </Card>

      {script && (
        <Card>
          <CardHeader className="flex flex-row items-center justify-between">
            <div>
              <CardTitle className="text-base">Playwright script</CardTitle>
              <CardDescription>Run with: TARGET_URL=&lt;your site&gt; python script.py</CardDescription>
            </div>
            <div className="flex gap-2">
              <Button size="sm" variant="outline" onClick={() => navigator.clipboard.writeText(script.text)}>Copy</Button>
              <Button size="sm" variant="outline" onClick={() => setScript(null)}>Close</Button>
            </div>
          </CardHeader>
          <CardContent>
            <pre className="rounded border p-3 text-xs whitespace-pre-wrap max-h-[50vh] overflow-y-auto">{script.text}</pre>
          </CardContent>
        </Card>
      )}
    </div>
  )
}
