import { Suspense, lazy, useCallback, useEffect, useState, type MouseEvent } from "react"
import {
  AlertTriangle,
  ArrowDown,
  ArrowDownToLine,
  GitMerge,
  ArrowUp,
  Check,
  GitFork,
  GitPullRequest,
  KeyRound,
  Upload,
} from "lucide-react"

import {
  ApiError,
  getGitRemoteAccess,
  getGitRemotes,
  gitBranchAway,
  gitFastForward,
  gitPipelineSignIn,
  gitPush,
  gitSetCiSecrets,
  gitSignIn,
  parseGitPushRejection,
} from "../api/client"
import type {
  GitCiPipeline,
  GitCiSecrets,
  GitPushRejection,
  GitRemote,
  GitRemoteAccess,
  GitRemoteLeg,
  GitRemotesResponse,
} from "../api/types"
import useDirtyNavigation, { type DirtyNavigationQuestion } from "../hooks/useDirtyNavigation"
import { chosenOverParts, discardCanvasEdits, discardFormEdits } from "../hooks/useProjectDirty"
import useGitStore from "../stores/useGitStore"
import useToastStore from "../stores/useToastStore"
import { apiErrorCode, apiErrorMessage, apiErrorRawDetail } from "../api/errors"
import { useRequestKind } from "../hooks/useRequestKind"
import { answer, newest, under, type Asked, type Settled } from "../utils/answers"
import GitNavigationConfirm from "./GitNavigationConfirm"
import ModalShell from "./ModalShell"
import Tooltip from "./Tooltip"
import { clearingTheWay } from "../utils/clearingTheWay"

const BringInDialog = lazy(() => import("./BringInDialog"))

interface RemotePushControlProps {
  /** Out-of-version saves on the ledger — drives the pre-push integrity prompt
   *  (S16: an overridable warning, never a hard stop). */
  pendingSaveCount: number
  /** Bumped by the panel after a save / commit so ahead/behind re-fetches. */
  refreshNonce?: number
  /** The project's save, for Save first before Catch up or Spin off replaces unsaved edits. */
  onSave?: () => Promise<boolean>
}

/**
 * Deliberate publication of branch history to an existing remote (S16/S33): a
 * remote dropdown defaulting to no selection, the working branch's ahead/behind
 * vs the selected remote, and a push button. For an empty remote, that explicit
 * action also publishes its default branch as the merge target. Nothing is
 * published except through this button — there is no auto-push and no
 * add-remote here. When the ledger holds out-of-version saves, pushing first
 * asks for confirmation (the push still proceeds if the user says so — it is a
 * warning, not a block).
 */
/** A leg with local work the remote lacks (ahead/diverged) blocks a clean
 *  fast-forward — the user must spin off a copy instead of catching up. */
function legBlocks(leg: GitRemoteLeg | null | undefined): boolean {
  return leg != null && (leg.status === "ahead" || leg.status === "diverged")
}

function legBehind(leg: GitRemoteLeg | null | undefined): boolean {
  return leg != null && leg.status === "behind"
}

function deploySecrets(n: number): string {
  return `${n} deploy secret${n === 1 ? "" : "s"}`
}

/** What a remote action's failure says of the remote's access: a sign-in when the server
 *  answered `sign_in_required`, else nothing. */
function signInFrom(remote: string, err: unknown): GitRemoteAccess | null {
  if (apiErrorCode(err) !== "sign_in_required") return null
  const host = apiErrorRawDetail(err)?.host
  return { remote, host: typeof host === "string" ? host : null, state: "sign_in", message: null }
}

/** The per-remote reports with *remote*'s left out. */
function withoutRemote<Report>(
  reports: Record<string, Report>,
  remote: string,
): Record<string, Report> {
  const rest = { ...reports }
  delete rest[remote]
  return rest
}

