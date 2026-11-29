import { useState } from "react"
import { GitBranch, RefreshCw } from "lucide-react"

import { refreshRemoteBranches } from "../api/client"
import type { GitRemoteBranch } from "../api/types"
import { apiErrorMessage } from "../api/errors"
import useGitStore, { gitStorePart } from "../stores/useGitStore"
import useToastStore from "../stores/useToastStore"
import { answer } from "../utils/answers"
import { relativeTime } from "../utils/relativeTime"

interface TeammateBranchesProps {
  /** Another branch action is running: Open waits for it. */
  anyBusy: boolean
  /** Open a teammate's branch: the branch manager's switch, with its remote. */
  onOpen: (branch: GitRemoteBranch) => void
}

/** The branch manager's teammates' section: each remote's branches the project does not
 *  have, as the last fetch left them, with Refresh (every remote fetched) and Open. */
export default function TeammateBranches({ anyBusy, onOpen }: TeammateBranchesProps) {
  const remoteBranches = useGitStore((s) => s.remoteBranches)
  const addToast = useToastStore((s) => s.addToast)
  const [refreshing, setRefreshing] = useState(false)

  const refresh = () =>
    void answer([gitStorePart()], refreshRemoteBranches(), {
      ok: (res) => {
        useGitStore.getState().setRemoteBranches(res.remote_branches)
        for (const remote of res.unreachable) addToast("error", remote.message)
      },
      failed: (err) => addToast("error", `Could not refresh: ${apiErrorMessage(err, "unknown error")}`),
    }, { inFlight: setRefreshing })

  const remotes = [...new Set(remoteBranches.map((b) => b.remote))]
  return (
    <div data-testid="teammate-branches" className="flex flex-col gap-0.5 pt-1.5" style={{ borderTop: "1px solid var(--border)" }}>
      <div className="flex items-center gap-1.5 pl-[19px] mb-0.5">
        <span className="flex-1 text-[11px] font-medium uppercase tracking-wider" style={{ color: "var(--text-muted)" }}>
          Teammates
        </span>
        <button
          type="button"
          data-testid="teammate-branches-refresh"
          onClick={refresh}
          disabled={refreshing}
          className="inline-flex items-center gap-1 px-1.5 py-0.5 text-[11px] rounded disabled:opacity-50 disabled:cursor-not-allowed hover:bg-[var(--bg-hover)]"
          style={{ color: "var(--text-secondary)" }}
        >
          <RefreshCw size={11} className={refreshing ? "animate-spin" : undefined} /> Refresh
        </button>
      </div>
      {remotes.map((remote) => (
        <div key={remote} data-testid="teammate-branches-remote" className="flex flex-col gap-0.5">
          <span className="text-[10px] font-mono pl-[19px]" style={{ color: "var(--text-muted)" }}>
            {remote}
          </span>
          {remoteBranches
            .filter((b) => b.remote === remote)
            .map((b) => (
              <div key={`${remote}/${b.name}`} data-testid="teammate-branch" className="flex items-center gap-1.5 px-1.5 py-1">
                <GitBranch size={12} className="shrink-0" style={{ color: "var(--text-muted)" }} />
                <span className="flex-1 text-[12px] font-mono truncate min-w-0" style={{ color: "var(--text-primary)" }}>
                  {b.name}
                </span>
                {(b.recorded_by || b.recorded_at) && (
                  <span data-testid="teammate-branch-recorded" className="text-[10px] shrink-0 truncate max-w-[45%]" style={{ color: "var(--text-muted)" }}>
                    {[b.recorded_by, b.recorded_at ? relativeTime(new Date(b.recorded_at)) : null].filter(Boolean).join(" · ")}
                  </span>
                )}
                <button
                  type="button"
                  data-testid="teammate-branch-open"
                  onClick={() => onOpen(b)}
                  disabled={anyBusy}
                  className="px-2 py-0.5 text-[11px] font-semibold rounded-md shrink-0 disabled:opacity-50 disabled:cursor-not-allowed"
                  style={{ background: "var(--structure-action)", color: "var(--text-on-accent)" }}
                >
                  Open
                </button>
              </div>
            ))}
        </div>
      ))}
    </div>
  )
}
