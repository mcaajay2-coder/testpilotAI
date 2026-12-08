import { Fragment, useEffect, useState } from "react"
import { useToast } from "@/components/ui/use-toast"
import { api } from "@/services/api"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"

export default function Bugs() {
  const [bugs, setBugs] = useState<any[]>([])
  const [loading, setLoading] = useState(true)
  const [openId, setOpenId] = useState<number | null>(null)
  const { toast } = useToast()

  useEffect(() => {
    api
      .listBugs()
      .then((bs: any) => setBugs(bs || []))
      .catch((err: Error) => toast({ title: "Could not load bugs", description: err.message, variant: "destructive" }))
      .finally(() => setLoading(false))
  }, [toast])

  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-bold">Bug Management</h1>
      <Card>
        <CardHeader>
          <CardTitle>Detected Bugs</CardTitle>
          <CardDescription>
            Confirmed defects come from failed deterministic checks. Suspected defects have suggestive but incomplete evidence.
          </CardDescription>
        </CardHeader>
        <CardContent>
          {loading ? (
            <div className="h-64 flex items-center justify-center">Loading...</div>
          ) : bugs.length === 0 ? (
            <div className="text-center py-10 text-muted-foreground">No bugs detected yet.</div>
          ) : (
            <div className="overflow-x-auto">
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead>Bug ID</TableHead>
                    <TableHead>Title</TableHead>
                    <TableHead>Severity</TableHead>
                    <TableHead>Type</TableHead>
                    <TableHead>Confidence</TableHead>
                    <TableHead className="text-right">Details</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {bugs.map((b) => (
                    <Fragment key={b.id}>
                      <TableRow>
                        <TableCell className="font-medium">{b.bug_id}</TableCell>
                        <TableCell>{b.title}</TableCell>
                        <TableCell>
                          <Badge variant={b.severity === "critical" || b.severity === "high" ? "destructive" : "default"}>{b.severity}</Badge>
                        </TableCell>
                        <TableCell>{String(b.bug_type).replace("_", " ")}</TableCell>
                        <TableCell>{b.confidence_level}</TableCell>
                        <TableCell className="text-right">
                          <Button size="sm" variant="outline" onClick={() => setOpenId(openId === b.id ? null : b.id)}>
                            {openId === b.id ? "Hide" : "View"}
                          </Button>
                        </TableCell>
                      </TableRow>
                      {openId === b.id && (
                        <TableRow>
                          <td colSpan={6} className="p-4 align-top">
                            <div className="grid gap-3 md:grid-cols-2 text-sm py-2">
                              <div><span className="font-medium">Expected:</span> {b.expected_behavior || "—"}</div>
                              <div><span className="font-medium">Actual:</span> {b.actual_behavior || "—"}</div>
                              <div><span className="font-medium">Page:</span> <span className="break-all">{b.affected_page_url}</span></div>
                              <div><span className="font-medium">Environment:</span> {b.environment} · {b.browser} · {b.viewport}</div>
                              <div className="md:col-span-2">
                                <span className="font-medium">Steps to reproduce:</span>
                                <pre className="mt-1 whitespace-pre-wrap text-xs rounded border p-2">{b.steps_to_reproduce}</pre>
                              </div>
                              <div className="md:col-span-2"><span className="font-medium">Suggested fix:</span> {b.suggested_fix}</div>
                              {b.console_evidence?.length > 0 && (
                                <div className="md:col-span-2">
                                  <span className="font-medium">Console evidence:</span>
                                  <pre className="mt-1 whitespace-pre-wrap text-xs rounded border p-2">
                                    {b.console_evidence.map((c: any) => c.text).join("\n")}
                                  </pre>
                                </div>
                              )}
                              {b.network_evidence?.some((n: any) => n.status >= 400) && (
                                <div className="md:col-span-2">
                                  <span className="font-medium">Failed responses:</span>
                                  <pre className="mt-1 whitespace-pre-wrap text-xs rounded border p-2">
                                    {b.network_evidence.filter((n: any) => n.status >= 400).map((n: any) => `${n.status} ${n.method} ${n.url}`).join("\n")}
                                  </pre>
                                </div>
                              )}
                              {b.test_session_id && (
                                <div className="md:col-span-2 text-xs text-muted-foreground">
                                  Screenshots for this bug are in the session report (Reports page) and the session workspace.
                                </div>
                              )}
                            </div>
                          </td>
                        </TableRow>
                      )}
                    </Fragment>
                  ))}
                </TableBody>
              </Table>
            </div>
          )}
        </CardContent>
      </Card>
    </div>
  )
}