export default function RemotePushControl({
  pendingSaveCount,
  refreshNonce = 0,
  onSave,
}: RemotePushControlProps) {
  const addToast = useToastStore((s) => s.addToast)
  const navigation = useDirtyNavigation(onSave)
  const [remotes, setRemotes] = useState<GitRemote[]>([])
  const [selected, setSelected] = useState<string>("")
  const [loaded, setLoaded] = useState(false)
  const [loadError, setLoadError] = useState(false)
  const [pushing, setPushing] = useState(false)
  const [confirming, setConfirming] = useState(false)
  const [catchingUp, setCatchingUp] = useState(false)
  const [branchingAway, setBranchingAway] = useState(false)
  // The remote Bring in's dialog is open for.
  const [bringingIn, setBringingIn] = useState<string | null>(null)
  // A non-FF rejection (409) parsed from the push — drives the honest fork modal
  // instead of a dead-end toast (P7 M7). Null when there's no pending rejection.
  const [rejection, setRejection] = useState<GitPushRejection | null>(null)
  // The deploy's GitHub secrets a Push found missing, by remote: kept until Set from
  // .env sets them or a later Push to that remote reports otherwise.
  const [missingSecrets, setMissingSecrets] = useState<Record<string, GitCiSecrets>>({})
  const [settingSecrets, setSettingSecrets] = useState(false)
  // The Azure DevOps pipeline or pull request policy a Push found missing or could not
  // read, by remote: kept until a later Push to that remote finds both.
  const [uncheckedPulls, setUncheckedPulls] = useState<Record<string, GitCiPipeline>>({})
  // Each remote's access as the server last answered it (a check, a sign-in, or a remote
  // action refused `sign_in_required`), and the remote a sign-in runs for.
  const [access, setAccess] = useState<Record<string, GitRemoteAccess>>({})
  const [signingIn, setSigningIn] = useState<string | null>(null)
  // The remote a sign-in to Azure DevOps' pipelines waits in the browser for.
  const [pipelineSigningIn, setPipelineSigningIn] = useState<string | null>(null)
  // The newest read of the remotes wins: a slower one must not clobber a newer one (e.g. a
  // post-push reload landing after the user has already changed selection).
  const remotesAsked = useRequestKind()
  // The newest access check wins: one for a remote no longer selected is dropped.
  const accessAsked = useRequestKind()
  // The newest sign-in to the pipelines is the one waited for: its page may have been closed,
  // which nothing says, so it may be pressed again.
  const pipelineSignInAsked = useRequestKind()
  // The control's own state is written while it shows; what a write did is said either way.
  const life = useRequestKind()

  const showRemotes = useCallback((res: GitRemotesResponse) => {
    setRemotes(res.remotes)
    setLoadError(false)
    // Keep a still-valid selection; otherwise default to the sole remote (a
    // common case) or to no selection so a push is always deliberate.
    setSelected((prev) =>
      prev && res.remotes.some((r) => r.name === prev)
        ? prev
        : res.remotes.length === 1
          ? res.remotes[0].name
          : "",
    )
    setLoaded(true)
  }, [])

  const load = useCallback(() => answer([newest(remotesAsked)], getGitRemotes(), {
    ok: showRemotes,
    // Remotes are best-effort chrome. Preserve the last-good list after a
    // transient refresh failure, but distinguish a failed cold load from a
    // confirmed empty remote configuration.
    failed: () => {
      setLoadError(true)
      setLoaded(true)
    },
  }), [remotesAsked, showRemotes])

  useEffect(() => {
    void load()
  }, [load, refreshNonce])

  const selectedRemote = remotes.find((r) => r.name === selected) ?? null

  // The selected remote's access, checked once: a read that cannot prompt and fetches nothing.
  // A failed check records nothing, since the control's actions say their own failures.
  // Its answer fills only a remote nothing has answered for: what a Push, a Catch up or a
  // sign-in said while it was out is newer than its question.
  const knownAccess = selected ? access[selected] : undefined
  useEffect(() => {
    if (!selected || knownAccess) return
    void answer([newest(accessAsked)], (signal) => getGitRemoteAccess(selected, { signal }), {
      ok: (res) => setAccess((all) => (all[res.remote] ? all : { ...all, [res.remote]: res })),
      failed: () => undefined,
    })
  }, [selected, knownAccess, accessAsked])

  /** A remote action's failure: a sign-in it names shows the Sign in line for its remote. */
  const markSignIn = useCallback((remote: string, err: unknown) => {
    const needed = signInFrom(remote, err)
    if (needed) setAccess((all) => ({ ...all, [remote]: needed }))
  }, [])

  // Catch up and Spin off move the branch: the readiness is read with a request issued
  // after them, the branch list and history refetch, and the remotes' divergence reloads.
  const reloadAfterTreeChange = useCallback(async () => {
    const historyChanged = () => useGitStore.getState().notifyHistoryChanged()
    await answer([under(life)], useGitStore.getState().loadStatus({ refresh: true }), {
      ok: async () => {
        historyChanged()
        await load()
      },
      stale: historyChanged,
    })
  }, [life, load])

  const doPush = useCallback(async () => {
    if (!selected) return
    setConfirming(false)
    // What a push did is said whether or not the control still shows.
    const pushed = (res: Awaited<ReturnType<typeof gitPush>>) => {
      if (res.bootstrapped_default) {
        addToast(
          "success",
          `Published ${res.default_branch} and your branch history to ${res.remote}`,
        )
      } else {
        const n = res.pushed_refs.length
        addToast("success", `Pushed ${n} branch${n === 1 ? "" : "es"} to ${res.remote}`)
      }
      const secrets = res.ci_secrets
      if (secrets && secrets.newly_set.length > 0) {
        addToast(
          "success",
          `Set ${deploySecrets(secrets.newly_set.length)} on ${secrets.repository} from .env`,
        )
      }
      // A later Push that cannot read the secrets says nothing: someone without the
      // editor may manage them.
      if (secrets?.problem && (secrets.state === "missing" || res.bootstrapped_default)) {
        addToast(
          "warning",
          `Couldn't set the deploy's secrets on ${secrets.repository}: ${secrets.problem}`,
        )
      }
      // A policy this Push made is said once; one it could not make is the control's
      // line, which stays, and no toast on every Push.
      const pipeline = res.ci_pipeline
      if (pipeline && pipeline.created.includes("policy")) {
        addToast("success", `Pull requests are now checked on ${pipeline.repository}`)
      }
      // The lock CI made for a project whose computers bar uv, brought in before the push, or
      // not, which never stopped the push.
      const lock = res.package_lock
      if (lock?.state === "committed") {
        addToast("success", "Brought in the package lock CI made, committed and pushed it")
      } else if (lock?.state === "saved") {
        addToast("info", "Brought in the package lock CI made as a save: it goes with your next commit")
      } else if (lock?.state === "not-taken") {
        addToast("warning", `The package lock CI made wasn't brought in: ${lock.reason}`)
      } else if (lock?.state === "pending" && lock.reason) {
        // Azure DevOps, where the Push itself starts the run that makes the lock.
        addToast("info", lock.reason)
      }
    }
    // The take-in of CI's lock before the push may have stopped part-way: the readiness read
    // again shows the toolbar's Unfinished with Retry.
    const refused = (err: unknown) => {
      addToast("error", `Push failed: ${apiErrorMessage(err, "unknown error")}`)
      void useGitStore.getState().loadStatus({ refresh: true })
    }
    await answer([under(life)], gitPush(selected), {
      ok: async (res) => {
        pushed(res)
        setAccess((all) => ({
          ...all,
          [res.remote]: { remote: res.remote, host: all[res.remote]?.host ?? null, state: "ready", message: null },
        }))
        const secrets = res.ci_secrets
        setMissingSecrets((reports) =>
          secrets?.state === "missing"
            ? { ...reports, [res.remote]: secrets }
            : withoutRemote(reports, res.remote),
        )
        const pipeline = res.ci_pipeline
        setUncheckedPulls((reports) =>
          pipeline && pipeline.state !== "ready"
            ? { ...reports, [res.remote]: pipeline }
            : withoutRemote(reports, res.remote),
        )
        await load() // ahead/behind now reflect the synced state
      },
      failed: async (err, asked) => {
        // A non-fast-forward rejection (409) carries the per-leg fork data — show
        // the honest modal rather than a generic error toast (M7). Anything else
        // (offline, auth, server) stays a toast.
        if (!(err instanceof ApiError && err.status === 409)) {
          refused(err)
          markSignIn(selected, err)
          return
        }
        const body = (err.body as { detail?: unknown } | undefined)?.detail
        await asked.answer(parseGitPushRejection(body), {
          ok: async (parsed) => {
            if (parsed) {
              setRejection(parsed)
              await load() // badges now reflect the freshly-known divergence
              return
            }
            // A structured 409 this client cannot read: name the status rather
            // than print the unread body.
            if (typeof body === "object" && body !== null) addToast("error", `Push failed: ${err.message}`)
            else refused(err)
          },
          failed: (parseError) => addToast(
            "error",
            `Push failed: ${apiErrorMessage(parseError, "malformed divergence response")}`,
          ),
        })
      },
      stale: (settled) => {
        if ("value" in settled) pushed(settled.value)
        else refused(settled.error)
      },
    }, { inFlight: setPushing })
  }, [selected, addToast, life, load, markSignIn])

  // The push panel's Set from .env: only the secrets the repository lacks are set.
  const doSetSecrets = useCallback(async () => {
    if (!selected) return
    const target = selected
    const set = (report: GitCiSecrets) => {
      const n = report.newly_set.length
      addToast(
        "success",
        n > 0
          ? `Set ${deploySecrets(n)} on ${report.repository} from .env`
          : `${report.repository} already has the deploy's secrets`,
      )
    }
    const refused = (err: unknown) => addToast("error", `Couldn't set the deploy's secrets: ${apiErrorMessage(err, "unknown error")}`)
    await answer([under(life)], gitSetCiSecrets(target), {
      ok: (report) => {
        set(report)
        setMissingSecrets((reports) => withoutRemote(reports, target))
      },
      failed: refused,
      stale: (settled) => ("value" in settled ? set(settled.value) : refused(settled.error)),
    }, { inFlight: setSettingSecrets })
  }, [selected, addToast, life])

  // Sign in: the server's credential helper may open its sign-in window, and the request
  // waits for the analyst there. What it found is recorded whether or not the control shows.
  const doSignIn = useCallback(async (target: string) => {
    // A ready remote's message is its caution: the host refused permission to push.
    const said = (res: GitRemoteAccess) => {
      if (res.state !== "ready") addToast("error", res.message ?? `Couldn't sign in to ${res.remote}`)
      else if (res.message) addToast("warning", res.message)
      else addToast("success", `Signed in to ${res.host ?? res.remote}`)
    }
    await answer([under(life)], gitSignIn(target), {
      ok: (res) => {
        setAccess((all) => ({ ...all, [res.remote]: res }))
        said(res)
      },
      failed: (err) => addToast("error", `Couldn't sign in: ${apiErrorMessage(err, "unknown error")}`),
      stale: (settled) => {
        if ("value" in settled) said(settled.value)
      },
    }, { inFlight: (on) => setSigningIn(on ? target : null) })
  }, [addToast, life])

  // Sign in to Azure DevOps' pipelines: the server opens Microsoft's page in the browser and
  // answers the remotes once the analyst has finished on it.
  const doPipelineSignIn = useCallback(async (target: string) => {
    const signedIn = () => addToast("success", "Signed in to Azure DevOps pipelines. Your next Push uses it.")
    await answer([newest(pipelineSignInAsked)], gitPipelineSignIn(target), {
      ok: (res) => {
        // A read still out was asked before the sign-in was held.
        remotesAsked.bump()
        showRemotes(res)
        signedIn()
      },
      failed: (err) => addToast("error", `Couldn't sign in: ${apiErrorMessage(err, "unknown error")}`),
      stale: (settled) => {
        if ("value" in settled) signedIn()
      },
    }, { pending: (on) => setPipelineSigningIn(on ? target : null) })
  }, [addToast, pipelineSignInAsked, remotesAsked, showRemotes])

  const onPushClick = () => {
    if (!selected) return
    if (pendingSaveCount > 0) setConfirming(true)
    else void doPush()
  }

  // Catch up's and Spin off's answer belongs to the edits chosen over when it was pressed
  // (`chosenOverParts`): an edit made while it ran keeps every unsaved edit. A canvas as saved
  // takes the remote's document whenever it arrives, before the answer or after.
  /** What a catch-up or a spin-off did, said whatever came of the edits; its branch moved. */
  const treeMoved = useCallback(async (said: string) => {
    addToast("success", said)
    setRejection(null)
    await reloadAfterTreeChange()
  }, [addToast, reloadAfterTreeChange])
  /** A failed catch-up or spin-off from *target*: a held file can interrupt the clone. */
  const notMoved = useCallback((what: string, target: string, err: unknown) => {
    addToast("error", `Couldn't ${what}: ${apiErrorMessage(err, "unknown error")}`)
    markSignIn(target, err)
    void useGitStore.getState().loadStatus({ refresh: true })
  }, [addToast, markSignIn])
  /**
   * The files are the remote's now: the edits chosen over them go, as after a switch. Git has
   * moved them whatever an edit made during the form's reload does to *asked*, so what it did
   * is said either way.
   */
  const dropChosenOver = useCallback(async (asked: Asked, said: string) => {
    discardCanvasEdits()
    const moved = () => treeMoved(said)
    await asked.answer(discardFormEdits(), { ok: moved, stale: moved })
  }, [treeMoved])

  // D1/D2: a conflict-free catch-up (fast-forward only). Used by the standalone
  // "Catch up" button and the rejection modal's behind-only path.
  const doCatchUp = useCallback(async (target: string) => {
    const said = (res: Awaited<ReturnType<typeof gitFastForward>>) => {
      const n = res.fast_forwarded.length
      if (n > 0) return `Caught up - updated ${n} branch${n === 1 ? "" : "es"} from ${res.remote}`
      const labels = res.labels_added
      return `Caught up - added version label${labels.length === 1 ? "" : "s"} ${labels.join(", ")} from ${res.remote}`
    }
    const settle = (settled: Settled<Awaited<ReturnType<typeof gitFastForward>>>) => {
      if ("value" in settled) void treeMoved(said(settled.value))
      else notMoved("catch up", target, settled.error)
    }
    await answer(chosenOverParts(), clearingTheWay((...settled) => gitFastForward(target, ...settled)), {
      ok: async (res, asked) => {
        // Only labels came: no file changed, so the edits on the canvas stay, and the
        // history shows the labels.
        if (res.fast_forwarded.length === 0) await treeMoved(said(res))
        else await dropChosenOver(asked, said(res))
      },
      failed: (err) => notMoved("catch up", target, err),
      stale: settle,
    }, { inFlight: setCatchingUp })
  }, [dropChosenOver, notMoved, treeMoved])

  // A clean catch-up is offered only when a leg is behind and NO leg has local
  // work the remote lacks (ahead/diverged) — matches the engine's ff precondition.
  const canCatchUp =
    !!selectedRemote &&
    !legBlocks(selectedRemote.working) &&
    !legBlocks(selectedRemote.ledger) &&
    (legBehind(selectedRemote.working) || legBehind(selectedRemote.ledger))

  // M3: set the local fork aside and adopt the remote. The never-merge-locally
  // escape for a genuinely diverged fork.
  const doBranchAway = useCallback(async (target: string) => {
    const said = (res: Awaited<ReturnType<typeof gitBranchAway>>) =>
      `Set your version aside as ${res.set_aside_as} - you're now on the shared copy`
    await answer(chosenOverParts(), clearingTheWay((...settled) => gitBranchAway(target, ...settled)), {
      ok: (res, asked) => dropChosenOver(asked, said(res)),
      failed: (err) => notMoved("spin off a copy", target, err),
      stale: (settled) => {
        if ("value" in settled) void treeMoved(said(settled.value))
        else notMoved("spin off a copy", target, settled.error)
      },
    }, { inFlight: setBranchingAway })
  }, [dropChosenOver, notMoved, treeMoved])

  // Both rewrite the project's files from the remote, so unsaved edits in the canvas or
  // the workbench's form are asked about first. Each acts on the remote it is given, which
  // its question names: the standalone Catch up passes the remote selected at the click,
  // the rejection dialog the remote that refused the push, whatever the dropdown shows by
  // then.
  const catchUp = (target: string) =>
    navigation.guard(
      () => void doCatchUp(target),
      `Save them before catching up? Catching up replaces the project's files with ${target}'s.`,
    )
  const branchAway = (target: string) =>
    navigation.guard(
      () => void doBranchAway(target),
      `Save them before spinning off a copy? Spinning off sets your version aside and replaces the project's files with ${target}'s.`,
    )

  // Push, Catch up, Spin off and Bring in all move the branch: none starts while another runs.
  const busy = pushing || catchingUp || branchingAway || bringingIn !== null

  // Saves since the last milestone: the milestone dialog opens, and once its milestone is
  // committed Bring in's dialog opens again, its Check run anew; closed without one, not.
  const onPendingSaves = useCallback(() => {
    const remote = bringingIn
    setBringingIn(null)
    const before = useGitStore.getState().commitNonce
    const unsubscribe = useGitStore.subscribe((state) => {
      if (state.commitNonce !== before) {
        unsubscribe()
        setBringingIn(remote)
      } else if (state.modal === null) {
        unsubscribe()
      }
    })
    useGitStore.getState().openModal("milestone")
  }, [bringingIn])

  // Closing the rejection dialog drops a question open in it, so it never runs later.
  const closeRejection = () => {
    navigation.confirm?.onCancel()
    setRejection(null)
  }

  // A question the standalone Catch up left on the row is about the remote selected then.
  const selectRemote = (name: string) => {
    if (!rejection) navigation.confirm?.onCancel()
    setSelected(name)
  }

  // Fully offline (no remotes): say so plainly rather than show an empty dropdown.
  if (loaded && loadError && remotes.length === 0 && !rejection) {
    return (
      <div data-testid="git-push-load-error" className="px-3 py-2 text-[11px]" style={{ color: "var(--danger)" }}>
        Couldn&apos;t load remotes. Try refreshing the Git panel.
      </div>
    )
  }
  if (loaded && !loadError && remotes.length === 0 && !rejection) {
    return (
      <div
        data-testid="git-push-no-remotes"
        className="px-3 py-2 text-[11px]"
        style={{ color: "var(--text-muted)" }}
      >
        No remotes configured - add one with{" "}
        <span className="font-mono">git remote add</span> to push.
      </div>
    )
  }

  const missing = selected ? missingSecrets[selected] : undefined
  const unchecked = selected ? uncheckedPulls[selected] : undefined
  return (
    <div data-testid="git-push-control" className="px-2 pt-2 flex flex-wrap items-center gap-2">
      {loadError && (
        <span
          data-testid="git-push-load-error"
          className="text-[10px] shrink-0"
          style={{ color: "var(--danger)" }}
          title="The last remote refresh failed; showing the most recent known state."
          aria-label="Remote refresh failed; showing the most recent known state"
        >
          refresh failed
        </span>
      )}
      <select
        data-testid="git-push-remote"
        aria-label="Remote to push to"
        value={selected}
        onChange={(e) => selectRemote(e.target.value)}
        className="flex-1 min-w-0 text-[12px] rounded-md px-2 py-1 focus:outline-none focus:ring-2"
        style={{
          background: "var(--bg-input)",
          border: "1px solid var(--border)",
          color: "var(--text-primary)",
        }}
      >
        <option value="">Select a remote…</option>
        {remotes.map((r) => (
          <option key={r.name} value={r.name}>
            {r.url ? `${r.name} - ${r.url}` : r.name}
          </option>
        ))}
      </select>

      {selectedRemote && <AheadBehind remote={selectedRemote} />}
      {selectedRemote && <LedgerStatus remote={selectedRemote} />}

      {canCatchUp && (
        <Tooltip label="Fast-forward your branch to the latest on the remote" side="bottom">
          <button
            data-testid="git-catch-up-button"
            onClick={() => catchUp(selected)}
            disabled={busy}
            className="shrink-0 inline-flex items-center gap-1 text-[11px] font-medium rounded-md px-2 py-1 transition-colors disabled:opacity-40"
            style={{ border: "1px solid var(--border)", color: "var(--text-secondary)" }}
          >
            <ArrowDownToLine size={12} /> {catchingUp ? "Catching up…" : "Catch up"}
          </button>
        </Tooltip>
      )}

      {selectedRemote && (
        <button
          data-testid="git-bring-in-button"
          onClick={() => setBringingIn(selected)}
          disabled={busy}
          className="shrink-0 inline-flex items-center gap-1 text-[11px] font-medium rounded-md px-2 py-1 transition-colors disabled:opacity-40"
          style={{ border: "1px solid var(--border)", color: "var(--text-secondary)" }}
        >
          <GitMerge size={12} /> Bring in {selectedRemote.default_branch ?? "the default"}
        </button>
      )}

      <Tooltip
        label="Push your branch and save history. If the remote is empty, Haute also publishes the default branch as your merge target."
        // What a Push brings up, a Sign in among it, is below, and the pointer still here.
        side="top"
      >
        <button
          data-testid="git-push-button"
          onClick={onPushClick}
          disabled={!selected || busy}
          className="shrink-0 inline-flex items-center gap-1 text-[12px] font-medium rounded-md px-2.5 py-1 transition-colors disabled:opacity-40"
          style={{ background: "var(--structure-action)", color: "var(--text-on-accent)" }}
        >
          <Upload size={12} /> {pushing ? "Pushing…" : "Push"}
        </button>
      </Tooltip>

      {navigation.confirm && !rejection && (
        <div className="basis-full">
          <GitNavigationConfirm {...navigation.confirm} />
        </div>
      )}

      {confirming && (
        <PushConfirm
          count={pendingSaveCount}
          remote={selected}
          onCancel={() => setConfirming(false)}
          onConfirm={() => void doPush()}
        />
      )}

      {bringingIn !== null && (
        <Suspense fallback={null}>
          <BringInDialog
            remote={bringingIn}
            defaultLabel={remotes.find((r) => r.name === bringingIn)?.default_branch ?? "the default"}
            onSave={onSave}
            onPendingSaves={onPendingSaves}
            onBroughtIn={reloadAfterTreeChange}
            onClose={() => setBringingIn(null)}
          />
        </Suspense>
      )}

      {rejection && (
        <PushRejectedModal
          rejection={rejection}
          catchingUp={catchingUp}
          branchingAway={branchingAway}
          confirm={navigation.confirm}
          onCatchUp={() => catchUp(rejection.remote)}
          onBranchAway={() => branchAway(rejection.remote)}
          onClose={closeRejection}
        />
      )}

      {selected && knownAccess?.state === "sign_in" ? (
        <SignInLine
          testId="git-remote-sign-in"
          color="var(--warning)"
          said={
            signingIn === selected
              ? "Finish signing in in the window that opened"
              : knownAccess.host
                ? `Not signed in to ${knownAccess.host}`
                : "Not signed in"
          }
          action={signingIn === selected ? "Signing in…" : "Sign in"}
          disabled={signingIn !== null}
          onSignIn={() => void doSignIn(selected)}
        />
      ) : (
        selectedRemote?.pipeline_sign_in && (
          <SignInLine
            testId="git-pipeline-sign-in"
            color="var(--text-secondary)"
            said={
              pipelineSigningIn === selected
                ? "Finish signing in in the browser"
                : "Not signed in to Azure DevOps pipelines"
            }
            action="Sign in"
            // Pressed again, it opens the page again; a double click's second click is not that.
            onSignIn={(event) => {
              if (event.detail <= 1) void doPipelineSignIn(selected)
            }}
          />
        )
      )}

      {missing && (
        <CiSecretsMissing
          report={missing}
          setting={settingSecrets}
          onSet={() => void doSetSecrets()}
        />
      )}

      {unchecked && <CiPipelineUnchecked report={unchecked} />}
    </div>
  )
}

