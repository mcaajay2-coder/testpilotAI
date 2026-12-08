"use client"

import { useEffect, useState } from "react"
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card"
import { Badge } from "@/components/ui/badge"
import { useTestStore } from "@/stores"
import { api } from "@/services/api"
import {
  BarChart, Bar, XAxis, YAxis, CartesianGrid, Tooltip, ResponsiveContainer, LineChart, Line, PieChart, Pie, Cell
} from "recharts"
import { Users, PlayCircle, AlertCircle, Clock, Bug, CheckCircle2, RefreshCw } from "lucide-react"

const COLORS = ["#2563eb", "#10b981", "#f59e0b", "#ef4444", "#8b5cf6"]

export default function Dashboard() {
  const [stats, setStats] = useState<any>(null)
  const [live, setLive] = useState({ active: 0, tokens: 0 })
  const [loading, setLoading] = useState(true)
  const { setTestCases, setBugs } = useTestStore()
  // Per-day history is not stored yet, so the chart shows the current verdict totals only.
  const verdictData = [{ day: "Test cases", passed: stats?.passed_tests ?? 0, failed: stats?.failed_tests ?? 0 }]

  useEffect(() => {
    // Live session figures: active count and AI token usage recorded by the planner.
    api.listSessions().then((ss: any[]) => {
      const active = (ss || []).filter((s) => ["running", "paused", "takeover"].includes(s.status)).length
      const tokens = (ss || []).reduce((sum, s) => sum + Number(s.token_usage?.total_tokens || 0), 0)
      setLive({ active, tokens })
    }).catch(() => undefined)
    api.listProjects().then((ps: any) => {
      api.listTestCases().then((tcs: any) => {
        setTestCases(tcs || [])
        api.listBugs().then((bugs: any) => {
          setBugs(bugs || [])
          setStats({
            total_projects: (ps || []).length,
            total_test_cases: (tcs || []).length,
            passed_tests: (tcs || []).filter((t: any) => t.status === "PASS").length,
            failed_tests: (tcs || []).filter((t: any) => t.status === "FAIL").length,
            skipped_tests: (tcs || []).filter((t: any) => t.status === "SKIPPED").length,
            blocked_tests: (tcs || []).filter((t: any) => t.status === "BLOCKED").length,
            inconclusive_tests: (tcs || []).filter((t: any) => t.status === "INCONCLUSIVE").length,
            active_sessions: 0,
            total_bugs: (bugs || []).length,
            pass_rate: (tcs || []).length ? Math.round(((tcs || []).filter((t: any) => t.status === "PASS").length / (tcs || []).length) * 100) : 0,
            avg_execution_duration: 0,
            ai_token_usage: 0,
            ai_estimated_cost: 0,
          })
          setLoading(false)
        })
      })
    })
  }, [])

  if (loading) return (
    <div className="flex h-full items-center justify-center">
      <RefreshCw className="w-8 h-8 animate-spin text-primary" />
    </div>
  )

  const passRate = stats?.pass_rate || 0
  const total = stats?.total_test_cases || 0

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <h1 className="text-2xl font-bold">Dashboard</h1>
        <div className="flex items-center gap-2 text-sm text-muted-foreground">
          <RefreshCw className="w-4 h-4" /> Real-time data
        </div>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-4">
        <StatCard title="Total Projects" value={stats.total_projects} icon={<Users className="w-5 h-5" />} color="bg-blue-50" />
        <StatCard title="Total Test Cases" value={stats.total_test_cases} icon={<PlayCircle className="w-5 h-5" />} color="bg-indigo-50" />
        <StatCard title="Passed Tests" value={stats.passed_tests} icon={<CheckCircle2 className="w-5 h-5" />} color="bg-green-50" textClass="text-green-600" />
        <StatCard title="Failed Tests" value={stats.failed_tests} icon={<AlertCircle className="w-5 h-5" />} color="bg-red-50" textClass="text-red-600" />
        <StatCard title="Total Bugs" value={stats.total_bugs} icon={<Bug className="w-5 h-5" />} color="bg-orange-50" textClass="text-orange-600" />
        <StatCard title="Active Sessions" value={live.active} icon={<Clock className="w-5 h-5" />} color="bg-purple-50" />
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        <div className="lg:col-span-2">
          <Card>
            <CardHeader>
              <CardTitle>Current Test Verdicts</CardTitle>
            </CardHeader>
            <CardContent>
              <div className="h-64 w-full">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={verdictData}>
                    <CartesianGrid strokeDasharray="3 3" />
                    <XAxis dataKey="day" />
                    <YAxis allowDecimals={false} />
                    <Tooltip />
                    <Bar dataKey="passed" fill="#10b981" />
                    <Bar dataKey="failed" fill="#ef4444" />
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </CardContent>
          </Card>
        </div>

        <div className="lg:col-span-1">
          <Card>
            <CardHeader>
              <CardTitle>Bug Severity Distribution</CardTitle>
            </CardHeader>
            <CardContent>
              <div className="h-64 w-full">
                <ResponsiveContainer width="100%" height="100%">
                  <PieChart>
                    <Pie
                      data={[
                        { name: "Critical", value: 2, color: "#ef4444" },
                        { name: "High", value: 5, color: "#f97316" },
                        { name: "Medium", value: 8, color: "#eab308" },
                        { name: "Low", value: 3, color: "#22c55e" },
                      ]}
                      cx="50%"
                      cy="50%"
                      dataKey="value"
                      nameKey="name"
                      innerRadius={60}
                      outerRadius={80}
                      fill="#8884d8"
                      labelLine={false}
                      label={true}
                    >
                      {[
                        { name: "Critical", value: 2, color: "#ef4444" },
                        { name: "High", value: 5, color: "#f97316" },
                        { name: "Medium", value: 8, color: "#eab308" },
                        { name: "Low", value: 3, color: "#22c55e" },
                      ].map((entry, index) => (
                        <Cell key={`cell-${index}`} fill={entry.color} />
                      ))}
                    </Pie>
                  </PieChart>
                </ResponsiveContainer>
              </div>
            </CardContent>
          </Card>
        </div>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <Card>
          <CardHeader>
            <CardTitle>Pass Rate Overview</CardTitle>
          </CardHeader>
          <CardContent className="flex items-center justify-between">
            <div>
              <p className="text-3xl font-bold text-primary">{passRate}%</p>
              <p className="text-sm text-muted-foreground">of {total} test cases passed</p>
            </div>
            <div className="w-24 h-24 rounded-full border-4 border-blue-100 flex items-center justify-center">
              <div className="relative">
                <svg className="w-full h-full transform -rotate-90">
                  <circle cx="50" cy="50" r="42" stroke="#e5e7eb" strokeWidth="8" fill="none" />
                  <circle cx="50" cy="50" r="42" stroke="#2563eb" strokeWidth="8" fill="none" strokeDasharray={`264 ${Math.max(0, 264 - (passRate / 100) * 264)}`} strokeLinecap="round" />
                </svg>
              </div>
            </div>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>AI Usage</CardTitle>
          </CardHeader>
          <CardContent className="space-y-4">
            <div className="flex justify-between">
              <span className="text-sm text-muted-foreground">Token Usage</span>
              <span className="text-sm font-medium">{live.tokens.toLocaleString()}</span>
            </div>
            <div className="flex justify-between">
              <span className="text-sm text-muted-foreground">Estimated Cost</span>
              <span className="text-sm font-medium">n/a (no pricing configured)</span>
            </div>
            <div className="h-1 bg-muted rounded-full overflow-hidden">
              <div className="h-full bg-primary" style={{ width: "65%" }} />
            </div>
          </CardContent>
        </Card>
      </div>
    </div>
  )
}

function StatCard({ title, value, icon, color, textClass }: { title: string; value: number; icon: React.ReactNode; color: string; textClass?: string }) {
  return (
    <Card>
      <CardContent className="pt-5">
        <div className="flex items-center justify-between">
          <div>
            <p className="text-sm text-muted-foreground">{title}</p>
            <p className="text-2xl font-bold {textClass || 'text-foreground'}">{value}</p>
          </div>
          <div className={`w-8 h-8 rounded-lg flex items-center justify-center ${color}`}>
            {icon}
          </div>
        </div>
      </CardContent>
    </Card>
  )
}

