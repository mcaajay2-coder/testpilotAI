import { create } from "zustand"
import { TestSession, TestCase, BugReport, ExecutionEvent } from "@/types"

interface SessionState {
  sessions: TestSession[]
  currentSession: TestSession | null
  events: ExecutionEvent[]
  setSessions: (sessions: TestSession[]) => void
  setCurrentSession: (session: TestSession | null) => void
  addEvent: (event: ExecutionEvent) => void
  setEvents: (events: ExecutionEvent[]) => void
  clearEvents: () => void
}

export const useSessionStore = create<SessionState>((set) => ({
  sessions: [],
  currentSession: null,
  events: [],
  setSessions: (sessions) => set({ sessions }),
  setCurrentSession: (session) => set({ currentSession: session }),
  addEvent: (event) => set((state) => ({ events: [...state.events, event] })),
  setEvents: (events) => set({ events }),
  clearEvents: () => set({ events: [] }),
}))

// Latest live browser frame. Kept apart from the event log: frames are transient.
interface FrameState {
  image: string | null
  url: string
  setFrame: (image: string, url: string) => void
  clear: () => void
}

export const useFrameStore = create<FrameState>((set) => ({
  image: null,
  url: "",
  setFrame: (image, url) => set({ image, url }),
  clear: () => set({ image: null, url: "" }),
}))

interface TestState {
  testCases: TestCase[]
  bugs: BugReport[]
  setTestCases: (tc: TestCase[]) => void
  setBugs: (bugs: BugReport[]) => void
  addBug: (bug: BugReport) => void
}

export const useTestStore = create<TestState>((set) => ({
  testCases: [],
  bugs: [],
  setTestCases: (tc) => set({ testCases: tc }),
  setBugs: (bugs) => set({ bugs }),
  addBug: (bug) => set((state) => ({ bugs: [...state.bugs, bug] })),
}))

interface UIState {
  sidebarOpen: boolean
  theme: "light" | "dark"
  setSidebarOpen: (open: boolean) => void
  setTheme: (theme: "light" | "dark") => void
  toggleTheme: () => void
}

export const useUIStore = create<UIState>((set) => ({
  sidebarOpen: true,
  theme: "dark",
  setSidebarOpen: (open) => set({ sidebarOpen: open }),
  setTheme: (theme) => set({ theme }),
  toggleTheme: () => set((state) => ({ theme: state.theme === "light" ? "dark" : "light" })),
}))
