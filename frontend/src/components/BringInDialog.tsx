import { useEffect, useMemo, useState } from "react"
import { ChevronDown, ChevronRight } from "lucide-react"

import { bringIn, checkBringIn, type BringInChoices } from "../api/client"
import type { GitBringInCheck, GitConflictSide, GitMergeConflict } from "../api/types"
import { apiErrorCode, apiErrorMessage, apiErrorRawDetail } from "../api/errors"
import useDirtyNavigation from "../hooks/useDirtyNavigation"
import { chosenOverParts, discardCanvasEdits, discardFormEdits } from "../hooks/useProjectDirty"
import { useRequestKind } from "../hooks/useRequestKind"
import useToastStore from "../stores/useToastStore"
import { answer, under } from "../utils/answers"
import { clearingTheWay } from "../utils/clearingTheWay"
import { relativeTime } from "../utils/relativeTime"
import GitNavigationConfirm from "./GitNavigationConfirm"
import ModalShell from "./ModalShell"

type Take = "yours" | "theirs"

interface BringInDialogProps {
  remote: string
  /** The remote's default as the project last knew it, for the title before the Check. */
  defaultLabel: string
  onSave?: () => Promise<boolean>
  /** Saves since the last milestone: the push control opens the milestone dialog. */
  onPendingSaves: () => void
  /** The branch moved: the readiness, the branch list, the history and the remotes again. */
  onBroughtIn: () => Promise<void> | void
  onClose: () => void
}

/** Where a conflict sits in the dialog: its module file, or the other files. */
function groupOf(conflict: GitMergeConflict): string {
  return conflict.module_file ?? ""
}

/**
 * Bring a remote's latest default into the working branch. The Check runs as the dialog
 * opens; then the incoming milestones and every conflict, each with Yours or <default>,
 * and, when the pipelines were merged node by node, the whole choice for all of them.
 */