/** A sign-in the selected remote lacks, to its host or to Azure DevOps' pipelines: what is
 *  *said* of it, or what its sign-in waits on, and its Sign in. */
function SignInLine({
  testId,
  color,
  said,
  action,
  disabled = false,
  onSignIn,
}: {
  testId: string
  color: string
  said: string
  action: string
  disabled?: boolean
  onSignIn: (event: MouseEvent) => void
}) {
  return (
    <div data-testid={testId} className="basis-full flex items-center gap-2 text-[11px]" style={{ color }}>
      <span className="inline-flex items-center gap-1 min-w-0">
        <KeyRound size={11} className="shrink-0" />
        <span className="truncate">{said}</span>
      </span>
      <button
        data-testid={`${testId}-button`}
        onClick={onSignIn}
        disabled={disabled}
        className="shrink-0 ml-auto text-[11px] font-medium rounded-md px-2 py-0.5 transition-colors disabled:opacity-40"
        style={{ border: "1px solid var(--border)", color: "var(--text-secondary)" }}
      >
        {action}
      </button>
    </div>
  )
}

/** The deploy's GitHub secrets the selected remote's repository lacks, and the explicit
 *  action that sets them from `.env` (never overwriting one it has). */
function CiSecretsMissing({
  report,
  setting,
  onSet,
}: {
  report: GitCiSecrets
  setting: boolean
  onSet: () => void
}) {
  return (
    <div
      data-testid="git-ci-secrets-missing"
      className="basis-full flex items-center gap-2 text-[11px]"
      style={{ color: "var(--warning)" }}
    >
      <Tooltip label={report.missing.join(", ")} side="bottom">
        <span className="inline-flex items-center gap-1 min-w-0">
          <KeyRound size={11} className="shrink-0" />
          <span className="truncate">{deploySecrets(report.missing.length)} missing on GitHub</span>
        </span>
      </Tooltip>
      <button
        data-testid="git-ci-secrets-set"
        onClick={onSet}
        disabled={setting}
        className="shrink-0 ml-auto text-[11px] font-medium rounded-md px-2 py-0.5 transition-colors disabled:opacity-40"
        style={{ border: "1px solid var(--border)", color: "var(--text-secondary)" }}
      >
        {setting ? "Setting…" : "Set from .env"}
      </button>
    </div>
  )
}

