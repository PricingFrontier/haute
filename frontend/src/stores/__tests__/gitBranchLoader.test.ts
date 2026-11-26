import { describe, it, expect, vi, beforeEach } from "vitest"

vi.mock("../../api/client", () => ({
  getWorkingBranches: vi.fn(),
}))

import { loadGitBranches, resetGitBranchLoaderForTests } from "../gitBranchLoader"
import { DEFAULT_STALE_PENDING_AFTER_MS, StalePendingRequestError } from "../singleFlight"
import { getWorkingBranches } from "../../api/client"
import type { GitManagedBranch } from "../../api/types"

type BranchesPayload = { current: string; branches: GitManagedBranch[]; deleted: []; remote_branches: []; remotes: [] }

function branch(name: string, overrides: Partial<GitManagedBranch> = {}): GitManagedBranch {
  return {
    name, is_current: false, is_archived: false, has_unmerged_saves: false, tip: "a".repeat(40), ledger_tip: null, is_checked_out: false,
    has_uncommitted_changes: false, ...overrides,
  }
}

function deferred() {
  let resolve!: (value: BranchesPayload) => void
  let reject!: (error: unknown) => void
  const promise = new Promise<BranchesPayload>((done, fail) => { resolve = done; reject = fail })
  return { promise, resolve, reject }
}

const flush = () => new Promise((tick) => setTimeout(tick, 0))

