import { BrowserRouter, Routes, Route, Navigate } from "react-router-dom"
import { MainLayout } from "@/layouts/MainLayout"
import { useAuthStore } from "@/stores/auth"
import Login from "@/pages/Login"
import Register from "@/pages/Register"
import Dashboard from "@/pages/Dashboard"
import Projects from "@/pages/Projects"
import NewSession from "@/pages/NewSession"
import Workspace from "@/pages/Workspace"
import TestCases from "@/pages/TestCases"
import Bugs from "@/pages/Bugs"
import Reports from "@/pages/Reports"
import AISettings from "@/pages/AISettings"
import { ToastProvider, ToastContainer } from "@/components/ui/use-toast"

function RequireAuth({ children }: { children: JSX.Element }) {
  const isAuthenticated = useAuthStore((s) => s.isAuthenticated)
  if (!isAuthenticated) return <Navigate to="/login" replace />
  return children
}

function App() {
  return (
    <ToastProvider>
      <BrowserRouter>
        <ToastContainer />
        <Routes>
          <Route path="/login" element={<Login />} />
          <Route path="/register" element={<Register />} />
          <Route
            element={
              <RequireAuth>
                <MainLayout />
              </RequireAuth>
            }
          >
            <Route path="/" element={<Dashboard />} />
            <Route path="projects" element={<Projects />} />
            <Route path="sessions/new" element={<NewSession />} />
            <Route path="workspace/:session_id" element={<Workspace />} />
            <Route path="test-cases" element={<TestCases />} />
            <Route path="bugs" element={<Bugs />} />
            <Route path="reports" element={<Reports />} />
            <Route path="settings/ai" element={<AISettings />} />
          </Route>
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </BrowserRouter>
    </ToastProvider>
  )
}

export default App