export default function BringInDialog({
  remote,
  defaultLabel,
  onSave,
  onPendingSaves,
  onBroughtIn,
  onClose,
}: BringInDialogProps) {
  const addToast = useToastStore((s) => s.addToast)
  const navigation = useDirtyNavigation(onSave)
  const life = useRequestKind()
  const [check, setCheck] = useState<GitBringInCheck | null>(null)
  const [refusal, setRefusal] = useState<string | null>(null)
  const [checking, setChecking] = useState(true)
  const [bringing, setBringing] = useState(false)
  const [choices, setChoices] = useState<Record<string, Take>>({})
  const [whole, setWhole] = useState<Take | null>(null)
  const [problem, setProblem] = useState<{ path: string; message: string } | null>(null)
  const [attempt, setAttempt] = useState(0)

  useEffect(() => {
    void answer([under(life)], checkBringIn(remote), {
      ok: (res) => {
        setCheck(res)
        setRefusal(null)
        setChoices({})
        setWhole(null)
        setProblem(res.unloadable ?? null)
      },
      failed: (err) => {
        if (apiErrorCode(err) === "pending_saves") {
          onPendingSaves()
          return
        }
        setRefusal(apiErrorMessage(err, "unknown error"))
      },
    }, { inFlight: setChecking })
  }, [remote, attempt, life, onPendingSaves])

  const defaultName = check?.default_branch ?? defaultLabel
  const pipelineConflicts = useMemo(
    () => (check?.conflicts ?? []).filter((c) => c.module_file !== null),
    [check],
  )
  const settled = (conflict: GitMergeConflict) =>
    choices[conflict.id] !== undefined || (whole !== null && conflict.module_file !== null)
  const complete =
    check !== null &&
    !check.up_to_date &&
    check.conflicts.every(settled) &&
    (check.unloadable === null || whole !== null)

  const groups = useMemo(() => {
    const byGroup = new Map<string, GitMergeConflict[]>()
    for (const conflict of check?.conflicts ?? []) {
      const key = groupOf(conflict)
      byGroup.set(key, [...(byGroup.get(key) ?? []), conflict])
    }
    // The module files first, then the other files.
    return [...byGroup.entries()].sort(([a], [b]) => (a === "" ? 1 : b === "" ? -1 : a.localeCompare(b)))
  }, [check])

  const choose = (conflict: GitMergeConflict, take: Take) => {
    setChoices((prev) => ({ ...prev, [conflict.id]: take }))
    if (conflict.module_file !== null) setWhole(null)
  }
  const chooseWhole = (take: Take) => {
    setWhole(take)
    // The whole choice settles every pipeline conflict: their own choices go.
    setChoices((prev) => Object.fromEntries(Object.entries(prev).filter(([id]) => !pipelineConflicts.some((c) => c.id === id))))
  }

  const doBringIn = (checked: GitBringInCheck) => {
    const body: BringInChoices = {
      working_branch: checked.working_branch,
      default_branch: checked.default_branch,
      default_sha: checked.default_sha,
      working_sha: checked.working_sha,
      choices: Object.entries(choices).map(([id, take]) => ({ id, take })),
      whole_pipelines: whole,
    }
    void answer(chosenOverParts(), clearingTheWay((...settledFiles) => bringIn(remote, body, ...settledFiles)), {
      ok: () => {
        discardCanvasEdits()
        return answer([under(life)], discardFormEdits(), {
          ok: () => {
            addToast("success", `Brought in the latest ${checked.default_branch}`)
            onClose()
            return onBroughtIn()
          },
        })
      },
      stale: async (outcome) => {
        if ("value" in outcome) {
          addToast("success", `Brought in the latest ${checked.default_branch}`)
          await onBroughtIn()
        }
      },
      failed: (err) => {
        // Save first, or recording files changed outside Haute, made a save: the milestone
        // comes first, then the Check again.
        if (apiErrorCode(err) === "pending_saves") {
          onPendingSaves()
          return
        }
        if (apiErrorCode(err) === "git_merge_unloadable") {
          const path = apiErrorRawDetail(err)?.path
          setProblem({ path: typeof path === "string" ? path : "", message: apiErrorMessage(err, "") })
          return
        }
        const message = apiErrorMessage(err, "unknown error")
        if (message.includes("changed since you checked")) {
          setAttempt((n) => n + 1)
          return
        }
        addToast("error", `Couldn't bring in ${checked.default_branch}: ${message}`)
        void onBroughtIn()
      },
    }, { inFlight: setBringing })
  }

  const onBringInClick = () => {
    if (!check || !complete) return
    const checked = check
    navigation.guard(
      () => doBringIn(checked),
      `Save them before bringing in ${checked.default_branch}?`,
    )
  }

  return (
    <ModalShell ariaLabel={`Bring in ${defaultName}`} onClose={bringing ? () => {} : onClose} width="w-[640px]" testId="bring-in-dialog">
      <div className="flex flex-col gap-3 p-4 max-h-[80vh] overflow-y-auto">
        <h2 className="text-[14px] font-semibold" style={{ color: "var(--text-primary)" }}>
          Bring in {defaultName} from {remote}
        </h2>

        {checking && (
          <p data-testid="bring-in-checking" className="text-[12px]" style={{ color: "var(--text-muted)" }}>
            Checking {remote}…
          </p>
        )}
        {!checking && refusal && (
          <p data-testid="bring-in-refusal" className="text-[12px]" style={{ color: "var(--danger)" }}>
            {refusal}
          </p>
        )}
        {!checking && check?.up_to_date && (
          <p data-testid="bring-in-up-to-date" className="text-[12px]" style={{ color: "var(--text-secondary)" }}>
            {check.working_branch} has the latest {check.default_branch}.
          </p>
        )}

        {!checking && check && !check.up_to_date && (
          <>
            <section data-testid="bring-in-incoming" className="flex flex-col gap-1">
              <h3 className="text-[11px] font-medium uppercase tracking-wider" style={{ color: "var(--text-muted)" }}>
                Coming in
              </h3>
              {check.incoming.map((commit) => (
                <div key={commit.sha} data-testid="bring-in-incoming-commit" className="flex items-center gap-2 text-[12px]">
                  <span className="flex-1 truncate" style={{ color: "var(--text-primary)" }}>{commit.subject}</span>
                  <span className="shrink-0 text-[10px]" style={{ color: "var(--text-muted)" }}>
                    {commit.author} · {relativeTime(new Date(commit.timestamp))}
                  </span>
                </div>
              ))}
              {check.incoming_more > 0 && (
                <span className="text-[11px]" style={{ color: "var(--text-muted)" }}>and {check.incoming_more} more</span>
              )}
            </section>

            {(check.conflicts.length > 0 || check.pipelines_merged) && (
              <section data-testid="bring-in-conflicts" className="flex flex-col gap-2">
                <h3 className="text-[11px] font-medium uppercase tracking-wider" style={{ color: "var(--text-muted)" }}>
                  Choose a version
                </h3>
                {check.pipelines_merged && (
                  <div className="flex gap-2">
                    <WholeButton testId="bring-in-whole-yours" active={whole === "yours"} onClick={() => chooseWhole("yours")}>
                      Keep all your pipelines
                    </WholeButton>
                    <WholeButton testId="bring-in-whole-theirs" active={whole === "theirs"} onClick={() => chooseWhole("theirs")}>
                      Take all of {check.default_branch}&apos;s pipelines
                    </WholeButton>
                  </div>
                )}
                {problem && (
                  <p data-testid="bring-in-unloadable" className="text-[12px]" style={{ color: "var(--danger)" }}>
                    {problem.path ? `${problem.path}: ` : ""}{problem.message}
                  </p>
                )}
                {groups.map(([group, conflicts]) => (
                  <div key={group || "files"} data-testid="bring-in-group" className="flex flex-col gap-1">
                    <span className="text-[11px] font-mono" style={{ color: "var(--text-secondary)" }}>{group || "Files"}</span>
                    {conflicts.map((conflict) => (
                      <ConflictRow
                        key={conflict.id}
                        conflict={conflict}
                        defaultName={check.default_branch}
                        take={choices[conflict.id] ?? (whole !== null && conflict.module_file !== null ? whole : null)}
                        onChoose={(take) => choose(conflict, take)}
                      />
                    ))}
                  </div>
                ))}
              </section>
            )}
          </>
        )}

        {navigation.confirm && <GitNavigationConfirm {...navigation.confirm} />}

        <div className="flex justify-end gap-2 pt-1">
          <button
            type="button"
            onClick={onClose}
            disabled={bringing}
            className="px-2.5 py-1 text-[12px] font-medium rounded-md disabled:opacity-50"
            style={{ color: "var(--text-secondary)" }}
          >
            Cancel
          </button>
          {check && !check.up_to_date && (
            <button
              type="button"
              data-testid="bring-in-go"
              onClick={onBringInClick}
              disabled={!complete || bringing}
              className="px-2.5 py-1 text-[12px] font-semibold rounded-md disabled:opacity-50 disabled:cursor-not-allowed"
              style={{ background: "var(--structure-action)", color: "var(--text-on-accent)" }}
            >
              {bringing ? "Bringing in…" : "Bring in"}
            </button>
          )}
        </div>
      </div>
    </ModalShell>
  )
}

