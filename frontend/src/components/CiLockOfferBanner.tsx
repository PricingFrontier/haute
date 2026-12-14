import { useState } from "react"
import { Info } from "lucide-react"

import { dismissCiLockOffer, turnOnCiLock } from "../api/client"
import { apiErrorMessage } from "../api/errors"
import useGitStore, { gitStorePart } from "../stores/useGitStore"
import useToastStore from "../stores/useToastStore"
import { answer } from "../utils/answers"

/**
 * The editor runs on a computer without uv in a project whose CI does not make the package
 * lock yet: CI can, and Push brings it in (specs/git-integration, Having CI make the lock).
 * Shown while the readiness offers it; Not now waits for the next server start.
 */
export default function CiLockOfferBanner() {
  const offered = useGitStore((s) => s.status?.ci_lock_offer === true)
  // The branch this tab shows, which the server holds the project to before writing.
  const workingBranch = useGitStore((s) => s.status?.working_branch ?? null)
  const loadStatus = useGitStore((s) => s.loadStatus)
  const addToast = useToastStore((s) => s.addToast)
  const [busy, setBusy] = useState(false)
  if (!offered || workingBranch === null) return null

  const turnOn = () =>
    answer([gitStorePart()], turnOnCiLock(workingBranch), {
      ok: (res, asked) => {
        const raised = res.haute_requirement === null ? "" : ` pyproject.toml now asks for ${res.haute_requirement}.`
        addToast("success", `Saved: CI makes the package lock once your next commit is pushed.${raised}`)
        return asked.answer(loadStatus({ refresh: true }), {})
      },
      // A refusal changed nothing, but one that stopped part-way left the clone interrupted:
      // the readiness read again shows Unfinished with Retry, and withholds the offer.
      failed: (err, asked) => {
        addToast("error", apiErrorMessage(err, "CI could not be set up to make the package lock."))
        return asked.answer(loadStatus({ refresh: true }), {})
      },
    }, { inFlight: setBusy })

  const notNow = () =>
    answer([gitStorePart()], dismissCiLockOffer(), {
      ok: (_, asked) => asked.answer(loadStatus({ refresh: true }), {}),
      failed: (err) => addToast("error", apiErrorMessage(err, "The offer could not be put away.")),
    }, { inFlight: setBusy })

  return (
    <div
      data-testid="ci-lock-offer-banner"
      role="status"
      className="flex items-center gap-2 px-3 py-2 text-[12px]"
      style={{
        background: "var(--accent-soft-faint)",
        borderBottom: "1px solid var(--border-subtle)",
        color: "var(--text-primary)",
      }}
    >
      <Info size={14} className="shrink-0" style={{ color: "var(--accent)" }} />
      <span className="flex-1">uv isn't on this computer. CI can make the project's package lock instead.</span>
      <button
        type="button"
        data-testid="ci-lock-offer-turn-on"
        disabled={busy}
        onClick={() => void turnOn()}
        className="shrink-0 rounded px-2 py-1 text-[11px] font-semibold disabled:opacity-60"
        style={{ color: "var(--accent)", background: "var(--accent-soft)", border: "1px solid var(--accent)" }}
      >
        Have CI make it
      </button>
      <button
        type="button"
        data-testid="ci-lock-offer-not-now"
        disabled={busy}
        onClick={() => void notNow()}
        className="shrink-0 rounded px-2 py-1 text-[11px] hover-bg disabled:opacity-60"
        style={{ color: "var(--text-muted)" }}
      >
        Not now
      </button>
    </div>
  )
}
