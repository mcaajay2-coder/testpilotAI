"use client"

import * as React from "react"
import type { ToastActionElement, Toast } from "@/components/ui/toast"

const TOAST_LIMIT = 3
const TOAST_REMOVE_DELAY = 300
// Toasts close themselves; errors stay a little longer so they can be read.
const TOAST_DURATION_MS = 4500
const TOAST_ERROR_DURATION_MS = 8000

type ActionType =
  | "ADD_TOAST"
  | "UPDATE_TOAST"
  | "DISMISS_TOAST"
  | "REMOVE_TOAST"

type ToastProps = Omit<Toast, "id">

type Action =
  | { type: "ADD_TOAST"; toast: Toast }
  | { type: "UPDATE_TOAST"; toast: Partial<Toast> & { id: string } }
  | { type: "DISMISS_TOAST"; toastId: string }
  | { type: "REMOVE_TOAST"; toastId: string }

interface State {
  toasts: Toast[]
}

const toastTimeouts = new Map<string, ReturnType<typeof setTimeout>>()

let dispatcher: (action: Action) => void

const addToRemoveQueue = (toastId: string) => {
  if (toastTimeouts.has(toastId)) return
  const timeout = setTimeout(() => {
    toastTimeouts.delete(toastId)
    dispatcher({ type: "REMOVE_TOAST", toastId })
  }, TOAST_REMOVE_DELAY)
  toastTimeouts.set(toastId, timeout)
}

export const reducer = (state: State, action: Action): State => {
  switch (action.type) {
    case "ADD_TOAST":
      return {
        ...state,
        toasts: [action.toast, ...state.toasts].slice(0, TOAST_LIMIT),
      }
    case "UPDATE_TOAST":
      return {
        ...state,
        toasts: state.toasts.map((t) =>
          t.id === action.toast.id ? { ...t, ...action.toast } : t
        ),
      }
    case "DISMISS_TOAST": {
      const { toastId } = action
      addToRemoveQueue(toastId)
      return {
        ...state,
        toasts: state.toasts.map((t) =>
          t.id === toastId ? { ...t, open: false } : t
        ),
      }
    }
    case "REMOVE_TOAST":
      return {
        ...state,
        toasts: state.toasts.filter((t) => t.id !== action.toastId),
      }
  }
}

let count = 0
function genId() {
  count = (count + 1) % Number.MAX_SAFE_INTEGER
  return count.toString()
}

type BaseProps = Omit<React.ComponentPropsWithoutRef<typeof Toast>, "id"> & {
  description?: React.ReactNode
  action?: ToastActionElement
  variant?: "default" | "destructive"
}

export function toast({ ...props }: BaseProps) {
  const id = genId()
  const update = (props: Partial<Toast> & { id: string }) =>
    dispatcher({ type: "UPDATE_TOAST", toast: { ...props, id } })
  const dismiss = () => dispatcher({ type: "DISMISS_TOAST", toastId: id })

  dispatcher({
    type: "ADD_TOAST",
    toast: {
      ...props,
      id,
      open: true,
      onOpenChange: (open: boolean) => {
        if (!open) dismiss()
      },
    },
  })
  setTimeout(dismiss, props.variant === "destructive" ? TOAST_ERROR_DURATION_MS : TOAST_DURATION_MS)

  return { id, dismiss, update }
}

const ToastContext = React.createContext<{
  toasts: Toast[]
  dispatcher: (action: Action) => void
}>({ toasts: [], dispatcher: () => {} })

export function ToastProvider({ children }: { children: React.ReactNode }) {
  const [state, dispatch] = React.useReducer(reducer, { toasts: [] })
  dispatcher = dispatch
  return (
    <ToastContext.Provider value={{ toasts: state.toasts, dispatcher: dispatch }}>
      {children}
    </ToastContext.Provider>
  )
}

export function useToast() {
  const context = React.useContext(ToastContext)
  return {
    ...context,
    toast,
    dismiss: (toastId: string) =>
      context.dispatcher({ type: "DISMISS_TOAST", toastId }),
  }
}

export function ToastContainer() {
  const { toasts, dispatcher: dispatch } = React.useContext(ToastContext)
  return (
    // pointer-events-none: the empty area of the container must never block clicks on the page.
    <div className="pointer-events-none fixed bottom-0 right-0 z-[100] flex w-full max-w-sm flex-col gap-2 p-4" role="status" aria-live="polite">
      {toasts.filter((t) => t.open !== false).map((t) => {
        const destructive = (t as { variant?: string }).variant === "destructive"
        return (
          <div key={t.id}
            className={`pointer-events-auto relative rounded-lg bg-background p-4 pr-9 text-foreground shadow-lg border ${destructive ? "border-red-500" : "border-border"}`}>
            {t.title && <h3 className="text-sm font-semibold">{t.title}</h3>}
            {t.description && <p className="text-sm opacity-90 break-words">{t.description}</p>}
            <button
              type="button"
              aria-label="Close notification"
              className="absolute right-2 top-2 rounded px-1 text-sm text-muted-foreground hover:text-foreground"
              onClick={() => dispatch({ type: "DISMISS_TOAST", toastId: t.id })}
            >
              ×
            </button>
          </div>
        )
      })}
    </div>
  )
}