function WholeButton({ testId, active, onClick, children }: { testId: string; active: boolean; onClick: () => void; children: React.ReactNode }) {
  return (
    <button
      type="button"
      data-testid={testId}
      aria-pressed={active}
      onClick={onClick}
      className="px-2 py-1 text-[11px] rounded-md"
      style={{
        border: `1px solid ${active ? "var(--accent)" : "var(--border)"}`,
        background: active ? "var(--accent-soft)" : "transparent",
        color: "var(--text-primary)",
      }}
    >
      {children}
    </button>
  )
}

function ConflictRow({
  conflict,
  defaultName,
  take,
  onChoose,
}: {
  conflict: GitMergeConflict
  defaultName: string
  take: Take | null
  onChoose: (take: Take) => void
}) {
  const [open, setOpen] = useState(false)
  const label =
    conflict.kind === "module"
      ? "Module code"
      : conflict.kind === "interface"
        ? `${conflict.label} inputs and outputs`
        : conflict.label
  return (
    <div data-testid="bring-in-conflict" className="flex flex-col gap-1 rounded-md px-2 py-1.5" style={{ border: "1px solid var(--border)" }}>
      <div className="flex items-center gap-2">
        <button
          type="button"
          data-testid="bring-in-conflict-toggle"
          onClick={() => setOpen((o) => !o)}
          className="flex items-center gap-1 flex-1 min-w-0 text-left text-[12px] font-mono"
          style={{ color: "var(--text-primary)" }}
        >
          {open ? <ChevronDown size={12} /> : <ChevronRight size={12} />}
          <span className="truncate">{label}</span>
        </button>
        <ChoiceButton testId="bring-in-yours" active={take === "yours"} onClick={() => onChoose("yours")}>Yours</ChoiceButton>
        <ChoiceButton testId="bring-in-theirs" active={take === "theirs"} onClick={() => onChoose("theirs")}>{defaultName}</ChoiceButton>
      </div>
      {open && (
        <div data-testid="bring-in-sides" className="grid grid-cols-2 gap-2">
          <ConflictSides side={conflict.yours} heading="Yours" />
          <ConflictSides side={conflict.theirs} heading={defaultName} />
        </div>
      )}
    </div>
  )
}

