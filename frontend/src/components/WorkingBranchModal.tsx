import { useEffect, useState } from "react"

import { setGitIdentity, setWorkingBranch } from "../api/client"
import { useRequestKind } from "../hooks/useRequestKind"
import useGitStore, { gitStorePart } from "../stores/useGitStore"
import useToastStore from "../stores/useToastStore"
import { apiErrorMessage } from "../api/errors"
import { answer, ask, under } from "../utils/answers"
import { GitIdentityFields, ModalFormActions, ModalFormHeader, ModalTextInput } from "./ModalForm"
import BrokenPairs from "./BrokenPairs"
import ModalShell from "./ModalShell"
import { clearingTheWay } from "../utils/clearingTheWay"

interface WorkingBranchModalProps {
  /** Called after the working branch has been set and status reloaded. */
  onConfirmed: () => void
  onClose: () => void
}

const CREATE_SENTINEL = "__create__"
// A teammate's branch is chosen by its place in the list: names can repeat across remotes.
const TEAMMATE_PREFIX = "__teammate__:"
/** A teammate's branch as a choice: its remote and name, which a remote's listing holds once. */
const teammateChoice = (b: { remote: string; name: string }) => TEAMMATE_PREFIX + JSON.stringify([b.remote, b.name])

/**
 * Startup / save-gate modal (S5, S13, S27): choose the working branch for this
 * clone. Shows the eligible existing branches plus a "create new" option, and —
 * when git commit identity is missing — an inline identity sub-form with a
 * set-globally checkbox (question 3). Confirming records the branch (spawning
 * its ledger) and, when a save was queued behind it, lets that save proceed.
 */