/** The selected remote's Azure DevOps repository does not check pull requests, or the
 *  Push could not tell: the line, with the reason in its tooltip. */
function CiPipelineUnchecked({ report }: { report: GitCiPipeline }) {
  const known = report.state === "missing"
  return (
    <div
      data-testid="git-ci-pipeline-unchecked"
      className="basis-full flex items-center gap-2 text-[11px]"
      style={{ color: known ? "var(--warning)" : "var(--text-secondary)" }}
    >
      <Tooltip label={report.problem ?? ""} side="bottom">
        <span className="inline-flex items-center gap-1 min-w-0">
          <GitPullRequest size={11} className="shrink-0" />
          <span className="truncate">
            {known
              ? "Pull requests not checked on Azure DevOps"
              : "Pull request checks not confirmed on Azure DevOps"}
          </span>
        </span>
      </Tooltip>
    </div>
  )
}

/** The working branch's divergence from the selected remote — ahead (local-only)
 *  and behind (remote-only), read from local refs only (no fetch). */
function AheadBehind({ remote }: { remote: GitRemote }) {
  const working = remote.working
  if (working === null || working.status === "untracked") {
    return (
      <Tooltip
        label="Not pushed to this remote yet - divergence is unknown until you push"
        side="bottom"
      >
        <span
          data-testid="git-push-aheadbehind"
          className="text-[11px] font-mono shrink-0"
          style={{ color: "var(--text-muted)" }}
        >
          -
        </span>
      </Tooltip>
    )
  }
  if (working.status === "unknown") {
    return (
      <Tooltip label={`Can't tell - couldn't read ${remote.name}`} side="bottom">
        <span
          data-testid="git-push-aheadbehind"
          className="text-[11px] font-mono shrink-0"
          style={{ color: "var(--text-muted)" }}
        >
          ?
        </span>
      </Tooltip>
    )
  }
  if (working.status === "synced") {
    return (
      <Tooltip label={`In sync with ${remote.name}`} side="bottom">
        <span
          data-testid="git-push-aheadbehind"
          className="inline-flex items-center gap-0.5 text-[10px] shrink-0"
          style={{ color: "var(--success)" }}
        >
          <Check size={11} /> synced
        </span>
      </Tooltip>
    )
  }
  return (
    <Tooltip label={`${working.ahead} ahead, ${working.behind} behind ${remote.name}`} side="bottom">
      <span
        data-testid="git-push-aheadbehind"
        className="inline-flex items-center gap-1.5 text-[10px] font-mono shrink-0"
        style={{ color: "var(--text-secondary)" }}
      >
        <span className="inline-flex items-center gap-0.5">
          <ArrowUp size={10} />
          {working.ahead}
        </span>
        <span className="inline-flex items-center gap-0.5">
          <ArrowDown size={10} />
          {working.behind}
        </span>
      </span>
    </Tooltip>
  )
}

