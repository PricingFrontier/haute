import { AlertTriangle, X } from "lucide-react"

import { dismissLockNotice } from "../api/client"
import { apiErrorMessage } from "../api/errors"
import useGitStore, { gitStorePart } from "../stores/useGitStore"
import useToastStore from "../stores/useToastStore"
import { answer } from "../utils/answers"
import { lockNoticeText } from "../utils/lockNotice"

/**
 * A git action in the editor changed the project's requirements.lock.txt: said until the
 * analyst dismisses it or haute serve restarts, from the readiness every load reads, so a
 * reload the action made itself (a restore's) still shows it.
 */
export default function LockNoticeBanner() {
  const notice = useGitStore((s) => s.status?.lock_notice ?? null)
  const loadStatus = useGitStore((s) => s.loadStatus)
  const addToast = useToastStore((s) => s.addToast)
  if (notice === null) return null

  const dismiss = () =>
    answer([gitStorePart()], dismissLockNotice(), {
      ok: (_, asked) => asked.answer(loadStatus({ refresh: true }), {}),
      failed: (err) => addToast("error", apiErrorMessage(err, "The notice could not be dismissed.")),
    })

  return (
    <div
      data-testid="lock-notice-banner"
      role="status"
      className="flex items-start gap-2 px-3 py-2 text-[12px]"
      style={{
        background: "var(--warning-soft, var(--accent-soft-faint))",
        borderBottom: "1px solid var(--warning-border)",
        color: "var(--text-primary)",
      }}
    >
      <AlertTriangle size={14} className="shrink-0 mt-0.5" style={{ color: "var(--warning-strong)" }} />
      <span className="flex-1">{lockNoticeText(notice)}</span>
      <button
        type="button"
        data-testid="lock-notice-dismiss"
        onClick={() => void dismiss()}
        aria-label="Dismiss the notice about requirements.lock.txt"
        className="p-0.5 rounded shrink-0 hover-bg"
        style={{ color: "var(--text-muted)" }}
      >
        <X size={12} />
      </button>
    </div>
  )
}