describe("gitBranchLoader single-flight", () => {
  let published: Array<Record<string, unknown>>
  const set = (state: Record<string, unknown>) => { published.push(state) }

  beforeEach(() => {
    published = []
    // The global setupTests hook already resets the loader; repeated here so
    // these tests stay valid in isolation.
    resetGitBranchLoaderForTests()
    vi.mocked(getWorkingBranches).mockReset()
  })

  it("a refresh requested during a successor request re-queues behind it instead of joining the stale queue", async () => {
    // The two-microtask window: a queued refresh's continuation sits two hops
    // behind the primary request, so a reaction registered directly on the
    // primary can start request B — and a mutation can request a refresh —
    // before the old queue's continuation runs. That refresh must produce a
    // request C after B, not be swallowed by the stale queue.
    const a = deferred()
    const b = deferred()
    const c = deferred()
    vi.mocked(getWorkingBranches)
      .mockReturnValueOnce(a.promise)
      .mockReturnValueOnce(b.promise)
      .mockReturnValueOnce(c.promise)

    const first = loadGitBranches(set)
    const staleQueue = loadGitBranches(set, true)
    let duringWindow: Promise<GitManagedBranch[]> | null = null
    const window = first.then(() => {
      loadGitBranches(set)                    // request B starts in the window
      duringWindow = loadGitBranches(set, true) // mutation refresh during B
    })

    a.resolve({ current: "main", deleted: [], remote_branches: [], remotes: [], branches: [branch("a")] })
    await window
    await flush()
    expect(getWorkingBranches).toHaveBeenCalledTimes(2) // A, B - C only after B settles

    b.resolve({ current: "main", deleted: [], remote_branches: [], remotes: [], branches: [branch("b")] })
    await flush()
    expect(getWorkingBranches).toHaveBeenCalledTimes(3) // C: the refresh survived

    const fresh = [branch("c", { is_current: true })]
    c.resolve({ current: "c", deleted: [], remote_branches: [], remotes: [], branches: fresh })
    await expect(duringWindow!).resolves.toEqual(fresh)
    await expect(staleQueue).resolves.toEqual(fresh) // superseded queue joins the newer work
    expect(published.at(-1)).toMatchObject({ branches: fresh, branchesLoaded: true })
  })

  it("a queued refresh detached by a reset neither spawns a request nor clears the newer generation's queue", async () => {
    const a = deferred()
    const b = deferred()
    const c = deferred()
    vi.mocked(getWorkingBranches)
      .mockReturnValueOnce(a.promise)
      .mockReturnValueOnce(b.promise)
      .mockReturnValueOnce(c.promise)

    loadGitBranches(set)             // A
    loadGitBranches(set, true)       // stale queue behind A
    resetGitBranchLoaderForTests()
    const second = loadGitBranches(set)        // B
    const secondQueue = loadGitBranches(set, true) // fresh queue behind B

    a.resolve({ current: "stale", deleted: [], remote_branches: [], remotes: [], branches: [branch("stale")] })
    await flush()
    // The detached queue must not have started a request of its own.
    expect(getWorkingBranches).toHaveBeenCalledTimes(2)
    expect(published.some((s) => Array.isArray(s.branches) && (s.branches as GitManagedBranch[]).some((x) => x.name === "stale"))).toBe(false)

    b.resolve({ current: "b", deleted: [], remote_branches: [], remotes: [], branches: [branch("b")] })
    await second
    await flush()
    // The fresh queue still fires its follow-up: the reset did not eat it.
    expect(getWorkingBranches).toHaveBeenCalledTimes(3)
    const fresh = [branch("c", { is_current: true })]
    c.resolve({ current: "c", deleted: [], remote_branches: [], remotes: [], branches: fresh })
    await expect(secondQueue).resolves.toEqual(fresh)
    expect(published.at(-1)).toMatchObject({ branches: fresh, branchesLoaded: true })
  })

  it("a branch request that never settles is detached after the stall bound instead of starving every later load", async () => {
    vi.useFakeTimers()
    try {
      vi.mocked(getWorkingBranches)
        .mockReturnValueOnce(new Promise(() => {}))
        .mockReturnValueOnce(Promise.resolve({ current: "b", deleted: [], remote_branches: [], remotes: [], branches: [branch("b")] }))

      const stalled = loadGitBranches(set)
      const stallOutcome = expect(stalled).rejects.toBeInstanceOf(StalePendingRequestError)
      await vi.advanceTimersByTimeAsync(DEFAULT_STALE_PENDING_AFTER_MS)

      // The loader's reject-on-failure contract holds, and the failure is
      // published like any other load error.
      await stallOutcome
      expect(published.at(-1)).toMatchObject({ branchesLoading: false })
      expect(typeof published.at(-1)?.branchesError).toBe("string")

      // The slot is free: the next load issues a fresh request and publishes.
      await expect(loadGitBranches(set)).resolves.toEqual([branch("b")])
      expect(getWorkingBranches).toHaveBeenCalledTimes(2)
      expect(published.at(-1)).toMatchObject({ branchesLoaded: true, branchesError: null })
    } finally {
      vi.useRealTimers()
    }
  })

  it("a reset cancels the watchdog: a detached hung request cannot fire a late rejection or error publish", async () => {
    vi.useFakeTimers()
    try {
      vi.mocked(getWorkingBranches)
        .mockReturnValueOnce(new Promise(() => {}))
        .mockReturnValueOnce(Promise.resolve({ current: "b", deleted: [], remote_branches: [], remotes: [], branches: [branch("b")] }))
      // Deliberately unhandled: if the reset failed to cancel the watchdog,
      // the late StalePendingRequestError rejection would surface as an
      // unhandled rejection and fail this test.
      void loadGitBranches(set)
      resetGitBranchLoaderForTests()

      await vi.advanceTimersByTimeAsync(DEFAULT_STALE_PENDING_AFTER_MS * 2)
      expect(published.some((s) => typeof s.branchesError === "string")).toBe(false)

      // The slot is clean: a fresh load issues and publishes normally.
      await expect(loadGitBranches(set)).resolves.toEqual([branch("b")])
      expect(published.at(-1)).toMatchObject({ branchesLoaded: true, branchesError: null })
    } finally {
      vi.useRealTimers()
    }
  })

  it("a throwing subscriber inside the stall publish cannot stop the awaiters from settling", async () => {
    vi.useFakeTimers()
    try {
      vi.mocked(getWorkingBranches).mockReturnValueOnce(new Promise(() => {}))
      const throwingSet = (state: Partial<Record<string, unknown>>) => {
        published.push(state as Record<string, unknown>)
        if (typeof state.branchesError === "string") throw new Error("subscriber exploded")
      }
      const stalled = loadGitBranches(throwingSet)
      const outcome = expect(stalled).rejects.toBeInstanceOf(StalePendingRequestError)

      // The subscriber's throw still propagates out of the timer callback
      // (it is a real bug worth surfacing), but the settle must have run
      // first: a stuck request must not become stuck-request-plus-crashed-
      // timer that hangs every awaiter.
      await expect(
        vi.advanceTimersByTimeAsync(DEFAULT_STALE_PENDING_AFTER_MS),
      ).rejects.toThrow("subscriber exploded")
      await outcome
    } finally {
      vi.useRealTimers()
    }
  })

  it("a rejection settling after a reset rejects its own awaiters without publishing an error over the newer request", async () => {
    const a = deferred()
    const b = deferred()
    vi.mocked(getWorkingBranches)
      .mockReturnValueOnce(a.promise)
      .mockReturnValueOnce(b.promise)

    const stale = loadGitBranches(set)
    resetGitBranchLoaderForTests()
    const fresh = loadGitBranches(set)

    a.reject(new Error("stale failure"))
    await expect(stale).rejects.toThrow("stale failure")
    expect(published.some((s) => typeof s.branchesError === "string")).toBe(false)

    const branches = [branch("b", { is_current: true })]
    b.resolve({ current: "b", deleted: [], remote_branches: [], remotes: [], branches })
    await expect(fresh).resolves.toEqual(branches)
    expect(published.at(-1)).toMatchObject({ branches, branchesLoaded: true, branchesError: null })
  })
})