/** The ledger (save-history) leg's divergence from the selected remote — the P7
 *  surface that makes the two-machine save accident visible. Renders only the
 *  notable states: "behind" (the shared save history moved on — D2) and
 *  "diverged" (your saves and the remote's have both forked — D3). Ahead-only
 *  (you simply have unpushed saves) and synced/untracked stay silent; the working
 *  leg's AheadBehind already carries the common case. */
function LedgerStatus({ remote }: { remote: GitRemote }) {
  const leg = remote.ledger
  if (!leg || (leg.status !== "behind" && leg.status !== "diverged")) {
    return null
  }
  if (leg.status === "diverged") {
    return (
      <Tooltip
        label={`Save history has forked - your saves and ${remote.name}'s have both moved on. Reconcile before pushing.`}
        side="bottom"
      >
        <span
          data-testid="git-push-ledger-status"
          className="inline-flex items-center gap-0.5 text-[10px] shrink-0"
          style={{ color: "var(--danger)" }}
        >
          <GitFork size={11} /> saves forked
        </span>
      </Tooltip>
    )
  }
  return (
    <Tooltip
      label={`${leg.behind} newer save${leg.behind === 1 ? "" : "s"} on ${remote.name} you don't have yet`}
      side="bottom"
    >
      <span
        data-testid="git-push-ledger-status"
        className="inline-flex items-center gap-0.5 text-[10px] font-mono shrink-0"
        style={{ color: "var(--warning)" }}
      >
        <ArrowDown size={10} /> {leg.behind} saves
      </span>
    </Tooltip>
  )
}

