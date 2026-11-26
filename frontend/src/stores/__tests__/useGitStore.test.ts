import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

vi.mock("../../api/client", () => ({
  getWorkingBranch: vi.fn(),
  getWorkingBranches: vi.fn(),
  bindGitStorage: vi.fn(),
  acknowledgeGitBind: vi.fn(),
  forkGitStorage: vi.fn(),
  checkGitUpstream: vi.fn(),
  pullGitUpstream: vi.fn(),
  retryGitStorageSync: vi.fn(),
}))

import useGitStore, { resetGitStatusRequestForTests, resetGitStoreForTests } from "../useGitStore"
import { resetGitBranchLoaderForTests } from "../gitBranchLoader"
import { DEFAULT_STALE_PENDING_AFTER_MS } from "../singleFlight"
import {
  acknowledgeGitBind,
  bindGitStorage,
  checkGitUpstream,
  forkGitStorage,
  getWorkingBranch,
  getWorkingBranches,
  pullGitUpstream,
  retryGitStorageSync,
} from "../../api/client"
import type { GitManagedBranch, GitWorkingBranchResponse } from "../../api/types"
import { makeGitWorkingBranch } from "../../test-utils/factories"

const READY: GitWorkingBranchResponse = makeGitWorkingBranch({
  working_branch: "dev",
  state: "ready",
  errors: [],
  current_branch: "dev-save",
  last_save_sha: "abc1234",
  eligible_branches: ["dev"],
  identity_set: true,
  user_name: "U",
  user_email: "u@x.y",
})

// The store singleton is pristine at import time; resetForTests must restore
// exactly this snapshot, however the store's shape grows. Data fields only,
// deep-cloned: a shallow spread would share the pristine `branches` reference
// with the store, so an in-place corruption would move both sides of the
// comparison identically and the pin would be blind to it.
const PRISTINE = structuredClone(
  Object.fromEntries(
    Object.entries(useGitStore.getState()).filter(([, v]) => typeof v !== "function"),
  ),
)

