"use client"

import { useEffect, useState } from "react"
import { useToast } from "@/components/ui/use-toast"
import { api } from "@/services/api"
import { Button } from "@/components/ui/button"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { Card, CardContent, CardDescription, CardFooter, CardHeader, CardTitle } from "@/components/ui/card"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { Badge } from "@/components/ui/badge"
import { Plus } from "lucide-react"

export default function Projects() {
  const [projects, setProjects] = useState<any[]>([])
  const [loading, setLoading] = useState(true)
  const [name, setName] = useState("")
  const [targetUrl, setTargetUrl] = useState("")
  const { toast } = useToast()

  useEffect(() => {
    load()
  }, [])

  async function load() {
    try {
      const ps = await api.listProjects()
      setProjects(ps || [])
    } catch (err: any) {
      toast({ title: "Could not load projects", description: err.message, variant: "destructive" })
    } finally {
      setLoading(false)
    }
  }

  async function createProject(e: React.FormEvent) {
    e.preventDefault()
    try {
      await api.createProject({ name, target_url: targetUrl || undefined })
      toast({ title: "Project created" })
      setName("")
      setTargetUrl("")
      load()
    } catch (err: any) {
      toast({ title: "Failed", description: err.message, variant: "destructive" })
    }
  }

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <h1 className="text-2xl font-bold">Projects</h1>
        <Button onClick={() => { setLoading(true); load() }}>Refresh</Button>
      </div>

      <Card>
        <CardHeader>
          <CardTitle>Create Project</CardTitle>
          <CardDescription>Define a testing project with a target website URL.</CardDescription>
        </CardHeader>
        <CardContent>
          <form onSubmit={createProject} className="grid grid-cols-1 md:grid-cols-3 gap-4 items-end">
            <div className="col-span-2 md:col-span-2">
              <Label htmlFor="name">Project Name</Label>
              <Input id="name" placeholder="e.g. E-commerce QA" value={name} onChange={(e) => setName(e.target.value)} required />
            </div>
            <div className="col-span-2 md:col-span-2">
              <Label htmlFor="targetUrl">Target URL</Label>
              <Input id="targetUrl" type="url" placeholder="https://example.com" value={targetUrl} onChange={(e) => setTargetUrl(e.target.value)} />
            </div>
            <Button type="submit" className="w-full" disabled={loading}>
              {loading ? "Creating..." : (<><Plus size={18} /> Create Project</>)}
            </Button>
          </form>
        </CardContent>
      </Card>

      <Card>
        <CardHeader>
          <CardTitle>Your Projects</CardTitle>
        </CardHeader>
        <CardContent>
          {loading ? (
            <div className="h-32 flex items-center justify-center">Loading...</div>
          ) : projects.length === 0 ? (
            <div className="text-center py-10 text-muted-foreground">No projects yet. Create one to get started.</div>
          ) : (
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Name</TableHead>
                  <TableHead>Target URL</TableHead>
                  <TableHead>Status</TableHead>
                  <TableHead className="text-right">Actions</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {projects.map((p) => (
                  <TableRow key={p.id}>
                    <TableCell className="font-medium">{p.name}</TableCell>
                    <TableCell>{p.target_url}</TableCell>
                    <TableCell>
                      <Badge variant={p.status === "active" ? "success" : "default"}>{p.status}</Badge>
                    </TableCell>
                    <TableCell className="text-right">
                      <Button
                        size="sm"
                        variant="outline"
                        onClick={async () => {
                          try {
                            const ids = await api.loadDemoSuite(p.id)
                            toast({ title: "Demo suite loaded", description: `${ids.length} test case(s) available in this project` })
                          } catch (err: any) {
                            toast({ title: "Failed", description: err.message, variant: "destructive" })
                          }
                        }}
                      >
                        Load demo suite
                      </Button>
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          )}
        </CardContent>
      </Card>
    </div>
  )
}