export default function WorkingBranchModal({ onConfirmed, onClose }: WorkingBranchModalProps) {
  const status = useGitStore((s) => s.status)
  const loadStatus = useGitStore((s) => s.loadStatus)
  const addToast = useToastStore((s) => s.addToast)

  const eligible = status?.eligible_branches ?? []
  const remoteBranches = useGitStore((s) => s.remoteBranches)
  const loadBranches = useGitStore((s) => s.loadBranches)
  // The teammates' branches come with the shared branch list, read without a fetch.
  useEffect(() => {
    void loadBranches().catch(() => {})
  }, [loadBranches])
  const identityNeeded = status ? !status.identity_set : false

  // Default selection (S5/S27): the currently checked-out branch when it's
  // eligible, else the first eligible branch, else "create new". A project left
  // on an earlier version starts on "create new": an existing branch would open
  // its latest save, and only a new branch keeps the version open now.
  const detached = status?.state === "detached"
  const current = status?.current_branch ?? ""
  const defaultChoice = detached
    ? CREATE_SENTINEL
    : eligible.includes(current)
      ? current
      : (eligible[0] ?? CREATE_SENTINEL)
  const [choice, setChoice] = useState<string>(defaultChoice)
  const [newBranch, setNewBranch] = useState("")
  const [userName, setUserName] = useState(status?.user_name ?? "")
  const [userEmail, setUserEmail] = useState(status?.user_email ?? "")
  const [setGlobal, setSetGlobal] = useState(false)
  const [busy, setBusy] = useState(false)
  const life = useRequestKind()

  const creating = choice === CREATE_SENTINEL
  const teammate = choice.startsWith(TEAMMATE_PREFIX)
    ? remoteBranches.find((b) => teammateChoice(b) === choice)
    : undefined
  const branchName = creating ? newBranch.trim() : (teammate?.name ?? choice)
  const identityOk = !identityNeeded || (userName.trim() !== "" && userEmail.trim() !== "")
  const canSubmit = branchName !== "" && identityOk && !busy

  const submit = async () => {
    if (!canSubmit) return
    const refused = (err: unknown) => {
      const detail = apiErrorMessage(err, "unknown error")
      addToast("error", `Could not set working branch: ${detail}`)
      void loadStatus({ refresh: true }) // a held file can leave the clone interrupted
    }
    // The identity, the branch and what they tell the app belong to the git store; going on
    // to the queued action belongs to this dialog, which a close ends.
    const here = ask([under(life)])
    try {
      const identity = identityNeeded ? setGitIdentity(userName.trim(), userEmail.trim(), setGlobal) : Promise.resolve(null)
      await answer([gitStorePart()], identity, {
        ok: (_, asked) => asked.answer(clearingTheWay((...settled) => teammate === undefined
          ? setWorkingBranch(branchName, creating, ...settled)
          : setWorkingBranch(branchName, false, { ...settled[0], remote: teammate.remote })), {
          ok: () => asked.answer(loadStatus({ refresh: true }), { // not a read begun before the action
            ok: () => {
              addToast("success", `Working branch set to ${branchName}`)
              here.apply(onConfirmed)
            },
          }),
          failed: refused,
        }),
        failed: refused,
      }, { inFlight: setBusy })
    } finally {
      here.release()
    }
  }

  // An invalid project can be so for more than one reason: each is said.
  const invalidReasons = status?.state === "invalid" ? status.errors : []

  return (
    <ModalShell
      ariaLabel="Choose working branch"
      onClose={onClose}
      width="w-[440px]"
      testId="working-branch-modal"
    >
      <ModalFormHeader title="Choose a working branch">
        Saves are recorded against this branch. You can change it later from the Git panel.
      </ModalFormHeader>

      <form
        className="p-4 flex flex-col gap-3"
        onSubmit={(e) => {
          e.preventDefault()
          void submit()
        }}
      >
        {invalidReasons.length > 0 && (
          <ul
            data-testid="working-branch-invalid"
            className="text-[12px] px-2.5 py-1.5 rounded-md flex flex-col gap-1"
            style={{ background: "var(--bg-input)", color: "var(--danger)" }}
          >
            {invalidReasons.map((reason, index) => (
              <li key={index}>{reason}</li>
            ))}
          </ul>
        )}

        {/* A repair that leaves the project ready answers the chooser, as a choice does. */}
        <BrokenPairs onRepaired={(next) => { if (next?.state === "ready") onConfirmed() }} />

        <div>
          <label
            htmlFor="working-branch-select"
            className="text-[11px] font-medium block mb-1"
            style={{ color: "var(--text-muted)" }}
          >
            Branch
          </label>
          <select
            id="working-branch-select"
            data-testid="working-branch-select"
            value={choice}
            onChange={(e) => setChoice(e.target.value)}
            className="w-full px-2.5 py-1.5 text-[13px] rounded-md focus:outline-none focus:ring-2"
            style={{
              background: "var(--bg-input)",
              border: "1px solid var(--border)",
              color: "var(--text-primary)",
            }}
          >
            {eligible.map((b) => (
              <option key={b} value={b}>
                {b}
              </option>
            ))}
            {[...new Set(remoteBranches.map((b) => b.remote))].map((remote) => (
              <optgroup key={remote} label={remote} data-testid="working-branch-teammates">
                {remoteBranches.map((b) => b.remote === remote && (
                  <option key={`${remote}/${b.name}`} value={teammateChoice(b)}>
                    {b.name}
                  </option>
                ))}
              </optgroup>
            ))}
            <option value={CREATE_SENTINEL}>+ Create new branch…</option>
          </select>
          {detached && (
            <p
              data-testid="working-branch-detached"
              className="text-[11px] mt-1"
              style={{ color: "var(--text-muted)" }}
            >
              Choosing an existing branch opens its latest save; the version open now is kept
              only by a new branch.
            </p>
          )}
        </div>

        {creating && (
          <div>
            <label
              htmlFor="working-branch-new"
              className="text-[11px] font-medium block mb-1"
              style={{ color: "var(--text-muted)" }}
            >
              New branch name
            </label>
            <ModalTextInput
              id="working-branch-new"
              data-testid="working-branch-new"
              value={newBranch}
              onChange={(e) => setNewBranch(e.target.value)}
              autoFocus
              placeholder="e.g. motor-pricing-2026"
            />
          </div>
        )}

        {identityNeeded && (
          <div
            className="flex flex-col gap-2 pt-2"
            style={{ borderTop: "1px solid var(--border)" }}
          >
            <p className="text-[12px]" style={{ color: "var(--text-secondary)" }}>
              Git needs a name and email to record saves.
            </p>
            <GitIdentityFields
              testIdPrefix="identity"
              name={userName}
              email={userEmail}
              setGlobal={setGlobal}
              onNameChange={setUserName}
              onEmailChange={setUserEmail}
              onSetGlobalChange={setSetGlobal}
            />
          </div>
        )}

        <ModalFormActions
          onCancel={onClose}
          submitLabel="Use this branch"
          busyLabel="Setting…"
          busy={busy}
          disabled={!canSubmit}
          submitTestId="working-branch-confirm"
        />
      </form>
    </ModalShell>
  )
}