/** Honest non-fast-forward rejection surface (P7 M7/M6): names which leg the
 *  remote moved on and reassures the local work is safe — never a dead-end. Offers
 *  the conflict-free resolution inline: "Catch up (fast-forward)" when the fork is
 *  behind-only, or "Spin off a copy" (branch-away) when it has genuinely diverged.
 *  No fork diagram — the visual lives in the future history tree view (per the U3
 *  ruling). The unsaved-edits question either action asks (`confirm`) takes the place
 *  of the actions while it is open. */
function PushRejectedModal({
  rejection,
  catchingUp,
  branchingAway,
  confirm,
  onCatchUp,
  onBranchAway,
  onClose,
}: {
  rejection: GitPushRejection
  catchingUp: boolean
  branchingAway: boolean
  confirm: DirtyNavigationQuestion | null
  onCatchUp: () => void
  onBranchAway: () => void
  onClose: () => void
}) {
  // A clean catch-up is offered only when the fork is behind-only (no leg has
  // local work the remote lacks). A genuinely diverged fork routes to
  // branch-away (M3) — set your version aside and adopt the shared copy, never a
  // merge.
  const canCatchUp =
    !legBlocks(rejection.working) &&
    !legBlocks(rejection.ledger) &&
    (legBehind(rejection.working) || legBehind(rejection.ledger))
  return (
    <ModalShell
      ariaLabel="Push rejected - the shared copy changed"
      onClose={onClose}
      testId="git-push-rejected"
    >
      <div className="p-4 flex flex-col gap-3">
        <span
          data-testid="git-push-rejected-heading"
          className="inline-flex items-center gap-1.5 text-[13px] font-semibold"
          style={{ color: "var(--text-primary)" }}
        >
          <AlertTriangle
            size={14}
            style={{ color: rejection.is_rewrite ? "var(--danger)" : "var(--warning)" }}
          />
          {rejection.is_rewrite ? (
            <>
              History on <span className="font-mono">{rejection.remote}</span> was rewritten
            </>
          ) : (
            <>
              Couldn&rsquo;t push - <span className="font-mono">{rejection.remote}</span> has
              changed
            </>
          )}
        </span>
        <span className="text-[12px]" style={{ color: "var(--text-secondary)" }}>
          {rejection.message}
        </span>
        <div className="flex flex-col gap-1.5">
          <RejectedLeg label="Working branch" leg={rejection.working} remote={rejection.remote} />
          {rejection.ledger && (
            <RejectedLeg label="Save history" leg={rejection.ledger} remote={rejection.remote} />
          )}
        </div>
        {confirm ? (
          <GitNavigationConfirm {...confirm} />
        ) : (
          <div className="flex justify-end gap-2 pt-1">
            <button
              data-testid="git-push-rejected-dismiss"
              onClick={onClose}
              className="px-3 py-1.5 text-[12px] font-medium rounded-md transition-colors"
              style={{ color: "var(--text-secondary)" }}
            >
              Not now
            </button>
            {canCatchUp ? (
              <button
                data-testid="git-push-rejected-catch-up"
                onClick={onCatchUp}
                disabled={catchingUp}
                className="inline-flex items-center gap-1 px-3 py-1.5 text-[12px] font-semibold rounded-md transition-colors disabled:opacity-40"
                style={{ background: "var(--structure-action)", color: "var(--text-on-accent)" }}
              >
                <ArrowDownToLine size={12} />{" "}
                {catchingUp ? "Catching up…" : "Catch up (fast-forward)"}
              </button>
            ) : (
              <button
                data-testid="git-push-rejected-branch-away"
                onClick={onBranchAway}
                disabled={branchingAway}
                className="inline-flex items-center gap-1 px-3 py-1.5 text-[12px] font-semibold rounded-md transition-colors disabled:opacity-40"
                style={{ background: "var(--structure-action)", color: "var(--text-on-accent)" }}
              >
                <GitFork size={12} /> {branchingAway ? "Spinning off…" : "Spin off a copy"}
              </button>
            )}
          </div>
        )}
      </div>
    </ModalShell>
  )
}

