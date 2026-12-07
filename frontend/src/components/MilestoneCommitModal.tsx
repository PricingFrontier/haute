import { useEffect, useMemo, useState } from "react"
import { AlertTriangle } from "lucide-react"

import { ApiError, commitMilestone, getVersionLabels, parseGitMilestoneFork } from "../api/client"
import type { GitMilestoneFork, GitVersionLabel } from "../api/types"
import { useRequestKind } from "../hooks/useRequestKind"
import useGitStore, { gitStorePart } from "../stores/useGitStore"
import useToastStore from "../stores/useToastStore"
import { apiErrorMessage } from "../api/errors"
import { answer, ask, under } from "../utils/answers"
import { relativeTime } from "../utils/relativeTime"
import { BUMP_SIZES, nextVersionLabels, type BumpSize } from "../utils/versionLabels"
import ModalShell from "./ModalShell"

const BUMP_NAMES: Record<BumpSize, string> = { major: "Major", minor: "Minor", patch: "Patch" }

interface MilestoneCommitModalProps {
  onConfirmed: () => void
  onClose: () => void
}

const MAX_MESSAGE_LENGTH = 500

/** What a commit whose pre-commit hook found no uv says after its milestone is named. */
const CHECKS_LEFT_TO_CI =
  "uv wasn't found on this computer, so ruff didn't check this commit. " +
  "Check it where uv is installed, such as CI, before merging."

/**
 * Commit (S7/S18): record a milestone on the working branch by merging
 * the ledger's accumulated saves. The user supplies a required message (rides
 * the merge commit) and an optional version label (an annotated git tag — the
 * actuarial "_v2.0_FINAL" instinct, given a sound substrate).
 */