function ChoiceButton({ testId, active, onClick, children }: { testId: string; active: boolean; onClick: () => void; children: React.ReactNode }) {
  return (
    <button
      type="button"
      data-testid={testId}
      aria-pressed={active}
      onClick={onClick}
      className="shrink-0 px-2 py-0.5 text-[11px] rounded-md"
      style={{
        border: `1px solid ${active ? "var(--accent)" : "var(--border)"}`,
        background: active ? "var(--accent-soft)" : "transparent",
        color: "var(--text-primary)",
      }}
    >
      {children}
    </button>
  )
}

function Text({ text }: { text: string }) {
  return (
    <pre className="text-[11px] font-mono whitespace-pre-wrap break-words max-h-64 overflow-auto rounded px-1.5 py-1" style={{ background: "var(--bg-input)", color: "var(--text-primary)" }}>
      {text}
    </pre>
  )
}

function ConflictSides({ side, heading }: { side: GitConflictSide; heading: string }) {
  const unshown = (what: string) => <span className="text-[11px]" style={{ color: "var(--text-muted)" }}>{what}</span>
  return (
    <div data-testid="bring-in-side" className="flex flex-col gap-1 min-w-0">
      <span className="text-[11px] font-medium" style={{ color: "var(--text-secondary)" }}>
        {heading} · {side.state}
      </span>
      {side.too_large && unshown("too large to show")}
      {side.inputs.length > 0 && (
        <span data-testid="bring-in-side-inputs" className="text-[11px] font-mono" style={{ color: "var(--text-secondary)" }}>
          {side.inputs.join(", ")}
        </span>
      )}
      {side.code != null && <Text text={side.code} />}
      {side.settings != null && <Text text={side.settings} />}
      {side.text != null && <Text text={side.text} />}
      {side.files.map((file) => (
        <div key={file.path} className="flex flex-col gap-0.5">
          <span className="text-[11px] font-mono" style={{ color: "var(--text-secondary)" }}>{file.path} · {file.state}</span>
          {file.text != null ? <Text text={file.text} /> : file.binary ? unshown("not text") : file.too_large ? unshown("too large to show") : null}
        </div>
      ))}
    </div>
  )
}
