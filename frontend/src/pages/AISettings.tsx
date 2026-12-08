import { useEffect, useState } from "react"
import { useToast } from "@/components/ui/use-toast"
import { api } from "@/services/api"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { Badge } from "@/components/ui/badge"
import { Plus, Server, Play, Trash2, KeyRound } from "lucide-react"

// API keys are sent once, stored encrypted by the backend, and only ever shown masked.

const LABELS: Record<string, string> = {
  nvidia: "NVIDIA NIM",
  groq: "Groq",
  openai: "OpenAI",
  gemini: "Google Gemini",
  anthropic: "Anthropic Claude",
  openrouter: "OpenRouter",
  ollama: "Ollama (local)",
  custom: "Custom OpenAI-compatible",
}

const KEY_HELP: Record<string, string> = {
  nvidia: "Create a key at build.nvidia.com (starts with nvapi-).",
  groq: "Create a key at console.groq.com/keys (starts with gsk_).",
  ollama: "No key needed. Ollama must be reachable from the backend.",
  custom: "Any endpoint that implements the OpenAI chat-completions API.",
}

interface TestResult { ok: boolean; latency_ms: number | null; detail: string; models: string[] }

export default function AISettings() {
  const { toast } = useToast()
  const [providers, setProviders] = useState<any[]>([])
  const [types, setTypes] = useState<any[]>([])
  const [status, setStatus] = useState<{ configured: boolean; message: string } | null>(null)
  const [loading, setLoading] = useState(true)
  const [saving, setSaving] = useState(false)
  const [providerType, setProviderType] = useState("nvidia")
  const [name, setName] = useState("")
  const [apiKey, setApiKey] = useState("")
  const [baseUrl, setBaseUrl] = useState("")
  const [model, setModel] = useState("")
  const [visionModel, setVisionModel] = useState("")
  const [isFallback, setIsFallback] = useState(false)
  const [results, setResults] = useState<Record<number, TestResult | "testing">>({})
  const [replacing, setReplacing] = useState<number | null>(null)
  const [newKey, setNewKey] = useState("")

  const typeInfo = types.find((t) => t.provider_type === providerType)
  const needsKey = providerType !== "ollama"
  const showBaseUrl = providerType === "custom" || providerType === "ollama"

  const load = async () => {
    try {
      const [ps, ts, st] = await Promise.all([api.listProviders(), api.listProviderTypes(), api.providerStatus()])
      setProviders(ps || [])
      setTypes(ts || [])
      setStatus(st)
    } catch (err: any) {
      toast({ title: "Could not load providers", description: err.message, variant: "destructive" })
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    load()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  const addProvider = async (e: React.FormEvent) => {
    e.preventDefault()
    setSaving(true)
    try {
      await api.createProvider({
        name: name.trim() || LABELS[providerType],
        provider_type: providerType,
        api_key: needsKey ? apiKey : undefined,
        api_base_url: baseUrl.trim() || undefined,
        model_name: model.trim() || undefined,
        vision_model_name: visionModel.trim() || undefined,
        is_fallback: isFallback,
      })
      toast({ title: "Provider added", description: "Use Test to check the key and list models." })
      setName(""); setApiKey(""); setBaseUrl(""); setModel(""); setVisionModel(""); setIsFallback(false)
      load()
    } catch (err: any) {
      toast({ title: "Could not add provider", description: err.message, variant: "destructive" })
    } finally {
      setSaving(false)
    }
  }

  const test = async (id: number) => {
    setResults((r) => ({ ...r, [id]: "testing" }))
    try {
      const result: TestResult = await api.testProvider(id)
      setResults((r) => ({ ...r, [id]: result }))
      load() // Test may have corrected the model name
      toast({
        title: result.ok ? "Connection OK" : "Connection failed",
        description: result.detail,
        variant: result.ok ? undefined : "destructive",
      })
    } catch (err: any) {
      setResults((r) => ({ ...r, [id]: { ok: false, latency_ms: null, detail: err.message, models: [] } }))
    }
  }

  const selectModel = async (id: number, model: string) => {
    try {
      await api.updateProvider(id, { model_name: model })
      toast({ title: "Model updated", description: `${model}. Press Test to check it answers.` })
      load()
    } catch (err: any) {
      toast({ title: "Update failed", description: err.message, variant: "destructive" })
    }
  }

  const toggle = async (p: any) => {
    try {
      await api.updateProvider(p.id, { is_enabled: !p.is_enabled })
      load()
    } catch (err: any) {
      toast({ title: "Update failed", description: err.message, variant: "destructive" })
    }
  }

  const replaceKey = async (id: number) => {
    if (!newKey.trim()) return
    try {
      await api.updateProvider(id, { api_key: newKey.trim() })
      toast({ title: "API key replaced" })
      setReplacing(null); setNewKey("")
      load()
    } catch (err: any) {
      toast({ title: "Could not replace key", description: err.message, variant: "destructive" })
    }
  }

  const remove = async (id: number) => {
    if (!window.confirm("Delete this provider and its stored key?")) return
    try {
      await api.deleteProvider(id)
      toast({ title: "Provider deleted" })
      load()
    } catch (err: any) {
      toast({ title: "Delete failed", description: err.message, variant: "destructive" })
    }
  }

  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-bold">AI Provider Settings</h1>

      {status && (
        <div className={`rounded border p-3 text-sm ${status.configured ? "border-green-600" : "border-yellow-500"}`}>
          {status.configured
            ? "AI planner ready: chat instructions in the workspace will be turned into test cases."
            : `${status.message} A single NVIDIA NIM or Groq key is enough.`}
        </div>
      )}

      <Card>
        <CardHeader>
          <CardTitle className="flex items-center gap-2"><Server className="w-5 h-5" /> Add a provider</CardTitle>
          <CardDescription>Keys are stored encrypted on the backend and never sent back to the browser.</CardDescription>
        </CardHeader>
        <CardContent>
          <form onSubmit={addProvider} className="grid gap-4 md:grid-cols-2">
            <div className="space-y-2">
              <Label htmlFor="ptype">Provider</Label>
              <select id="ptype" className="w-full rounded-md border border-input bg-background px-3 py-2 text-sm"
                value={providerType} onChange={(e) => setProviderType(e.target.value)}>
                {Object.entries(LABELS).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
              </select>
              {KEY_HELP[providerType] && <p className="text-xs text-muted-foreground">{KEY_HELP[providerType]}</p>}
            </div>
            <div className="space-y-2">
              <Label htmlFor="pname">Display name</Label>
              <Input id="pname" placeholder={LABELS[providerType]} value={name} onChange={(e) => setName(e.target.value)} />
            </div>
            {needsKey && (
              <div className="space-y-2">
                <Label htmlFor="pkey">API key</Label>
                <Input id="pkey" type="password" autoComplete="off" value={apiKey} onChange={(e) => setApiKey(e.target.value)} required />
              </div>
            )}
            <div className="space-y-2">
              <Label htmlFor="pmodel">Model</Label>
              <Input id="pmodel" placeholder={typeInfo?.default_model || "model id"} value={model} onChange={(e) => setModel(e.target.value)} />
              <p className="text-xs text-muted-foreground">Leave empty to use the default shown. Test lists the models your key can use.</p>
            </div>
            {(showBaseUrl || baseUrl) && (
              <div className="space-y-2">
                <Label htmlFor="pbase">Base URL</Label>
                <Input id="pbase" placeholder={typeInfo?.default_base_url || "https://your-endpoint/v1"} value={baseUrl}
                  onChange={(e) => setBaseUrl(e.target.value)} required={providerType === "custom"} />
              </div>
            )}
            <div className="space-y-2">
              <Label htmlFor="pvision">Vision model (optional)</Label>
              <Input id="pvision" value={visionModel} onChange={(e) => setVisionModel(e.target.value)} />
            </div>
            <label className="flex items-center gap-2 text-sm">
              <input type="checkbox" checked={isFallback} onChange={(e) => setIsFallback(e.target.checked)} />
              Use only as a fallback when the primary provider fails
            </label>
            <div className="md:col-span-2 flex items-center gap-3">
              <Button type="submit" disabled={saving}>
                <Plus className="mr-2 w-4 h-4" /> {saving ? "Adding…" : "Add provider"}
              </Button>
              {!showBaseUrl && !baseUrl && (
                <button type="button" className="text-xs underline text-muted-foreground" onClick={() => setBaseUrl(typeInfo?.default_base_url || "")}>
                  Override base URL
                </button>
              )}
            </div>
          </form>
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>Configured providers</CardTitle>
          <CardDescription>The first enabled non-fallback provider is primary; the rest are tried in order if it fails.</CardDescription>
        </CardHeader>
        <CardContent className="space-y-3">
          {loading ? (
            <div className="h-32 flex items-center justify-center">Loading...</div>
          ) : providers.length === 0 ? (
            <div className="text-center py-10 text-muted-foreground">No providers yet. Add one above to enable chat instructions.</div>
          ) : (
            providers.map((p) => {
              const result = results[p.id]
              return (
                <div key={p.id} className="rounded border p-3 space-y-2">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="space-y-1">
                      <div className="font-medium">{p.name} <span className="text-xs text-muted-foreground">({LABELS[p.provider_type] || p.provider_type})</span></div>
                      <div className="text-xs text-muted-foreground">
                        Model {p.model_name || "default"} · Key {p.api_key_masked || "none"} {p.is_fallback ? "· fallback" : ""}
                      </div>
                    </div>
                    <div className="flex flex-wrap gap-2">
                      <Badge variant={p.is_enabled ? "success" : "secondary"}>{p.is_enabled ? "Enabled" : "Disabled"}</Badge>
                      <Button size="sm" onClick={() => test(p.id)} disabled={result === "testing"}>
                        <Play className="w-3 h-3 mr-1" /> {result === "testing" ? "Testing…" : "Test"}
                      </Button>
                      <Button size="sm" variant="outline" onClick={() => toggle(p)}>{p.is_enabled ? "Disable" : "Enable"}</Button>
                      {p.provider_type !== "ollama" && (
                        <Button size="sm" variant="outline" onClick={() => { setReplacing(replacing === p.id ? null : p.id); setNewKey("") }}>
                          <KeyRound className="w-3 h-3 mr-1" /> Replace key
                        </Button>
                      )}
                      <Button size="sm" variant="outline" onClick={() => remove(p.id)} aria-label={`Delete ${p.name}`}>
                        <Trash2 className="w-3 h-3" />
                      </Button>
                    </div>
                  </div>
                  {replacing === p.id && (
                    <div className="flex gap-2">
                      <Input type="password" autoComplete="off" placeholder="New API key" value={newKey} onChange={(e) => setNewKey(e.target.value)} />
                      <Button size="sm" onClick={() => replaceKey(p.id)} disabled={!newKey.trim()}>Save</Button>
                    </div>
                  )}
                  {result && result !== "testing" && (
                    <div className={`text-xs rounded border p-2 ${result.ok ? "border-green-600" : "border-red-500"}`}>
                      {result.ok ? "Connected" : "Failed"}{result.latency_ms !== null ? ` in ${result.latency_ms} ms` : ""}: {result.detail}
                      {result.models.length > 0 && (
                        <div className="mt-2 space-y-1">
                          <div className="text-muted-foreground">Models your key can use (click one to use it, then Test again):</div>
                          <div className="flex flex-wrap gap-1 max-h-40 overflow-y-auto">
                            {result.models.map((m) => (
                              <button key={m} type="button" onClick={() => selectModel(p.id, m)}
                                className={`rounded border px-2 py-0.5 font-mono hover:border-primary ${m === p.model_name ? "border-primary bg-primary/10" : ""}`}>
                                {m}
                              </button>
                            ))}
                          </div>
                        </div>
                      )}
                    </div>
                  )}
                </div>
              )
            })
          )}
        </CardContent>
      </Card>
    </div>
  )
}