describe("useGitStore", () => {
  beforeEach(async () => {
    await resetGitStoreForTests()
    vi.clearAllMocks()
  })
  afterEach(async () => {
    await resetGitStoreForTests()
  })

  it("resetForTests restores every data field to its initial value", () => {
    useGitStore.setState({
      status: READY, loading: true, statusError: "boom", branchesLoaded: true,
      branchesLoading: true, branchesError: "boom", modal: "select", pendingAction: "save",
      peekBranch: "pricing/nick/spur", branchesExpandNonce: 3, historyNonce: 4, commitNonce: 5,
      comparison: { sha: "a", label: "A" }, restoreTarget: { sha: "c", label: "C" },
      branches: [{
        name: "dev", is_current: true, is_archived: false, has_unmerged_saves: false, tip: "a".repeat(40), ledger_tip: null, is_checked_out: false,
        has_uncommitted_changes: false,
      }],
    })
    useGitStore.getState().resetForTests()
    expect(useGitStore.getState()).toMatchObject(PRISTINE)

    // In-place corruption of the published array must not survive a reset:
    // the baseline hands out a fresh array per reset, never a shared one.
    useGitStore.getState().branches.push({
      name: "corrupt", is_current: false, is_archived: false, has_unmerged_saves: false, tip: "a".repeat(40), ledger_tip: null, is_checked_out: false,
      has_uncommitted_changes: false,
    })
    useGitStore.getState().resetForTests()
    expect(useGitStore.getState().branches).toEqual([])
  })

  it("resetGitStoreForTests unsticks both held-open single-flights (status and branch loader)", async () => {
    // Stick both: never-settling fetches occupy each single-flight slot.
    vi.mocked(getWorkingBranch).mockReturnValueOnce(new Promise(() => {}))
    vi.mocked(getWorkingBranches).mockReturnValueOnce(new Promise(() => {}))
    void useGitStore.getState().loadStatus()
    void useGitStore.getState().loadBranches()
    await vi.waitFor(() => expect(getWorkingBranches).toHaveBeenCalledOnce())
    expect(getWorkingBranch).toHaveBeenCalledOnce()

    // A refactor that drops either clear from the family reset would otherwise
    // pass every test and resurface only as a nightly shuffle starvation.
    await resetGitStoreForTests()

    vi.mocked(getWorkingBranch).mockResolvedValueOnce(READY)
    vi.mocked(getWorkingBranches).mockResolvedValueOnce({ current: "dev", deleted: [], remote_branches: [], remotes: [], branches: [] })
    await expect(useGitStore.getState().loadStatus()).resolves.toEqual(READY)
    await expect(useGitStore.getState().loadBranches()).resolves.toEqual([])
    expect(getWorkingBranch).toHaveBeenCalledTimes(2)
    expect(getWorkingBranches).toHaveBeenCalledTimes(2)
  })

  it("loadStatus stores the result and returns it", async () => {
    vi.mocked(getWorkingBranch).mockResolvedValue(READY)
    const result = await useGitStore.getState().loadStatus()
    expect(result).toEqual(READY)
    expect(useGitStore.getState().status).toEqual(READY)
    expect(useGitStore.getState().loading).toBe(false)
  })

  it("loadStatus records an error without discarding the previous good status", async () => {
    useGitStore.setState({ status: READY })
    vi.mocked(getWorkingBranch).mockRejectedValue(new Error("not a git repo"))
    const result = await useGitStore.getState().loadStatus()
    expect(result).toBeNull()
    expect(useGitStore.getState().status).toEqual(READY)
    expect(useGitStore.getState().statusError).toBe("not a git repo")
    expect(useGitStore.getState().loading).toBe(false)
  })

  it("de-duplicates concurrent status loads", async () => {
    let resolve!: (value: GitWorkingBranchResponse) => void
    vi.mocked(getWorkingBranch).mockReturnValue(new Promise((done) => { resolve = done }))
    const first = useGitStore.getState().loadStatus()
    const second = useGitStore.getState().loadStatus()
    expect(getWorkingBranch).toHaveBeenCalledOnce()
    resolve(READY)
    await expect(Promise.all([first, second])).resolves.toEqual([READY, READY])
  })

  it("a request settling after a single-flight reset neither publishes state nor clobbers the newer request", async () => {
    // First load is detached mid-flight (what a test's beforeEach reset does).
    let resolveFirst!: (value: GitWorkingBranchResponse) => void
    vi.mocked(getWorkingBranch).mockReturnValueOnce(
      new Promise((done) => { resolveFirst = done }),
    )
    const first = useGitStore.getState().loadStatus()
    resetGitStatusRequestForTests()

    // Second load starts a genuinely new request in the freed slot.
    let resolveSecond!: (value: GitWorkingBranchResponse) => void
    vi.mocked(getWorkingBranch).mockReturnValueOnce(
      new Promise((done) => { resolveSecond = done }),
    )
    const second = useGitStore.getState().loadStatus()
    expect(getWorkingBranch).toHaveBeenCalledTimes(2)

    // The detached request settles late: no state write, and the newer
    // request keeps its single-flight slot (a third call still coalesces
    // instead of spawning a duplicate fetch).
    resolveFirst({ ...READY, working_branch: "stale" })
    await first
    expect(useGitStore.getState().status).toBeNull()
    expect(useGitStore.getState().loadStatus()).toBe(second)
    expect(getWorkingBranch).toHaveBeenCalledTimes(2)

    resolveSecond(READY)
    await expect(second).resolves.toEqual(READY)
    expect(useGitStore.getState().status).toEqual(READY)
  })

  it("a detached request rejecting cannot write an error over the newer request's state", async () => {
    let rejectFirst!: (error: Error) => void
    vi.mocked(getWorkingBranch).mockReturnValueOnce(
      new Promise((_done, fail) => { rejectFirst = fail }),
    )
    const first = useGitStore.getState().loadStatus()
    resetGitStatusRequestForTests()

    let resolveSecond!: (value: GitWorkingBranchResponse) => void
    vi.mocked(getWorkingBranch).mockReturnValueOnce(
      new Promise((done) => { resolveSecond = done }),
    )
    const second = useGitStore.getState().loadStatus()

    rejectFirst(new Error("stale failure"))
    await expect(first).resolves.toBeNull()
    expect(useGitStore.getState().statusError).toBeNull()
    expect(useGitStore.getState().loadStatus()).toBe(second)

    resolveSecond(READY)
    await expect(second).resolves.toEqual(READY)
    expect(useGitStore.getState().statusError).toBeNull()
  })

  it("a request detached while resolving its error message does not publish the error", async () => {
    vi.mocked(getWorkingBranch).mockReturnValueOnce(
      Promise.reject(new Error("boom")),
    )
    const first = useGitStore.getState().loadStatus()
    // Two microtask ticks let the rejection reach the catch handler, which
    // passes its first identity check and suspends at the dynamic api/errors
    // import; the reset then detaches the request before it resumes. (If an
    // engine drains differently the reset simply lands before the handler's
    // first check instead — the assertions hold on either path.)
    await Promise.resolve()
    await Promise.resolve()
    resetGitStatusRequestForTests()

    await expect(first).resolves.toBeNull()
    expect(useGitStore.getState().statusError).toBeNull()
    expect(useGitStore.getState().loading).toBe(true)
  })

  it("de-duplicates concurrent branch loads and publishes the shared listing", async () => {
    const branches: GitManagedBranch[] = [{
      name: "dev", is_current: true, is_archived: false, has_unmerged_saves: false, tip: "a".repeat(40), ledger_tip: null, is_checked_out: false,
      has_uncommitted_changes: false,
    }]
    let resolve!: (value: { current: string; branches: GitManagedBranch[]; deleted: []; remote_branches: []; remotes: [] }) => void
    vi.mocked(getWorkingBranches).mockReturnValue(new Promise((done) => { resolve = done }))
    const first = useGitStore.getState().loadBranches()
    const second = useGitStore.getState().loadBranches()
    await vi.waitFor(() => expect(getWorkingBranches).toHaveBeenCalledOnce())
    resolve({ current: "dev", deleted: [], remote_branches: [], remotes: [], branches })
    await expect(Promise.all([first, second])).resolves.toEqual([branches, branches])
    expect(useGitStore.getState()).toMatchObject({ branches, branchesLoaded: true, branchesLoading: false })
  })

  it("a branch request settling after a single-flight reset neither publishes state nor clobbers the newer request", async () => {
    const staleBranches: GitManagedBranch[] = [{
      name: "stale", is_current: false, is_archived: false, has_unmerged_saves: false, tip: "a".repeat(40), ledger_tip: null, is_checked_out: false,
      has_uncommitted_changes: false,
    }]
    const freshBranches: GitManagedBranch[] = [{
      name: "dev", is_current: true, is_archived: false, has_unmerged_saves: false, tip: "a".repeat(40), ledger_tip: null, is_checked_out: false,
      has_uncommitted_changes: false,
    }]
    let resolveStale!: (value: { current: string; branches: GitManagedBranch[]; deleted: []; remote_branches: []; remotes: [] }) => void
    let resolveFresh!: (value: { current: string; branches: GitManagedBranch[]; deleted: []; remote_branches: []; remotes: [] }) => void
    vi.mocked(getWorkingBranches)
      .mockReturnValueOnce(new Promise((done) => { resolveStale = done }))
      .mockReturnValueOnce(new Promise((done) => { resolveFresh = done }))

    const stale = useGitStore.getState().loadBranches()
    await vi.waitFor(() => expect(getWorkingBranches).toHaveBeenCalledOnce())
    resetGitBranchLoaderForTests()
    const fresh = useGitStore.getState().loadBranches()
    await vi.waitFor(() => expect(getWorkingBranches).toHaveBeenCalledTimes(2))

    // The detached request resolves for its own awaiters but publishes nothing.
    resolveStale({ current: "stale", deleted: [], remote_branches: [], remotes: [], branches: staleBranches })
    await expect(stale).resolves.toEqual(staleBranches)
    expect(useGitStore.getState().branches).toEqual([])

    // The newer request's single-flight slot survives the stale settle: a
    // subsequent read shares it instead of starting a third request.
    const shared = useGitStore.getState().loadBranches()
    await new Promise((tick) => setTimeout(tick, 0))
    expect(getWorkingBranches).toHaveBeenCalledTimes(2)
    resolveFresh({ current: "dev", deleted: [], remote_branches: [], remotes: [], branches: freshBranches })
    await expect(Promise.all([fresh, shared])).resolves.toEqual([freshBranches, freshBranches])
    expect(useGitStore.getState()).toMatchObject({
      branches: freshBranches, branchesLoaded: true, branchesLoading: false,
    })
  })

  it("openModal with a pendingAction sets both", () => {
    useGitStore.getState().openModal("select", { pendingAction: "commit" })
    expect(useGitStore.getState().modal).toBe("select")
    expect(useGitStore.getState().pendingAction).toBe("commit")
  })

  it("openModal without a pendingAction opt preserves the existing one", () => {
    useGitStore.setState({ pendingAction: "save" })
    useGitStore.getState().openModal("divergence")
    expect(useGitStore.getState().pendingAction).toBe("save")
  })

  it("closeModal clears a queued action (regression: stale pendingAction)", () => {
    useGitStore.getState().openModal("select", { pendingAction: "save" })
    useGitStore.getState().closeModal()
    expect(useGitStore.getState().modal).toBeNull()
    expect(useGitStore.getState().pendingAction).toBeNull()
  })

  it("setLastSaveSha updates only when a status exists", () => {
    useGitStore.getState().setLastSaveSha("zzz")
    expect(useGitStore.getState().status).toBeNull() // no-op without status
    useGitStore.setState({ status: READY })
    useGitStore.getState().setLastSaveSha("new999")
    expect(useGitStore.getState().status?.last_save_sha).toBe("new999")
  })

  it("clearPendingAction drops a queued action without touching the modal", () => {
    useGitStore.setState({ modal: "divergence", pendingAction: "commit" })
    useGitStore.getState().clearPendingAction()
    expect(useGitStore.getState().pendingAction).toBeNull()
    expect(useGitStore.getState().modal).toBe("divergence")
  })

  it("setPeekBranch sets and clears the peeked branch", () => {
    useGitStore.getState().setPeekBranch("pricing/u/feature")
    expect(useGitStore.getState().peekBranch).toBe("pricing/u/feature")
    useGitStore.getState().setPeekBranch(null)
    expect(useGitStore.getState().peekBranch).toBeNull()
  })

  it("the refresh/select nonces each bump by one when their action fires", () => {
    const before = useGitStore.getState()
    useGitStore.getState().requestExpandBranches()
    useGitStore.getState().notifyHistoryChanged()
    useGitStore.getState().notifyMilestoneCommitted()
    const after = useGitStore.getState()
    expect(after.branchesExpandNonce).toBe(before.branchesExpandNonce + 1)
    expect(after.historyNonce).toBe(before.historyNonce + 1)
    expect(after.commitNonce).toBe(before.commitNonce + 1)
  })

  it("openComparison/closeComparison toggle the read-only comparison view", () => {
    const comparison = { sha: "abc1234", label: "v2.0" }
    useGitStore.getState().openComparison(comparison)
    expect(useGitStore.getState().comparison).toEqual(comparison)
    useGitStore.getState().closeComparison()
    expect(useGitStore.getState().comparison).toBeNull()
  })

  it("requestRestore/closeRestore toggle the pending restore target", () => {
    const target = { sha: "def5678", label: "v1.0" }
    useGitStore.getState().requestRestore(target)
    expect(useGitStore.getState().restoreTarget).toEqual(target)
    useGitStore.getState().closeRestore()
    expect(useGitStore.getState().restoreTarget).toBeNull()
  })
})

