/**
 * The Quotes page's list (specs/workbench): a page of the list asked for, the next pages,
 * a reload that keeps the rows showing, and an answer to a list since left dropped.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

vi.mock("../../api/app", () => ({ fetchAppPolicies: vi.fn() }))

import { fetchAppPolicies } from "../../api/app"
import { ApiError } from "../../api/client"
import type { WorkbenchAppPoliciesResponse } from "../../api/types"
import { quotesQueryOf } from "../route"
import useQuoteListStore from "../useQuoteListStore"
import { policyRow } from "./fixtures"

const BOUND = quotesQueryOf("?status=bound")
const ALL = quotesQueryOf("")
const page = (references: string[], next: string | null = null): WorkbenchAppPoliciesResponse => ({
  policies: references.map((reference) => policyRow({ reference })),
  next_cursor: next,
  counts: { bound: references.length },
})
const store = () => useQuoteListStore.getState()

describe("useQuoteListStore", () => {
  beforeEach(() => {
    useQuoteListStore.setState({ query: null, policies: [], counts: {}, next: null, status: "idle", error: null, loadingMore: false })
  })

  afterEach(() => vi.clearAllMocks())

  it("loads a list, and the same list again only when asked, keeping its rows meanwhile", async () => {
    vi.mocked(fetchAppPolicies).mockResolvedValueOnce(page(["a"])).mockResolvedValueOnce(page(["a", "b"]))
    await store().load(BOUND)
    await store().load(BOUND)
    expect(fetchAppPolicies).toHaveBeenCalledTimes(1)

    const again = store().load(BOUND, true)
    expect(store()).toMatchObject({ status: "ready", policies: [expect.objectContaining({ reference: "a" })] })
    await again
    expect(store().policies.map((policy) => policy.reference)).toEqual(["a", "b"])
  })

  it("loads the list shown again, whichever it is now", async () => {
    vi.mocked(fetchAppPolicies).mockResolvedValue({ policies: [], counts: {}, next_cursor: null })
    await store().reload()
    expect(fetchAppPolicies).not.toHaveBeenCalled()

    await store().load(BOUND)
    await store().load(ALL)
    await store().reload()

    expect(vi.mocked(fetchAppPolicies).mock.calls.at(-1)?.[0]).toEqual(ALL)
    expect(fetchAppPolicies).toHaveBeenCalledTimes(3)
  })

  it("drops an answer to a list since left", async () => {
    let first: (value: WorkbenchAppPoliciesResponse) => void = () => {}
    vi.mocked(fetchAppPolicies).mockReturnValueOnce(new Promise((resolve) => (first = resolve))).mockResolvedValueOnce(page(["all"]))
    const bound = store().load(BOUND)
    await store().load(ALL)
    first(page(["bound"]))
    await bound

    expect(store().query).toEqual(ALL)
    expect(store().policies.map((policy) => policy.reference)).toEqual(["all"])
  })

  it("loads the next page after the last, and says why one could not be read", async () => {
    vi.mocked(fetchAppPolicies).mockResolvedValueOnce(page(["a"], "c1")).mockResolvedValueOnce(page(["b"], "c2")).mockRejectedValueOnce(new ApiError("HTTP 500", 500, "down"))
    await store().load(BOUND)
    await store().more()
    expect(store().policies.map((policy) => policy.reference)).toEqual(["a", "b"])
    expect(fetchAppPolicies).toHaveBeenLastCalledWith(BOUND, "c1")

    await store().more()
    expect(store()).toMatchObject({ error: "down", loadingMore: false, next: "c2" })
  })

  it("shows a reference once, where and as it was read last, when it moved between two pages", async () => {
    const moved = { ...page(["b", "c"], null), policies: [policyRow({ reference: "b", version: 10 }), policyRow({ reference: "c" })] }
    vi.mocked(fetchAppPolicies).mockResolvedValueOnce(page(["b", "a"], "c1")).mockResolvedValueOnce(moved)
    await store().load(BOUND)

    await store().more()

    expect(store().policies.map(({ reference, version }) => [reference, version])).toEqual([["a", 9], ["b", 10], ["c", 9]])
  })

  it("lets another list load its own further page while the first's is awaited, and keeps it when that answer comes", async () => {
    let firstMore: (value: WorkbenchAppPoliciesResponse) => void = () => {}
    vi.mocked(fetchAppPolicies)
      .mockResolvedValueOnce(page(["a"], "mine-1"))
      .mockReturnValueOnce(new Promise((resolve) => (firstMore = resolve)))
      .mockResolvedValueOnce(page(["t"], "all-1"))
      .mockResolvedValueOnce(page(["t2"], null))
    await store().load(BOUND)
    const awaited = store().more()
    expect(store().loadingMore).toBe(true)

    await store().load(ALL)
    expect(store().loadingMore).toBe(false)
    await store().more()
    expect(vi.mocked(fetchAppPolicies).mock.calls.at(-1)).toEqual([ALL, "all-1"])
    expect(store().policies.map((policy) => policy.reference)).toEqual(["t", "t2"])

    firstMore(page(["b"], "mine-2"))
    await awaited
    expect(store()).toMatchObject({ query: ALL, next: null, loadingMore: false })
    expect(store().policies.map((policy) => policy.reference)).toEqual(["t", "t2"])
  })

  it("keeps a further page the newer list is loading when the first list's page answers", async () => {
    let firstMore: (value: WorkbenchAppPoliciesResponse) => void = () => {}
    let allMore: (value: WorkbenchAppPoliciesResponse) => void = () => {}
    vi.mocked(fetchAppPolicies)
      .mockResolvedValueOnce(page(["a"], "mine-1"))
      .mockReturnValueOnce(new Promise((resolve) => (firstMore = resolve)))
      .mockResolvedValueOnce(page(["t"], "all-1"))
      .mockReturnValueOnce(new Promise((resolve) => (allMore = resolve)))
    await store().load(BOUND)
    const awaited = store().more()
    await store().load(ALL)
    const alls = store().more()
    firstMore(page(["b"], "mine-2"))
    await awaited
    expect(store().loadingMore).toBe(true)
    allMore(page(["t2"], null))
    await alls
    expect(store()).toMatchObject({ loadingMore: false, next: null })
  })

  it("loads nothing more past the last page", async () => {
    vi.mocked(fetchAppPolicies).mockResolvedValueOnce(page(["a"]))
    await store().load(BOUND)
    await store().more()
    expect(fetchAppPolicies).toHaveBeenCalledTimes(1)
  })

  it("says why a list could not be read, and reads it again after", async () => {
    vi.mocked(fetchAppPolicies).mockRejectedValueOnce(new ApiError("HTTP 500", 500, "down")).mockResolvedValueOnce(page(["a"]))
    await store().load(BOUND)
    expect(store()).toMatchObject({ status: "error", error: "down" })
    await store().load(BOUND)
    expect(store().status).toBe("ready")
  })
})
