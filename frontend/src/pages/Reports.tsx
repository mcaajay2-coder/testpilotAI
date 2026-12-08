import { useEffect, useState } from "react"
import { useToast } from "@/components/ui/use-toast"
import { api } from "@/services/api"
import { Button } from "@/components/ui/button"
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card"
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table"
import { Badge } from "@/components/ui/badge"
import { Download } from "lucide-react"

interface ReportRow {
  id: number
  report_id: string
  title: string
  format: string
  pass_rate: number | null
  passed: number
  failed: number
  total_test_cases: number
}

export default function Reports() {
  const [reports, setReports] = useState<ReportRow[]>([])
  const [loading, setLoading] = useState(true)
  const { toast } = useToast()

  useEffect(() => {
    api
      .listReports()
      .then((rs: ReportRow[]) => setReports(rs || []))
      .catch((err: Error) => toast({ title: "Could not load reports", description: err.message, variant: "destructive" }))
      .finally(() => setLoading(false))
  }, [toast])

  const download = async (report: ReportRow, format: "json" | "html") => {
    try {
      await api.downloadReport(report.report_id, format)
    } catch (err: any) {
      toast({ title: "Download failed", description: err.message, variant: "destructive" })
    }
  }

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <h1 className="text-2xl font-bold">Report Management</h1>
      </div>

      <Card>
        <CardHeader>
          <CardTitle>Execution Reports</CardTitle>
          <CardDescription>
            Reports are created when a test session finishes. Download them as HTML (screenshots embedded) or JSON.
          </CardDescription>
        </CardHeader>
        <CardContent>
          {loading ? (
            <div className="h-64 flex items-center justify-center">Loading...</div>
          ) : reports.length === 0 ? (
            <div className="text-center py-10 text-muted-foreground">
              No reports yet. Run a test session to generate one.
            </div>
          ) : (
            <div className="overflow-x-auto">
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead>Report ID</TableHead>
                    <TableHead>Title</TableHead>
                    <TableHead>Results</TableHead>
                    <TableHead>Pass Rate</TableHead>
                    <TableHead className="text-right">Download</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {reports.map((r) => (
                    <TableRow key={r.id}>
                      <TableCell className="font-medium">{r.report_id}</TableCell>
                      <TableCell>{r.title}</TableCell>
                      <TableCell>
                        <Badge variant="outline">
                          {r.passed} passed / {r.failed} failed of {r.total_test_cases}
                        </Badge>
                      </TableCell>
                      <TableCell>{r.pass_rate === null ? "n/a" : `${r.pass_rate.toFixed(1)}%`}</TableCell>
                      <TableCell className="text-right space-x-2">
                        <Button size="sm" variant="outline" onClick={() => download(r, "html")}>
                          <Download className="w-3 h-3 mr-1" /> HTML
                        </Button>
                        <Button size="sm" variant="outline" onClick={() => download(r, "json")}>
                          <Download className="w-3 h-3 mr-1" /> JSON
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
    </div>
  )
}