describe("useGitStore loadStatus refresh and stall recovery", () => {
  const STALE: GitWorkingBranchResponse = { ...READY, working_branch: "pre-mutation" }

  function deferredStatus() {
    let resolve!: (value: GitWorkingBranchResponse) => void
    const promise = new Promise<GitWorkingBranchResponse>((done) => { resolve = done })
    return { promise, resolve }
  }

  const flush = () => new Promise((tick) => setTimeout(tick, 0))

  beforeEach(() => {
    resetGitStatusRequestForTests()
    useGitStore.setState({ status: null, loading: false, statusError: null, modal: null })
    vi.clearAllMocks()
  })
  afterEach(() => {
    // Order matters: restore real timers BEFORE the reset. useRealTimers()
    // discards any still-armed fake watchdog along with the fake clock; the
    // reset then detaches (and cancels the watchdog of) whatever hung mock
    // request the next test could otherwise inherit. Reversed, a watchdog
    // armed between the two calls' effects would rely on the identity guard
    // alone instead of never existing.
    vi.useRealTimers()
    resetGitStatusRequestForTests()
  })

  it("a refresh is never satisfied by a request issued before it: the pre-mutation response cannot become the final published state", async () => {
    const a = deferredStatus()
    const b = deferredStatus()
    vi.mocked(getWorkingBranch)
      .mockReturnValueOnce(a.promise)
      .mockReturnValueOnce(b.promise)

    const joined = useGitStore.getState().loadStatus()
    const refreshed = useGitStore.getState().loadStatus({ refresh: true })
    // The refresh queues behind the in-flight request instead of joining it.
    expect(getWorkingBranch).toHaveBeenCalledOnce()

    a.resolve(STALE)
    await expect(joined).resolves.toEqual(STALE)
    await flush()
    expect(getWorkingBranch).toHaveBeenCalledTimes(2) // the queued follow-up fired

    b.resolve(READY)
    await expect(refreshed).resolves.toEqual(READY)
    expect(useGitStore.getState().status).toEqual(READY)
  })

  it("concurrent refreshes behind the same request coalesce into one follow-up", async () => {
    const a = deferredStatus()
    const b = deferredStatus()
    vi.mocked(getWorkingBranch)
      .mockReturnValueOnce(a.promise)
      .mockReturnValueOnce(b.promise)

    useGitStore.getState().loadStatus()
    const first = useGitStore.getState().loadStatus({ refresh: true })
    const second = useGitStore.getState().loadStatus({ refresh: true })
    expect(first).toBe(second)

    a.resolve(STALE)
    await flush()
    b.resolve(READY)
    await expect(Promise.all([first, second])).resolves.toEqual([READY, READY])
    expect(getWorkingBranch).toHaveBeenCalledTimes(2)
  })

  it("bindStorage's readiness refresh cannot be satisfied by a status request already in flight when the bind ran", async () => {
    const preBind = deferredStatus()
    const postBind = deferredStatus()
    vi.mocked(getWorkingBranch)
      .mockReturnValueOnce(preBind.promise)
      .mockReturnValueOnce(postBind.promise)
    vi.mocked(bindGitStorage).mockResolvedValue({
      outcome: "pending" as const,
      remote_url: "uc://cat.sch.vol/projects/demo",
      message: "Saving this project to storage - you can keep working.",
    })

    // A poller's status request is already in flight when the bind completes.
    useGitStore.getState().loadStatus()
    const bound = useGitStore.getState().bindStorage("uc://cat.sch.vol/projects/demo")
    await flush()
    expect(getWorkingBranch).toHaveBeenCalledOnce() // refresh queued, not joined

    preBind.resolve(STALE)
    await flush()
    postBind.resolve({ ...READY, storage: "bound" })
    await bound
    // Without the refresh the pre-bind response would be the final state here.
    expect(useGitStore.getState().status?.storage).toBe("bound")
  })

  it("a status request that never settles is detached after the stall bound instead of starving every later load", async () => {
    vi.useFakeTimers()
    vi.mocked(getWorkingBranch).mockReturnValueOnce(new Promise(() => {}))

    const stalled = useGitStore.getState().loadStatus()
    await vi.advanceTimersByTimeAsync(DEFAULT_STALE_PENDING_AFTER_MS)

    // loadStatus's never-reject contract holds; the failure is published for
    // an explicit retry, exactly like an API error.
    await expect(stalled).resolves.toBeNull()
    expect(useGitStore.getState().loading).toBe(false)
    expect(useGitStore.getState().statusError).toMatch(/no response/i)

    // The slot is free: the next load issues a fresh request and publishes.
    vi.mocked(getWorkingBranch).mockResolvedValueOnce(READY)
    await expect(useGitStore.getState().loadStatus()).resolves.toEqual(READY)
    expect(getWorkingBranch).toHaveBeenCalledTimes(2)
    expect(useGitStore.getState().status).toEqual(READY)
    expect(useGitStore.getState().statusError).toBeNull()
  })

  it("a stall-detached request settling late neither publishes nor disturbs the successor request", async () => {
    vi.useFakeTimers()
    const hung = deferredStatus()
    vi.mocked(getWorkingBranch).mockReturnValueOnce(hung.promise)
    const stalled = useGitStore.getState().loadStatus()
    await vi.advanceTimersByTimeAsync(DEFAULT_STALE_PENDING_AFTER_MS)
    await expect(stalled).resolves.toBeNull()

    const successor = deferredStatus()
    vi.mocked(getWorkingBranch).mockReturnValueOnce(successor.promise)
    const second = useGitStore.getState().loadStatus()

    // The stalled request's fetcher settles late: no publish, and the
    // successor keeps its single-flight slot (a third call joins it instead
    // of spawning a duplicate fetch).
    hung.resolve(STALE)
    await vi.advanceTimersByTimeAsync(0)
    expect(useGitStore.getState().status).toBeNull()
    expect(useGitStore.getState().loadStatus()).toBe(second)
    expect(getWorkingBranch).toHaveBeenCalledTimes(2)

    successor.resolve(READY)
    await expect(second).resolves.toEqual(READY)
    expect(useGitStore.getState().status).toEqual(READY)
    expect(useGitStore.getState().statusError).toBeNull()
  })

  it("a reset cancels the watchdog: a detached hung request cannot fire a late stall error into later work", async () => {
    vi.useFakeTimers()
    vi.mocked(getWorkingBranch).mockReturnValueOnce(new Promise(() => {}))
    // Abandoned on detach: its awaiter would only settle via its own fetcher.
    void useGitStore.getState().loadStatus()
    resetGitStatusRequestForTests()

    await vi.advanceTimersByTimeAsync(DEFAULT_STALE_PENDING_AFTER_MS * 2)
    // The cancelled watchdog published nothing.
    expect(useGitStore.getState().statusError).toBeNull()
    expect(useGitStore.getState().status).toBeNull()

    // The slot is clean: a fresh request issues and publishes normally.
    vi.mocked(getWorkingBranch).mockResolvedValueOnce(READY)
    await expect(useGitStore.getState().loadStatus()).resolves.toEqual(READY)
    expect(getWorkingBranch).toHaveBeenCalledTimes(2)
    expect(useGitStore.getState().status).toEqual(READY)
  })

  it("a mutation refresh queued behind a stalled request still issues its own fresh request (the mutation cannot hang forever)", async () => {
    vi.useFakeTimers()
    const fresh = deferredStatus()
    vi.mocked(getWorkingBranch)
      .mockReturnValueOnce(new Promise(() => {}))
      .mockReturnValueOnce(fresh.promise)

    useGitStore.getState().loadStatus()
    const refreshed = useGitStore.getState().loadStatus({ refresh: true })
    expect(getWorkingBranch).toHaveBeenCalledOnce()

    await vi.advanceTimersByTimeAsync(DEFAULT_STALE_PENDING_AFTER_MS)
    // The stalled anchor settled, so the queued refresh fired a real request.
    expect(getWorkingBranch).toHaveBeenCalledTimes(2)

    fresh.resolve(READY)
    await expect(refreshed).resolves.toEqual(READY)
    expect(useGitStore.getState().status).toEqual(READY)
    expect(useGitStore.getState().statusError).toBeNull()
  })
})

