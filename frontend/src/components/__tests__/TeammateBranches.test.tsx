import { describe, it, expect, vi, beforeEach, afterEach } from "vitest"
import { render, screen, fireEvent, cleanup, waitFor, act } from "@testing-library/react"
import BranchManager from "../BranchManager"
import useGitStore from "../../stores/useGitStore"
import useGraphStore from "../../stores/useGraphStore"
import useQuestionStore from "../../stores/useQuestionStore"
import useToastStore from "../../stores/useToastStore"
import useWorkbenchStore from "../../stores/useWorkbenchStore"

const mockGetWorkingBranches = vi.fn()
const mockSetWorkingBranch = vi.fn()
const mockRefresh = vi.fn()
const mockGetWorkingBranch = vi.fn()
const mockGetPrefs = vi.fn()
const mockCreateWorkingBranch = vi.fn()

vi.mock("../../api/client", () => ({
  getWorkingBranches: (...a: unknown[]) => mockGetWorkingBranches(...a),
  setWorkingBranch: (...a: unknown[]) => mockSetWorkingBranch(...a),
  refreshRemoteBranches: (...a: unknown[]) => mockRefresh(...a),
  getWorkingBranch: (...a: unknown[]) => mockGetWorkingBranch(...a),
  getGitPrefs: (...a: unknown[]) => mockGetPrefs(...a),
  setGitPrefs: vi.fn(),
  createWorkingBranch: (...a: unknown[]) => mockCreateWorkingBranch(...a),
  gitArchiveBranch: vi.fn(),
  gitDeleteBranch: vi.fn(),
  restoreBranch: vi.fn(),
  undeleteBranch: vi.fn(),
}))

const own = {
  name: "demo",
  is_current: true,
  is_archived: false,
  has_unmerged_saves: false,
  has_uncommitted_changes: false,
  tip: "a".repeat(40),
  ledger_tip: "b".repeat(40),
  is_checked_out: true,
}
const teammate = (over: Record<string, unknown> = {}) => ({
  remote: "origin",
  name: "alice-rates",
  tip: "c".repeat(40),
  ledger_tip: "d".repeat(40),
  recorded_by: "Alice",
  recorded_at: new Date(Date.now() - 3 * 60 * 60 * 1000).toISOString(),
  ...over,
})
const listing = (remoteBranches: unknown[], remotes = ["origin"]) => ({
  current: "demo",
  deleted: [],
  branches: [own],
  remote_branches: remoteBranches,
  remotes: remotes.map((name) => ({ name, default_branch: "main" })),
})

