import { useEffect } from "react"
import { CheckCircle2, AlertCircle, AlertTriangle, Info, X } from "lucide-react"
import useToastStore from "../stores/useToastStore"
import { STATUS_COLORS } from "../theme/colors"

export interface ToastMessage {
  id: string
  type: "success" | "error" | "info" | "warning"
  text: string
  /** A button beside the text, such as Undo, which also dismisses the toast. */
  action?: { label: string; run: () => void }
  /** Stays until dismissed, as an error toast does: a notice the reader must not miss. */
  sticky?: boolean
}

const icons = {
  success: CheckCircle2,
  error: AlertCircle,
  info: Info,
  warning: AlertTriangle,
}

const accentColors = {
  success: "var(--success)",
  error: "var(--danger)",
  info: STATUS_COLORS.info,
  warning: "var(--warning-strong)",
}

function ToastItem({ toast, onDismiss }: { toast: ToastMessage; onDismiss: (id: string) => void }) {
  const Icon = icons[toast.type]
  const accent = accentColors[toast.type]

  useEffect(() => {
    if (toast.type === "error" || toast.sticky) return
    const timer = setTimeout(() => onDismiss(toast.id), 3000)
    return () => clearTimeout(timer)
  }, [toast.id, toast.type, toast.sticky, onDismiss])

  return (
    <div
      data-testid="toast-notification"
      role="alert"
      className="px-4 py-2.5 rounded-lg shadow-xl flex items-center gap-2.5 text-[12px] font-medium animate-slide-in min-w-[240px] max-w-[380px]"
      style={{
        background: "var(--bg-panel)",
        color: "var(--text-primary)",
        border: "1px solid var(--border-bright)",
      }}
    >
      <Icon size={14} style={{ color: accent }} className="shrink-0" />
      <span className="flex-1 whitespace-pre-line" style={{ color: "var(--text-primary)" }}>{toast.text}</span>
      {toast.action !== undefined && (
        <button
          type="button"
          onClick={() => {
            onDismiss(toast.id)
            toast.action?.run()
          }}
          className="toolbar-btn shrink-0 rounded px-1.5 py-0.5 text-[12px] font-semibold"
          style={{ color: "var(--text-accent)" }}
        >
          {toast.action.label}
        </button>
      )}
      <button
        onClick={() => onDismiss(toast.id)}
        aria-label="Dismiss notification"
        className="p-0.5 rounded shrink-0 hover-bg"
        style={{ color: "var(--text-muted)" }}
      >
        <X size={12} />
      </button>
    </div>
  )
}

export default function ToastContainer() {
  const toasts = useToastStore((s) => s.toasts)
  const onDismiss = useToastStore((s) => s.dismissToast)
  if (toasts.length === 0) return null

  return (
    <div className="fixed bottom-4 right-4 z-50 flex flex-col gap-2 items-end" aria-live="polite">
      {toasts.map((t) => (
        <ToastItem key={t.id} toast={t} onDismiss={onDismiss} />
      ))}
    </div>
  )
}