describe("useGitStore durable-storage actions", () => {
  const BOUND: GitWorkingBranchResponse = {
    ...READY,
    storage: "bound",
    storage_remote: "uc://cat.sch.vol/projects/demo",
    sync: { state: "synced", pending: 0, failure: null, message: null },
  }

  beforeEach(async () => {
    await resetGitStoreForTests()
    vi.clearAllMocks()
  })

  it("binds, then refreshes readiness so the chip reflects the new binding", async () => {
    // Bind is asynchronous: the route accepts and the real outcome arrives
    // later through the polled bind status, not from this call.
    const bindResult = {
      outcome: "pending" as const,
      remote_url: "uc://cat.sch.vol/projects/demo",
      message: "Saving this project to storage - you can keep working.",
    }
    vi.mocked(bindGitStorage).mockResolvedValue(bindResult)
    vi.mocked(getWorkingBranch).mockResolvedValue(BOUND)

    const returned = await useGitStore.getState().bindStorage("uc://cat.sch.vol/projects/demo")

    expect(returned).toEqual(bindResult)
    expect(bindGitStorage).toHaveBeenCalledWith("uc://cat.sch.vol/projects/demo")
    expect(useGitStore.getState().status?.storage).toBe("bound")
  })

  it("acknowledging a finished bind stores the readiness the server returns", async () => {
    vi.mocked(acknowledgeGitBind).mockResolvedValue(BOUND)

    await useGitStore.getState().acknowledgeBind()

    expect(useGitStore.getState().status).toEqual(BOUND)
  })

  it("forking does NOT refresh readiness - this session's binding is untouched", async () => {
    const fork = { remote_url: "uc://cat.sch.vol/projects/fork", forked_from: "uc://cat.sch.vol/projects/demo" }
    vi.mocked(forkGitStorage).mockResolvedValue(fork as never)

    const returned = await useGitStore.getState().forkStorage(
      "uc://cat.sch.vol/projects/demo",
      "uc://cat.sch.vol/projects/fork",
    )

    expect(returned).toEqual(fork)
    expect(getWorkingBranch).not.toHaveBeenCalled()
  })

  it("checking upstream returns the measurement without touching stored state", async () => {
    const upstream = { ahead: 0, behind: 2, can_fast_forward: true }
    vi.mocked(checkGitUpstream).mockResolvedValue(upstream as never)

    expect(await useGitStore.getState().checkUpstream()).toEqual(upstream)
    expect(useGitStore.getState().status).toBeNull()
  })

  it("pulling upstream refreshes readiness, since the ledger moved", async () => {
    vi.mocked(pullGitUpstream).mockResolvedValue({ working_branch: "dev" } as never)
    vi.mocked(getWorkingBranch).mockResolvedValue(BOUND)

    await useGitStore.getState().pullUpstream()

    expect(getWorkingBranch).toHaveBeenCalled()
    expect(useGitStore.getState().status?.storage).toBe("bound")
  })

  it("retrying a failed sync stores the refreshed readiness it returns", async () => {
    const pending: GitWorkingBranchResponse = {
      ...BOUND,
      sync: { state: "pending", pending: 2, failure: null, message: null },
    }
    vi.mocked(retryGitStorageSync).mockResolvedValue(pending)

    const returned = await useGitStore.getState().retrySync()

    expect(returned).toEqual(pending)
    expect(useGitStore.getState().status?.sync?.pending).toBe(2)
  })
})

