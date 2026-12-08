import { useState } from "react"
import { useUIStore } from "@/stores"
import { useAuthStore } from "@/stores/auth"
import { Menu, Sun, Moon, Bell, RefreshCw } from "lucide-react"

export function TopBar({ user, onThemeToggle, onToggleSidebar }: { user: any; onThemeToggle: () => void; onToggleSidebar: () => void }) {
  const [notifOpen, setNotifOpen] = useState(false)

  return (
    <header className="sticky top-0 z-20 flex items-center justify-between px-6 py-3 bg-background border-b border-border">
      <div className="flex items-center gap-4">
        <button
          className="p-2 rounded-md hover:bg-accent text-muted-foreground hover:text-foreground"
          aria-label="Open sidebar"
        >
          <Menu className="w-5 h-5" />
        </button>
        <div className="hidden sm:flex items-center gap-4 text-sm font-medium">
          <span className="flex items-center gap-1 text-primary">
            <RefreshCw className="w-3 h-3 animate-spin" />
            System online
          </span>
        </div>
      </div>

      <div className="flex items-center gap-3">
        <button
          onClick={() => setNotifOpen(!notifOpen)}
          className="relative p-2 rounded-md hover:bg-accent text-muted-foreground hover:text-foreground"
          aria-label="Notifications"
        >
          <Bell className="w-5 h-5" />
          {notifOpen && (
            <div className="absolute top-full right-0 mt-2 w-48 bg-popover border border-border p-4 rounded-lg shadow-lg">
              <p className="text-sm font-medium mb-3">Notifications</p>
              <div className="text-xs text-muted-foreground">No new notifications</div>
            </div>
          )}
        </button>
        <button
          onClick={onThemeToggle}
          className="p-2 rounded-md hover:bg-accent text-muted-foreground hover:text-foreground"
          aria-label="Toggle theme"
        >
          {user ? <></> : null}
          <span className="sr-only">Toggle theme</span>
        </button>
        <div className="flex items-center gap-2 pl-4 border-l border-border">
          <div className="text-right hidden sm:block">
            <p className="text-sm font-medium">{user?.username || "User"}</p>
            <p className="text-xs text-muted-foreground">{user?.role || ""}</p>
          </div>
          <div className="w-8 h-8 rounded-full bg-primary flex items-center justify-center text-xs font-bold text-white">
            {user?.username?.charAt(0).toUpperCase() || "U"}
          </div>
        </div>
      </div>
    </header>
  )
}
