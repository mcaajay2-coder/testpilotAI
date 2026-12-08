import { Sidebar } from "@/components/workspace/Sidebar"
import { TopBar } from "@/components/workspace/TopBar"
import { useUIStore } from "@/stores"
import { useAuthStore } from "@/stores/auth"
import { useEffect } from "react"
import { Outlet } from "react-router-dom"

export function MainLayout() {
  const { sidebarOpen, setSidebarOpen, theme, toggleTheme } = useUIStore()
  const { user } = useAuthStore()

  useEffect(() => {
    if (theme === "dark") {
      document.documentElement.classList.add("dark")
    } else {
      document.documentElement.classList.remove("dark")
    }
  }, [theme])

  return (
    <div className="flex h-screen bg-background overflow-hidden">
      <aside
        className={`fixed inset-y-0 left-0 z-30 w-64 border-r border-border transition-all duration-300 transform ${
          sidebarOpen ? "translate-x-0" : "-translate-x-full"
        }`}
      >
        <Sidebar />
      </aside>
      {/* The sidebar is fixed, so the content needs a matching left margin when it is open. */}
      <div className={`flex flex-1 flex-col min-w-0 transition-all duration-300 ${sidebarOpen ? "ml-64" : "ml-0"}`}>
        <TopBar onToggleSidebar={() => setSidebarOpen(!sidebarOpen)} user={user} onThemeToggle={toggleTheme} />
        <main className="flex-1 overflow-y-auto bg-background p-6">
          <Outlet />
        </main>
      </div>
    </div>
  )
}