// A store write's answer belongs to the store as it is: settling after a reset (a test's
// teardown) it publishes nothing and refreshes nothing, and still answers its caller.
describe("useGitStore writes that settle after the store is reset", () => {
  beforeEach(async () => {
    await resetGitStoreForTests()
    vi.clearAllMocks()
  })

  const held = <T,>() => {
    let settle!: { resolve: (value: T) => void; reject: (error: unknown) => void }
    const promise = new Promise<T>((resolve, reject) => { settle = { resolve, reject } })
    return { promise, ...settle }
  }

  it("a bind hands back its answer without reading readiness again", async () => {
    const answered = held<Awaited<ReturnType<typeof bindGitStorage>>>()
    vi.mocked(bindGitStorage).mockReturnValueOnce(answered.promise)
    const bound = useGitStore.getState().bindStorage("uc://cat.sch.vol/projects/demo")
    useGitStore.getState().resetForTests()

    const result = { outcome: "pending" as const, remote_url: "uc://cat.sch.vol/projects/demo", message: "Saving" }
    answered.resolve(result)

    await expect(bound).resolves.toEqual(result)
    expect(getWorkingBranch).not.toHaveBeenCalled()
  })

  it("a bind refused after the reset still rejects its caller", async () => {
    const answered = held<Awaited<ReturnType<typeof bindGitStorage>>>()
    vi.mocked(bindGitStorage).mockReturnValueOnce(answered.promise)
    const bound = useGitStore.getState().bindStorage("uc://cat.sch.vol/projects/demo")
    useGitStore.getState().resetForTests()

    answered.reject(new Error("volume not found"))

    await expect(bound).rejects.toThrow("volume not found")
  })

  it("a pull hands back its answer without reading readiness again", async () => {
    const answered = held<Awaited<ReturnType<typeof pullGitUpstream>>>()
    vi.mocked(pullGitUpstream).mockReturnValueOnce(answered.promise)
    const pulled = useGitStore.getState().pullUpstream()
    useGitStore.getState().resetForTests()

    answered.resolve({ working_branch: "dev" } as never)

    await expect(pulled).resolves.toEqual({ working_branch: "dev" })
    expect(getWorkingBranch).not.toHaveBeenCalled()
  })

  it("a sync retry hands back the readiness it returns without storing it", async () => {
    const answered = held<GitWorkingBranchResponse>()
    vi.mocked(retryGitStorageSync).mockReturnValueOnce(answered.promise)
    const retried = useGitStore.getState().retrySync()
    useGitStore.getState().resetForTests()

    answered.resolve(READY)

    await expect(retried).resolves.toEqual(READY)
    expect(useGitStore.getState().status).toBeNull()
  })
})