describe("Teammates' branches", () => {
  beforeEach(() => {
    vi.clearAllMocks()
    useGitStore.setState({
      branches: [],
      remoteBranches: [],
      remotes: [],
      branchesLoaded: false,
      branchesLoading: false,
      branchesError: null,
      historyNonce: 0,
      commitNonce: 0,
    })
    useGraphStore.setState({ undoStack: [], redoStack: [], vcBusy: false, dirty: false })
    useWorkbenchStore.setState({ formDirty: false })
    useToastStore.setState({ toasts: [] })
    useQuestionStore.setState({ question: null })
    mockGetWorkingBranch.mockResolvedValue({ working_branch: "demo", state: "ready" })
    mockGetPrefs.mockResolvedValue({ skip_switch_confirm: true })
    mockSetWorkingBranch.mockResolvedValue({ working_branch: "alice-rates", state: "ready" })
  })
  afterEach(cleanup)

  it("lists each remote's branches with who saved them and when, and fetches nothing", async () => {
    mockGetWorkingBranches.mockResolvedValue(listing([
      teammate(),
      teammate({ remote: "upstream", name: "bob-claims", recorded_by: "Bob" }),
    ], ["origin", "upstream"]))
    render(<BranchManager />)
    await waitFor(() => expect(screen.getAllByTestId("teammate-branch")).toHaveLength(2))
    const groups = screen.getAllByTestId("teammate-branches-remote")
    expect(groups[0]).toHaveTextContent("origin")
    expect(groups[0]).toHaveTextContent("alice-rates")
    expect(groups[0]).toHaveTextContent("Alice · 3h ago")
    expect(groups[1]).toHaveTextContent("upstream")
    expect(groups[1]).toHaveTextContent("bob-claims")
    expect(mockRefresh).not.toHaveBeenCalled()
  })

  it("is not shown in a project with no remote", async () => {
    mockGetWorkingBranches.mockResolvedValue(listing([], []))
    render(<BranchManager />)
    await waitFor(() => expect(screen.getByTestId("branch-manager-current")).toBeInTheDocument())
    expect(screen.queryByTestId("teammate-branches")).toBeNull()
  })

  it("Refresh replaces the list and names a remote it could not reach", async () => {
    mockGetWorkingBranches.mockResolvedValue(listing([teammate()]))
    mockRefresh.mockResolvedValue({
      remote_branches: [teammate({ name: "alice-later" })],
      unreachable: [{ remote: "gone", message: "Could not refresh 'gone'. Check your connection or credentials and try again." }],
    })
    render(<BranchManager />)
    await waitFor(() => expect(screen.getByText("alice-rates")).toBeInTheDocument())
    fireEvent.click(screen.getByTestId("teammate-branches-refresh"))
    await waitFor(() => expect(screen.getByText("alice-later")).toBeInTheDocument())
    expect(screen.queryByText("alice-rates")).toBeNull()
    expect(useToastStore.getState().toasts.map((t) => t.text)).toContain(
      "Could not refresh 'gone'. Check your connection or credentials and try again.",
    )
  })

  it("Open is a switch to the remote's branch, through the unsaved-edits guard", async () => {
    mockGetWorkingBranches.mockResolvedValue(listing([teammate()]))
    useGraphStore.setState({ dirty: true })
    render(<BranchManager onSave={vi.fn().mockResolvedValue(true)} />)
    await waitFor(() => expect(screen.getByText("alice-rates")).toBeInTheDocument())
    fireEvent.click(screen.getByTestId("teammate-branch-open"))
    expect(mockSetWorkingBranch).not.toHaveBeenCalled()
    fireEvent.click(await screen.findByRole("button", { name: "Discard" }))
    await waitFor(() => expect(mockSetWorkingBranch).toHaveBeenCalledWith("alice-rates", false, { remote: "origin" }))
    await waitFor(() => expect(useToastStore.getState().toasts.map((t) => t.text)).toContain("Opened alice-rates"))
  })

  it("asks to record or put back files changed outside Haute, and opens with the choice", async () => {
    mockGetWorkingBranches.mockResolvedValue(listing([teammate()]))
    mockSetWorkingBranch
      .mockRejectedValueOnce(Object.assign(new Error("rates.csv has changed on disk outside Haute."), {
        rawDetail: { error_code: "unrecorded_files", message: "rates.csv has changed on disk outside Haute.", files: ["rates.csv"], token: "t1" },
      }))
      .mockResolvedValueOnce({ working_branch: "alice-rates", state: "ready" })
    render(<BranchManager />)
    await waitFor(() => expect(screen.getByText("alice-rates")).toBeInTheDocument())
    fireEvent.click(screen.getByTestId("teammate-branch-open"))
    await waitFor(() => expect(useQuestionStore.getState().question?.list).toEqual(["rates.csv"]))
    act(() => useQuestionStore.getState().answer({ choice: "other", reason: "" })) // Record
    await waitFor(() => expect(mockSetWorkingBranch).toHaveBeenLastCalledWith("alice-rates", false, {
      settle: { choice: "record", files: ["rates.csv"], token: "t1" },
      remote: "origin",
    }))
  })

  it("a refused open says why and lists the branches again", async () => {
    mockGetWorkingBranches.mockResolvedValue(listing([teammate()]))
    mockSetWorkingBranch.mockRejectedValueOnce(new Error("'alice-rates' is no longer on 'origin'. Refresh the list."))
    render(<BranchManager />)
    await waitFor(() => expect(screen.getByText("alice-rates")).toBeInTheDocument())
    const listed = mockGetWorkingBranches.mock.calls.length
    fireEvent.click(screen.getByTestId("teammate-branch-open"))
    await waitFor(() => expect(screen.getByTestId("branch-manager-error")).toHaveTextContent(
      "Could not open: 'alice-rates' is no longer on 'origin'. Refresh the list.",
    ))
    await waitFor(() => expect(mockGetWorkingBranches.mock.calls.length).toBeGreaterThan(listed))
  })

  it("creates a branch from each remote's latest default and opens it", async () => {
    mockGetWorkingBranches.mockResolvedValue(listing([], ["origin", "upstream"]))
    mockCreateWorkingBranch.mockResolvedValue({ working_branch: "bob-next", moved: false, switched: true, last_save_sha: "e".repeat(40) })
    render(<BranchManager />)
    await waitFor(() => expect(screen.getByTestId("branch-manager-current")).toBeInTheDocument())
    fireEvent.change(screen.getByTestId("branch-manager-create-input"), { target: { value: "bob-next" } })
    fireEvent.click(screen.getByTestId("branch-manager-create-menu"))
    const items = screen.getAllByTestId("branch-manager-create-from-default")
    expect(items.map((item) => item.textContent)).toEqual([
      "Create from latest main (origin)",
      "Create from latest main (upstream)",
    ])
    fireEvent.click(items[1])
    await waitFor(() => expect(mockCreateWorkingBranch).toHaveBeenCalledWith("bob-next", { fromDefault: "upstream", switch: true }))
    await waitFor(() => expect(useToastStore.getState().toasts.map((t) => t.text)).toContain("Created bob-next from upstream"))
  })
})