/** One leg's divergence line in the rejection modal. Only the blocking states
 *  (behind / diverged) read in the danger colour; ahead/synced confirm that leg
 *  is fine so the user can see which one actually forked. */
function RejectedLeg({
  label,
  leg,
  remote,
}: {
  label: string
  leg: GitRemoteLeg
  remote: string
}) {
  const blocking = leg.status === "behind" || leg.status === "diverged"
  const detail =
    leg.status === "diverged"
      ? `forked - you have ${leg.ahead ?? 0}, ${remote} has ${leg.behind ?? 0} you don't`
      : leg.status === "behind"
        ? `${leg.behind ?? 0} newer on ${remote} you don't have yet`
        : leg.status === "ahead"
          ? "ready to push (no remote changes)"
          : leg.status === "synced"
            ? "in sync"
            : "status unknown"
  return (
    <div
      data-testid="git-push-rejected-leg"
      className="flex items-center gap-2 text-[11px]"
      style={{ color: blocking ? "var(--danger)" : "var(--text-muted)" }}
    >
      <span className="font-medium" style={{ minWidth: 92 }}>
        {label}
      </span>
      <span>{detail}</span>
    </div>
  )
}

/** Pre-push integrity prompt (S16): out-of-version saves aren't in a milestone
 *  yet. Overridable — "Push anyway" proceeds; this is a warning, not a block. */