describe("useGitStore reopens the storage dialog when a background bind fails", () => {
  const failedBind = (): GitWorkingBranchResponse => ({
    ...READY,
    storage: "unbound",
    storage_bind: {
      state: "failed",
      outcome: null,
      message: "That location is in use by another app.",
      claim: null,
      remote_url: "uc://cat.sch.vol/projects/demo",
    },
  })

  beforeEach(async () => {
    await resetGitStoreForTests()
    vi.clearAllMocks()
  })

  it("brings the dialog back, since the user asked for durable storage and has not got it", async () => {
    vi.mocked(getWorkingBranch).mockResolvedValue(failedBind())

    await useGitStore.getState().loadStatus()

    expect(useGitStore.getState().modal).toBe("storage")
  })

  it("never steals focus from a modal the user already has open", async () => {
    useGitStore.setState({ modal: "divergence" })
    vi.mocked(getWorkingBranch).mockResolvedValue(failedBind())

    await useGitStore.getState().loadStatus()

    expect(useGitStore.getState().modal).toBe("divergence")
  })

  it("leaves the UI alone when the bind did not fail", async () => {
    vi.mocked(getWorkingBranch).mockResolvedValue({
      ...READY,
      storage: "bound",
      storage_bind: {
        state: "succeeded",
        outcome: "adopted",
        message: null,
        claim: null,
        remote_url: "uc://cat.sch.vol/projects/demo",
      },
    })

    await useGitStore.getState().loadStatus()

    expect(useGitStore.getState().modal).toBeNull()
  })

  it("leaves the UI alone when readiness carries no bind at all", async () => {
    vi.mocked(getWorkingBranch).mockResolvedValue(READY)

    await useGitStore.getState().loadStatus()

    expect(useGitStore.getState().modal).toBeNull()
  })
})
