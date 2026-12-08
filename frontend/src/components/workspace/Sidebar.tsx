import { Link, useNavigate } from "react-router-dom"
import { useAuthStore } from "@/stores/auth"
import { useUIStore } from "@/stores"
import {
  LayoutDashboard,
  Layout,
  PlayCircle,
  FileText,
  AlertCircle,
  BarChart3,
  Settings,
  User,
  Globe,
  Bug,
  LogOut,
  ShieldCheck,
} from "lucide-react"

const navItems = [
  { name: "Dashboard", icon: LayoutDashboard, to: "/" },
  { name: "Projects", icon: Layout, to: "/projects" },
  { name: "New Session", icon: PlayCircle, to: "/sessions/new" },
  { name: "Test Cases", icon: FileText, to: "/test-cases" },
  { name: "Bugs", icon: Bug, to: "/bugs" },
  { name: "Reports", icon: FileText, to: "/reports" },
  { name: "AI Settings", icon: ShieldCheck, to: "/settings/ai" },
]

export function Sidebar() {
  const { logout } = useAuthStore()
  const { sidebarOpen, setSidebarOpen } = useUIStore()
  const navigate = useNavigate()

  return (
    <div className="flex flex-col h-full p-4">
      <div className="flex items-center gap-2 mb-8">
        <div className="w-8 h-8 bg-primary rounded-lg flex items-center justify-center">
          <Globe className="w-5 h-5 text-white" />
        </div>
        <span className="font-bold text-lg tracking-tight hidden sm:block">
          TestPilot AI
        </span>
      </div>

      <nav className="flex-1 space-y-1">
        {navItems.map((item) => (
          <Link
            key={item.name}
            to={item.to}
            onClick={() => {
              if (window.innerWidth < 768) setSidebarOpen(false)
            }}
            className="flex items-center gap-3 px-3 py-2.5 rounded-lg text-sm font-medium transition-colors hover:bg-accent hover:text-accent-foreground"
          >
            <item.icon className="w-4 h-4" />
            {item.name}
          </Link>
        ))}
      </nav>

      <div className="mt-6 pt-4 border-t border-border">
        <button
          onClick={logout}
          className="flex items-center gap-3 px-3 py-2.5 rounded-lg text-sm font-medium text-destructive hover:bg-destructive/10"
        >
          <LogOut className="w-4 h-4" />
          Sign out
        </button>
      </div>
    </div>
  )
}