function PushConfirm({
  count,
  remote,
  onCancel,
  onConfirm,
}: {
  count: number
  remote: string
  onCancel: () => void
  onConfirm: () => void
}) {
  return (
    <ModalShell ariaLabel="Confirm push with saves not in a milestone" onClose={onCancel} testId="git-push-confirm">
      <div className="p-4 flex flex-col gap-3">
        <span className="text-[13px] font-semibold" style={{ color: "var(--text-primary)" }}>
          Push with saves not in a milestone?
        </span>
        <span className="text-[12px]" style={{ color: "var(--text-secondary)" }}>
          {count} save{count === 1 ? "" : "s"} {count === 1 ? "isn't" : "aren't"} in a milestone
          yet. {count === 1 ? "It" : "They"}&rsquo;ll be pushed with the branch&rsquo;s save
          history, but won&rsquo;t appear as a milestone on{" "}
          <span className="font-mono">{remote}</span>.
        </span>
        <div className="flex justify-end gap-2 pt-1">
          <button
            onClick={onCancel}
            className="px-3 py-1.5 text-[12px] font-medium rounded-md transition-colors"
            style={{ color: "var(--text-secondary)" }}
          >
            Cancel
          </button>
          <button
            data-testid="git-push-confirm-go"
            onClick={onConfirm}
            className="px-3 py-1.5 text-[12px] font-semibold rounded-md transition-colors hover:bg-[var(--structure-action-hover)]"
            style={{ background: "var(--structure-action)", color: "var(--text-on-accent)" }}
          >
            Push anyway
          </button>
        </div>
      </div>
    </ModalShell>
  )
}