export default function MilestoneCommitModal({ onConfirmed, onClose }: MilestoneCommitModalProps) {
  const status = useGitStore((s) => s.status)
  const loadStatus = useGitStore((s) => s.loadStatus)
  const notifyMilestoneCommitted = useGitStore((s) => s.notifyMilestoneCommitted)
  const addToast = useToastStore((s) => s.addToast)

  const [message, setMessage] = useState("")
  const [versionLabel, setVersionLabel] = useState("")
  const [busy, setBusy] = useState(false)
  // U4/D4: set when committing would fork the remote — drives the warn +
  // "commit anyway (creates a fork)" confirm instead of a generic error.
  const [fork, setFork] = useState<GitMilestoneFork | null>(null)
  // The labels taken, newest first: listed under the box and numbered from by the bump
  // buttons, which wait for them. A read that fails leaves the box to be typed in.
  const [labels, setLabels] = useState<GitVersionLabel[] | null>(null)
  const life = useRequestKind()

  useEffect(() => {
    const asked = ask([under(life)])
    void asked.answer((signal) => getVersionLabels({ signal }), {
      ok: (res) => setLabels(res.labels),
      failed: (err) => addToast("error", `Could not read the version labels: ${apiErrorMessage(err, "unknown error")}`),
    })
    return () => asked.release()
  }, [life, addToast])

  const next = useMemo(() => labels && nextVersionLabels(labels.map((l) => l.label)), [labels])

  const trimmed = message.trim()
  // The flow only opens this modal once the working branch is ready, but guard
  // defensively: a non-ready status means there's nothing valid to commit onto.
  const ready = !status || status.state === "ready"
  const canSubmit =
    ready && trimmed !== "" && trimmed.length <= MAX_MESSAGE_LENGTH && !busy

  const submit = async (allowFork = false) => {
    if (!canSubmit) return
    const label = versionLabel.trim() || null
    const refused = (detail: string) => addToast("error", `Could not commit: ${detail}`)
    // The commit and what it tells the app belong to the git store; the dialog's own state
    // and its close, to the dialog.
    const here = ask([under(life)])
    try {
      await answer([gitStorePart()], commitMilestone(trimmed, label, { allowFork }), {
        ok: (result, asked) => asked.answer(loadStatus({ refresh: true }), { // not a read begun before the action
          ok: () => {
            notifyMilestoneCommitted() // refresh an open Git panel + select the new milestone (S38)
            const committed = label
              ? `Committed milestone ${result.short_sha} (${label})`
              : `Committed milestone ${result.short_sha}`
            // The project's hook found no uv, so ruff didn't check this commit: a warning that
            // stays, since it is the editor's one sign of the skip.
            if (result.checks_left_to_ci) addToast("warning", `${committed}. ${CHECKS_LEFT_TO_CI}`, undefined, { sticky: true })
            else addToast("success", committed)
            here.apply(onConfirmed)
          },
        }),
        failed: (err, asked) => {
          // U4/D4: a 409 means committing now would fork the remote — surface the
          // warn + "commit anyway" confirm rather than a dead-end error toast.
          if (!(err instanceof ApiError && err.status === 409)) return refused(apiErrorMessage(err, "unknown error"))
          const body = (err.body as { detail?: unknown } | undefined)?.detail
          return asked.answer(parseGitMilestoneFork(body), {
            ok: (parsed) => {
              if (parsed) here.apply(() => setFork(parsed))
              // A structured 409 this client cannot read: name the status rather
              // than print the unread body.
              else if (typeof body === "object" && body !== null) refused(err.message)
              else refused(apiErrorMessage(err, "unknown error"))
            },
            failed: (parseError) => refused(apiErrorMessage(parseError, "malformed fork response")),
          })
        },
      }, { inFlight: setBusy })
    } finally {
      here.release()
    }
  }

  return (
    <ModalShell
      ariaLabel="Commit a milestone"
      onClose={onClose}
      width="w-[460px]"
      testId="milestone-commit-modal"
    >
      <div className="px-4 py-3" style={{ borderBottom: "1px solid var(--border)" }}>
        <h2 className="text-sm font-semibold" style={{ color: "var(--text-primary)" }}>
          Commit
        </h2>
        <p className="text-[12px] mt-0.5" style={{ color: "var(--text-muted)" }}>
          Record a milestone on{" "}
          <span className="font-mono">{status?.working_branch ?? "your working branch"}</span> from
          the saves since the last one.
        </p>
      </div>

      <form
        className="p-4 flex flex-col gap-3"
        onSubmit={(e) => {
          e.preventDefault()
          if (!fork) void submit()
        }}
      >
        <div>
          <label
            htmlFor="milestone-message"
            className="text-[11px] font-medium block mb-1"
            style={{ color: "var(--text-muted)" }}
          >
            What changed in this version?
          </label>
          <textarea
            id="milestone-message"
            data-testid="milestone-message"
            value={message}
            onChange={(e) => setMessage(e.target.value)}
            autoFocus
            rows={3}
            placeholder="e.g. New age banding + competitor uplift"
            className="w-full px-3 py-1.5 text-[13px] rounded-md focus:outline-none focus:ring-2 resize-none"
            style={{
              background: "var(--bg-input)",
              border: "1px solid var(--border)",
              color: "var(--text-primary)",
              caretColor: "var(--accent)",
            }}
            aria-invalid={!canSubmit && trimmed !== ""}
            aria-describedby={trimmed.length > MAX_MESSAGE_LENGTH ? "milestone-message-limit" : undefined}
          />
          {trimmed.length > MAX_MESSAGE_LENGTH && (
            <p id="milestone-message-limit" role="alert" className="text-[11px] mt-1" style={{ color: "var(--danger)" }}>
              Milestone messages must be 500 characters or fewer.
            </p>
          )}
        </div>

        <div>
          <label
            htmlFor="milestone-version"
            className="text-[11px] font-medium block mb-1"
            style={{ color: "var(--text-muted)" }}
          >
            Version label (optional)
          </label>
          <div className="flex items-center gap-1.5">
            <input
              id="milestone-version"
              data-testid="milestone-version"
              value={versionLabel}
              onChange={(e) => setVersionLabel(e.target.value)}
              className="flex-1 min-w-0 px-3 py-1.5 text-[13px] rounded-md focus:outline-none focus:ring-2"
              style={{
                background: "var(--bg-input)",
                border: "1px solid var(--border)",
                color: "var(--text-primary)",
                caretColor: "var(--accent)",
              }}
            />
            {next &&
              BUMP_SIZES.map((size) => {
                const pressed = versionLabel.trim() === next[size]
                return (
                  <button
                    key={size}
                    type="button"
                    data-testid={`milestone-bump-${size}`}
                    aria-pressed={pressed}
                    title={next[size]}
                    onClick={() => setVersionLabel(next[size])}
                    className="shrink-0 px-2 py-1.5 text-[11px] rounded-md"
                    style={{
                      border: `1px solid ${pressed ? "var(--accent)" : "var(--border)"}`,
                      background: pressed ? "var(--accent-soft)" : "transparent",
                      color: "var(--text-primary)",
                    }}
                  >
                    {BUMP_NAMES[size]}
                  </button>
                )
              })}
          </div>
          {labels && labels.length > 0 && (
            <ul
              aria-label="Version labels taken"
              data-testid="milestone-labels-taken"
              className="flex flex-wrap gap-1 mt-1.5 max-h-14 overflow-y-auto"
            >
              {labels.map((l) => (
                <li
                  key={l.label}
                  title={`${relativeTime(new Date(l.timestamp))} · ${l.message}`}
                  className="px-1.5 py-0.5 text-[11px] font-mono rounded"
                  style={{ border: "1px solid var(--border)", color: "var(--text-muted)" }}
                >
                  {l.label}
                </li>
              ))}
            </ul>
          )}
        </div>

        {fork ? (
          <div data-testid="milestone-fork-confirm" className="flex flex-col gap-2 pt-1">
            <div
              className="flex items-start gap-1.5 text-[12px]"
              style={{ color: "var(--danger)" }}
            >
              <AlertTriangle size={14} className="mt-0.5 shrink-0" />
              <span>{fork.message}</span>
            </div>
            <div className="flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setFork(null)}
                className="px-3 py-1.5 text-[12px] font-medium rounded-md transition-colors"
                style={{ color: "var(--text-secondary)" }}
              >
                Back
              </button>
              <button
                type="button"
                data-testid="milestone-fork-anyway"
                disabled={busy}
                onClick={() => void submit(true)}
                className="px-4 py-1.5 text-[12px] font-semibold rounded-md transition-colors disabled:opacity-50"
                style={{ background: "var(--danger)", color: "var(--text-on-accent)" }}
              >
                {busy ? "Committing…" : "Commit anyway (creates a fork)"}
              </button>
            </div>
          </div>
        ) : (
          <div className="flex justify-end gap-2 pt-1">
            <button
              type="button"
              onClick={onClose}
              className="px-3 py-1.5 text-[12px] font-medium rounded-md transition-colors"
              style={{ color: "var(--text-secondary)" }}
            >
              Cancel
            </button>
            <button
              type="submit"
              data-testid="milestone-confirm"
              disabled={!canSubmit}
              className="px-4 py-1.5 text-[12px] font-semibold rounded-md transition-colors disabled:opacity-50 disabled:cursor-not-allowed hover:bg-[var(--structure-action-hover)] disabled:hover:bg-[var(--structure-action)]"
              style={{ background: "var(--structure-action)", color: "var(--text-on-accent)" }}
            >
              {busy ? "Committing…" : "Commit"}
            </button>
          </div>
        )}
      </form>
    </ModalShell>
  )
}
