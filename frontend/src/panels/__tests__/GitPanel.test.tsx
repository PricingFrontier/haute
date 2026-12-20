import { describe, it, expect, vi, beforeEach, afterEach } from "vitest"
import { render, screen, fireEvent, cleanup, waitFor, within, act } from "@testing-library/react"
import GitPanel from "../GitPanel"
import { clearGitPanelCaches } from "../gitPanelCache"
import useGitStore, { resetGitStoreForTests } from "../../stores/useGitStore"
import useGraphStore from "../../stores/useGraphStore"
import useWorkbenchFormStore from "../../stores/useWorkbenchFormStore"
import useWorkbenchStore from "../../stores/useWorkbenchStore"
import useToastStore from "../../stores/useToastStore"

// The panel reads working-branch status from useGitStore (which calls
// getWorkingBranch) and fetches the milestone/ledger history directly.
const mockGetWorkingBranch = vi.fn()
const mockGetMilestones = vi.fn()
const mockGetMilestoneSaves = vi.fn()
const mockGetPendingSaves = vi.fn()
const mockCreateWorkingBranch = vi.fn()
const mockGetWorkingBranches = vi.fn()
const mockGetGitGraph = vi.fn()
const mockSetWorkingBranch = vi.fn()
const mockDeleteBranch = vi.fn()
const mockGetGitPrefs = vi.fn()

vi.mock("../../api/client", () => ({
  getWorkingBranch: (...a: unknown[]) => mockGetWorkingBranch(...a),
  getMilestones: (...a: unknown[]) => mockGetMilestones(...a),
  getMilestoneSaves: (...a: unknown[]) => mockGetMilestoneSaves(...a),
  getPendingSaves: (...a: unknown[]) => mockGetPendingSaves(...a),
  // GitPanel now embeds <BranchManager/>, which loads working branches + prefs.
  getWorkingBranches: (...a: unknown[]) => mockGetWorkingBranches(...a),
  getGitGraph: (...a: unknown[]) => mockGetGitGraph(...a),
  setWorkingBranch: (...a: unknown[]) => mockSetWorkingBranch(...a),
  createWorkingBranch: (...a: unknown[]) => mockCreateWorkingBranch(...a),
  gitArchiveBranch: vi.fn(),
  gitDeleteBranch: (...a: unknown[]) => mockDeleteBranch(...a),
  restoreBranch: vi.fn(),
  undeleteBranch: vi.fn(),
  getGitPrefs: (...a: unknown[]) => mockGetGitPrefs(...a),
  setGitPrefs: vi.fn(),
  getGitRemotes: vi.fn(() => Promise.resolve({ remotes: [], working_branch: null })),
  gitPush: vi.fn(),
}))

// jsdom does not provide ResizeObserver; the rail overlay measures the
// milestones box with one (same idiom as DataPreview.test.tsx). jsdom rects
// are all zero-height, so overlay assertions here are presence-only — never
// geometry.
class MockResizeObserver {
  observe() {}
  unobserve() {}
  disconnect() {}
}

const now = () => new Date().toISOString()

const readyStatus = {
  working_branch: "pricing-dev",
  current_branch: "pricing-dev-save",
  state: "ready",
  eligible_branches: [],
  identity_set: true,
  user_name: "Nick",
  user_email: "n@example.com",
  last_save_sha: "abc12345",
  errors: [],
}

const milestones = {
  working_branch: "pricing-dev",
  entries: [
    { sha: "m1full", short_sha: "m1abc", message: "First milestone", timestamp: now(), version_label: "1.0" },
    { sha: "m2full", short_sha: "m2def", message: "Second milestone", timestamp: now(), version_label: null },
  ],
}

// Benign default for the rail's graph fetch: layout maps it to an empty rail,
// so every test that doesn't opt into a topology renders exactly as before.
const emptyGraph = { working_branch: null, order: [], branches: [] }

// Two-branch topology matching the `milestones` fixture: the viewed spine
// (m1 folds two saves; m2 is the root) plus a child forked at m2.
const graphTwoBranch = {
  working_branch: "pricing-dev",
  order: ["pricing-dev", "pricing/nick/spur"],
  branches: [
    {
      name: "pricing-dev", is_archived: false, is_current: true, tip_sha: "m1full",
      fork_point_sha: null, fork_of: null,
      fork_source_sha: null, fork_credit_sha: null, truncated: false,
      entries: [
        { sha: "m1full", short_sha: "m1abc", message: "First milestone", timestamp: now(), version_label: "1.0", is_root: false, parents: ["m2full", "s2"] },
        { sha: "m2full", short_sha: "m2def", message: "Second milestone", timestamp: now(), version_label: null, is_root: true, parents: [] },
      ],
    },
    {
      name: "pricing/nick/spur", is_archived: false, is_current: false, tip_sha: "b1full",
      fork_point_sha: "m2full", fork_of: "pricing-dev",
      fork_source_sha: null, fork_credit_sha: null, truncated: false,
      entries: [
        { sha: "b1full", short_sha: "b1abcd", message: "Spur milestone", timestamp: now(), version_label: null, is_root: false, parents: ["m2full", "s9"] },
        { sha: "m2full", short_sha: "m2def", message: "Second milestone", timestamp: now(), version_label: null, is_root: true, parents: [] },
      ],
    },
  ],
}

// Variant where the spur was spawned from the ledger save s2, which milestone
// m1 folds: the chip credits m1 while collapsed and moves onto the save row
// once m1 is expanded.
const graphSaveFork = {
  ...graphTwoBranch,
  branches: [
    graphTwoBranch.branches[0],
    {
      ...graphTwoBranch.branches[1],
      fork_source_sha: "s2",
      fork_credit_sha: "m1full",
    },
  ],
}

// The branch manager's listing of pricing-dev and scratch, the project on *current*.
const listed = (current: string) => ({
  current,
  deleted: [],
  remote_branches: [],
  remotes: [],
  branches: ["pricing-dev", "scratch"].map((name) => ({
    name,
    is_current: name === current,
    is_archived: false,
    has_unmerged_saves: false,
    has_uncommitted_changes: false,
    tip: "a".repeat(40),
    ledger_tip: "b".repeat(40),
    is_checked_out: name === current,
  })),
})

describe("GitPanel", () => {
  const defaultProps = { onClose: vi.fn() }

  beforeEach(async () => {
    vi.clearAllMocks()
    // The panel's session caches are module-level (they survive remounts by
    // design) — reset them so tests stay independent.
    clearGitPanelCaches()
    globalThis.ResizeObserver = MockResizeObserver as unknown as typeof ResizeObserver
    await resetGitStoreForTests()
    // Switches record undoable VC entries on the graph store's history stacks.
    useGraphStore.setState({ dirty: false, undoStack: [], redoStack: [], vcBusy: false })
    // The workbench form's unsaved edits guard a switch as the canvas's do: a
    // test that marks them, stubbing the form's reload, must not leave the next
    // test's switch asking first.
    useWorkbenchStore.setState({ formDirty: false })
    useWorkbenchFormStore.setState({ reload: useWorkbenchFormStore.getInitialState().reload })
    mockGetWorkingBranch.mockResolvedValue(readyStatus)
    mockSetWorkingBranch.mockResolvedValue({})
    mockGetMilestones.mockResolvedValue(milestones)
    mockGetPendingSaves.mockResolvedValue({ saves: [] })
    mockGetMilestoneSaves.mockResolvedValue({ saves: [] })
    mockCreateWorkingBranch.mockResolvedValue({ working_branch: "x", moved: false, switched: false, last_save_sha: null })
    mockGetWorkingBranches.mockResolvedValue({ current: "pricing-dev", deleted: [], remote_branches: [], remotes: [], branches: [] })
    mockGetGitGraph.mockResolvedValue(emptyGraph)
    mockGetGitPrefs.mockResolvedValue({ skip_switch_confirm: false })
  })

  afterEach(async () => {
    cleanup()
    await resetGitStoreForTests()
  })

  it("renders the panel", async () => {
    render(<GitPanel {...defaultProps} />)
    await waitFor(() => expect(screen.getByTestId("git-panel")).toBeInTheDocument())
  })

  it("close button calls onClose", async () => {
    const onClose = vi.fn()
    render(<GitPanel onClose={onClose} />)
    await waitFor(() => expect(screen.getByTestId("git-panel")).toBeInTheDocument())
    fireEvent.click(screen.getByTitle("Close"))
    expect(onClose).toHaveBeenCalledOnce()
  })

  it("keeps a refused delete's banner when the project turns out to be on that branch", async () => {
    // Another page switched the project onto scratch after this page listed it. The delete
    // is refused, and the status read after it moves the panel onto scratch: the manager is
    // made afresh for that branch, and what it refused has to outlast that.
    const moved = "'scratch' changed since you chose to delete it: the project is on it now. Look again, then retry."
    mockGetWorkingBranches.mockResolvedValue(listed("pricing-dev"))
    mockDeleteBranch.mockRejectedValue(new Error(moved))
    render(<GitPanel {...defaultProps} />)
    await waitFor(() => expect(screen.getAllByTestId("branch-manager-delete")).toHaveLength(2))
    fireEvent.click(screen.getAllByTestId("branch-manager-delete")[1])
    expect(screen.getByTestId("branch-manager-confirm")).toHaveTextContent("Delete scratch?")

    mockGetWorkingBranch.mockResolvedValue({ ...readyStatus, working_branch: "scratch", current_branch: "scratch-save" })
    mockGetWorkingBranches.mockResolvedValue(listed("scratch"))
    const managersMade = mockGetGitPrefs.mock.calls.length // a manager reads its preferences once, as it is made
    fireEvent.click(screen.getByTestId("branch-manager-confirm-delete"))

    await waitFor(() => expect(useGitStore.getState().status?.working_branch).toBe("scratch"))
    await waitFor(() => expect(mockGetGitPrefs.mock.calls.length).toBeGreaterThan(managersMade))
    expect(screen.getByTestId("branch-manager-error")).toHaveTextContent(`Could not delete: ${moved}`)
    expect(screen.queryByTestId("branch-manager-confirm")).not.toBeInTheDocument()
  })

  it("says a branch action's refusal that lands after the panel has moved to another branch", async () => {
    // The delete is still out when the panel moves to a peek of scratch, so the manager that
    // asked is gone by the time the server refuses. The one showing says it all the same.
    let refuse: (reason: Error) => void = () => {}
    mockDeleteBranch.mockReturnValue(new Promise((_, reject) => { refuse = reject }))
    mockGetWorkingBranches.mockResolvedValue(listed("pricing-dev"))
    render(<GitPanel {...defaultProps} />)
    await waitFor(() => expect(screen.getAllByTestId("branch-manager-delete")).toHaveLength(2))
    fireEvent.click(screen.getAllByTestId("branch-manager-delete")[1])
    fireEvent.click(screen.getByTestId("branch-manager-confirm-delete"))
    await waitFor(() => expect(mockDeleteBranch).toHaveBeenCalled())

    const managersMade = mockGetGitPrefs.mock.calls.length
    act(() => useGitStore.setState({ peekBranch: "scratch" }))
    await waitFor(() => expect(mockGetGitPrefs.mock.calls.length).toBeGreaterThan(managersMade))
    expect(screen.queryByTestId("branch-manager-error")).not.toBeInTheDocument()

    await act(async () => refuse(new Error("a file in the project is held open")))
    await waitFor(() =>
      expect(screen.getByTestId("branch-manager-error")).toHaveTextContent(
        "Could not delete: a file in the project is held open",
      ),
    )
  })

  it("titles the panel 'Version Control' (branch/commit live in the toolbar)", async () => {
    render(<GitPanel {...defaultProps} />)
    await waitFor(() => expect(screen.getByTestId("git-panel")).toBeInTheDocument())
    expect(screen.getByText("Version Control")).toBeInTheDocument()
    // Branch + commit are no longer duplicated in the panel header.
    expect(screen.queryByTestId("git-panel-working-branch")).not.toBeInTheDocument()
    expect(screen.queryByTestId("git-panel-ledger-sha")).not.toBeInTheDocument()
  })

  it("lists milestones with a version-label tag", async () => {
    render(<GitPanel {...defaultProps} />)
    await waitFor(() => expect(screen.getAllByTestId("git-panel-milestone")).toHaveLength(2))
    expect(screen.getByText("First milestone")).toBeInTheDocument()
    expect(screen.getByTestId("git-panel-milestone-label")).toHaveTextContent("1.0")
  })

  it("a row's Start a branch button names a branch and creates it opened at that version", async () => {
    render(<GitPanel {...defaultProps} />)
    await waitFor(() => expect(screen.getAllByTestId("git-panel-milestone")).toHaveLength(2))
    const older = screen.getAllByTestId("git-panel-milestone")[1]

    fireEvent.click(within(older).getByTestId("git-panel-start-branch"))
    const dialog = await screen.findByTestId("git-panel-fork-dialog")
    expect(dialog).toHaveTextContent("Start a branch from this version")
    fireEvent.change(screen.getByTestId("git-panel-fork-name"), { target: { value: "idea" } })
    expect(screen.getByTestId("git-panel-fork-create")).toHaveTextContent("Create & open")
    fireEvent.click(screen.getByTestId("git-panel-fork-create"))

    await waitFor(() =>
      expect(mockCreateWorkingBranch).toHaveBeenCalledWith("idea", { at: "m2full", move: false, switch: true }),
    )
  })

  it("a refused creation is said in a toast when the readiness read after it moves the panel off the naming step", async () => {
    // Another page switched the project while this one named its branch, and the creation is
    // refused: the read after it replaces the scope, and the naming step with its reason.
    mockCreateWorkingBranch.mockRejectedValueOnce(new Error("a file in the project is held open"))
    render(<GitPanel {...defaultProps} />)
    await waitFor(() => expect(screen.getAllByTestId("git-panel-milestone")).toHaveLength(2))
    fireEvent.click(within(screen.getAllByTestId("git-panel-milestone")[1]).getByTestId("git-panel-start-branch"))
    await screen.findByTestId("git-panel-fork-dialog")
    fireEvent.change(screen.getByTestId("git-panel-fork-name"), { target: { value: "idea" } })
    mockGetWorkingBranch.mockResolvedValue({ ...readyStatus, working_branch: "scratch", current_branch: "scratch-save" })
    fireEvent.click(screen.getByTestId("git-panel-fork-create"))

    await waitFor(() => expect(useGitStore.getState().status?.working_branch).toBe("scratch"))
    await waitFor(() =>
      expect(useToastStore.getState().toasts.map((t) => t.text)).toContain(
        "Could not create branch: a file in the project is held open",
      ),
    )
    expect(screen.queryByTestId("git-panel-fork-dialog")).not.toBeInTheDocument()
  })

  it("a refused name is said in the naming step, which keeps the name until it changes", async () => {
    mockCreateWorkingBranch.mockRejectedValueOnce(
      new Error("'motor pricing' can't be used as a branch name. Use letters, numbers, dashes and slashes, with no spaces."),
    )
    render(<GitPanel {...defaultProps} />)
    await waitFor(() => expect(screen.getAllByTestId("git-panel-milestone")).toHaveLength(2))
    fireEvent.click(within(screen.getAllByTestId("git-panel-milestone")[1]).getByTestId("git-panel-start-branch"))
    fireEvent.change(await screen.findByTestId("git-panel-fork-name"), { target: { value: "motor pricing" } })
    fireEvent.click(screen.getByTestId("git-panel-fork-create"))

    const refusal = await screen.findByTestId("git-panel-fork-error")
    expect(refusal).toHaveTextContent("Could not create branch: 'motor pricing' can't be used as a branch name.")
    expect(screen.getByTestId("git-panel-fork-name")).toHaveValue("motor pricing")
    expect(useToastStore.getState().toasts.filter((t) => t.type === "error")).toHaveLength(0)

    fireEvent.change(screen.getByTestId("git-panel-fork-name"), { target: { value: "motor-pricing" } })
    expect(screen.queryByTestId("git-panel-fork-error")).not.toBeInTheDocument()
  })

  describe("restoring a version", () => {
    it("is offered on every row but the current version: the newest milestone and its newest save", async () => {
      mockGetMilestoneSaves.mockResolvedValue({
        saves: [
          { sha: "s2", short_sha: "s2abc", message: "newest folded", timestamp: now(), files: [] },
          { sha: "s1", short_sha: "s1abc", message: "older folded", timestamp: now(), files: [] },
        ],
      })
      render(<GitPanel {...defaultProps} />)
      await waitFor(() => expect(screen.getAllByTestId("git-panel-milestone")).toHaveLength(2))
      const [newest, older] = screen.getAllByTestId("git-panel-milestone")
      expect(within(newest).queryByTestId("git-panel-restore")).not.toBeInTheDocument()
      expect(within(older).getByTestId("git-panel-restore")).toBeInTheDocument()

      fireEvent.click(newest) // expand the newest milestone's saves
      await waitFor(() => expect(screen.getAllByTestId("git-panel-save")).toHaveLength(2))
      const [newestSave, olderSave] = screen.getAllByTestId("git-panel-save")
      expect(within(newestSave).queryByTestId("git-panel-restore")).not.toBeInTheDocument()
      expect(within(olderSave).getByTestId("git-panel-restore")).toBeInTheDocument()
    })

    it("with saves pending, the newest pending save is the current version", async () => {
      mockGetPendingSaves.mockResolvedValue({
        saves: [
          { sha: "p2", short_sha: "p2abc", message: "newest pending", timestamp: now(), files: [] },
          { sha: "p1", short_sha: "p1abc", message: "older pending", timestamp: now(), files: [] },
        ],
      })
      render(<GitPanel {...defaultProps} />)
      await waitFor(() => expect(screen.getAllByTestId("git-panel-pending-save")).toHaveLength(2))
      const [newestPending, olderPending] = screen.getAllByTestId("git-panel-pending-save")
      expect(within(newestPending).queryByTestId("git-panel-restore")).not.toBeInTheDocument()
      expect(within(olderPending).getByTestId("git-panel-restore")).toBeInTheDocument()
      for (const milestone of screen.getAllByTestId("git-panel-milestone")) {
        expect(within(milestone).getByTestId("git-panel-restore")).toBeInTheDocument()
      }
    })

    it("the row button and the menu item request a restore of that row, and the current version's menu has none", async () => {
      render(<GitPanel {...defaultProps} />)
      await waitFor(() => expect(screen.getAllByTestId("git-panel-milestone")).toHaveLength(2))
      const [newest, older] = screen.getAllByTestId("git-panel-milestone")

      fireEvent.click(within(older).getByTestId("git-panel-restore"))
      expect(useGitStore.getState().restoreTarget).toEqual({ sha: "m2full", label: "Second milestone" })
      useGitStore.getState().closeRestore()

      fireEvent.contextMenu(older)
      await waitFor(() => expect(screen.getByTestId("git-panel-menu-restore")).toBeInTheDocument())
      fireEvent.click(screen.getByTestId("git-panel-menu-restore"))
      expect(useGitStore.getState().restoreTarget).toEqual({ sha: "m2full", label: "Second milestone" })
      expect(screen.queryByTestId("git-panel-fork-menu")).not.toBeInTheDocument()

      fireEvent.contextMenu(newest)
      await waitFor(() => expect(screen.getByTestId("git-panel-fork-menu")).toBeInTheDocument())
      expect(screen.queryByTestId("git-panel-menu-restore")).not.toBeInTheDocument()
    })

    it("is not offered while peeking another branch", async () => {
      mockGetMilestones.mockResolvedValue({
        working_branch: "pricing-dev",
        entries: [
          { sha: "b1full", short_sha: "b1abcd", message: "Spur milestone", timestamp: now(), version_label: null },
          { sha: "m2full", short_sha: "m2def", message: "Second milestone", timestamp: now(), version_label: null },
        ],
      })
      useGitStore.setState({ peekBranch: "pricing/nick/spur" })
      render(<GitPanel {...defaultProps} />)
      await waitFor(() => expect(screen.getAllByTestId("git-panel-milestone")).toHaveLength(2))
      expect(screen.queryByTestId("git-panel-restore")).not.toBeInTheDocument()

      fireEvent.contextMenu(screen.getAllByTestId("git-panel-milestone")[1])
      await waitFor(() => expect(screen.getByTestId("git-panel-fork-menu")).toBeInTheDocument())
      expect(screen.queryByTestId("git-panel-menu-restore")).not.toBeInTheDocument()
    })
  })

  it("shows an 'init' tag on the root (initial) milestone instead of a version label", async () => {
    mockGetMilestones.mockResolvedValue({
      working_branch: "pricing-dev",
      entries: [
        { sha: "m1full", short_sha: "m1abc", message: "Add factor", timestamp: now(), version_label: "1.0" },
        { sha: "root", short_sha: "root00", message: "Initial pricing project", timestamp: now(), version_label: null, is_root: true },
      ],
    })
    render(<GitPanel {...defaultProps} />)
    await waitFor(() => expect(screen.getByTestId("git-panel-milestone-init")).toBeInTheDocument())
    expect(screen.getByTestId("git-panel-milestone-init")).toHaveTextContent("init")
  })

  it("shows the empty state with no milestones", async () => {
    mockGetMilestones.mockResolvedValue({ working_branch: "pricing-dev", entries: [] })
    render(<GitPanel {...defaultProps} />)
    await waitFor(() => expect(screen.getByTestId("git-panel-empty")).toBeInTheDocument())
  })

  it("expands a milestone to its ledger saves on click", async () => {
    mockGetMilestoneSaves.mockResolvedValue({
      saves: [
        {
          sha: "s1", short_sha: "s1abc", message: "save one", timestamp: now(),
          files: [{ status: "M", path: "rating.py", old_path: null }],
        },
      ],
    })
    render(<GitPanel {...defaultProps} />)
    await waitFor(() => expect(screen.getAllByTestId("git-panel-milestone").length).toBeGreaterThan(0))
    fireEvent.click(screen.getAllByTestId("git-panel-milestone")[0])
    await waitFor(() => expect(screen.getByTestId("git-panel-save")).toBeInTheDocument())
    expect(screen.getByText("save one")).toBeInTheDocument()
    expect(mockGetMilestoneSaves).toHaveBeenCalledWith("m1full")
  })

  it("renders a rename with old and new paths stacked", async () => {
    mockGetMilestoneSaves.mockResolvedValue({
      saves: [
        {
          sha: "s1", short_sha: "s1abc", message: "rename", timestamp: now(),
          files: [{ status: "R", path: "config/b.json", old_path: "config/a.json" }],
        },
      ],
    })
    render(<GitPanel {...defaultProps} />)
    await waitFor(() => expect(screen.getAllByTestId("git-panel-milestone").length).toBeGreaterThan(0))
    fireEvent.click(screen.getAllByTestId("git-panel-milestone")[0])
    await waitFor(() => {
      const row = screen.getByTestId("git-panel-file")
      expect(row).toHaveTextContent("config/a.json") // old
      expect(row).toHaveTextContent("config/b.json") // new (stacked below)
    })
    // The status icon's name already is its tooltip text: no duplicate description.
    const statusIcon = screen.getByTestId("git-panel-file").querySelector("[aria-label='Renamed']")
    expect(statusIcon).not.toBeNull()
    expect(statusIcon).not.toHaveAttribute("aria-describedby")
  })

  it("collapses an expanded milestone on a second click", async () => {
    mockGetMilestoneSaves.mockResolvedValue({
      saves: [{ sha: "s1", short_sha: "s1abc", message: "save one", timestamp: now(), files: [] }],
    })
    render(<GitPanel {...defaultProps} />)
    await waitFor(() => expect(screen.getAllByTestId("git-panel-milestone").length).toBeGreaterThan(0))
    const first = screen.getAllByTestId("git-panel-milestone")[0]
    fireEvent.click(first)
    await waitFor(() => expect(screen.getByTestId("git-panel-save")).toBeInTheDocument())
    fireEvent.click(first)
    await waitFor(() => expect(screen.queryByTestId("git-panel-save")).not.toBeInTheDocument())
  })

  it("shows pending unmilestoned saves", async () => {
    mockGetPendingSaves.mockResolvedValue({
      saves: [{ sha: "p1", short_sha: "p1abc", message: "pending save", timestamp: now(), files: [] }],
    })
    render(<GitPanel {...defaultProps} />)
    await waitFor(() => expect(screen.getByTestId("git-panel-pending")).toBeInTheDocument())
    expect(screen.getByTestId("git-panel-pending-save")).toHaveTextContent("pending save")
  })

  it("selects (highlights) a save only on click - nothing is auto-selected on open", async () => {
    mockGetPendingSaves.mockResolvedValue({
      saves: [
        { sha: "a", short_sha: "aabc", message: "a", timestamp: now(), files: [] },
        { sha: "b", short_sha: "babc", message: "b", timestamp: now(), files: [] },
      ],
    })
    render(<GitPanel {...defaultProps} />)
    await waitFor(() => expect(screen.getAllByTestId("git-panel-pending-save").length).toBe(2))
    // No auto-select on open (S38): selection is click-driven only.
    expect(screen.getAllByTestId("git-panel-pending-save")[0]).not.toHaveAttribute("data-selected")
    fireEvent.click(screen.getAllByTestId("git-panel-pending-save")[1])
    expect(screen.getAllByTestId("git-panel-pending-save")[1]).toHaveAttribute("data-selected")
  })

  it("selects the new milestone after a commit (commit nonce)", async () => {
    render(<GitPanel {...defaultProps} />)
    await waitFor(() => expect(screen.getAllByTestId("git-panel-milestone").length).toBe(2))
    // Nothing selected on open.
    expect(screen.getAllByTestId("git-panel-milestone")[0]).not.toHaveAttribute("data-selected")
    // A milestone commit bumps the commit nonce → the top milestone is selected.
    useGitStore.getState().notifyMilestoneCommitted()
    await waitFor(() =>
      expect(screen.getAllByTestId("git-panel-milestone")[0]).toHaveAttribute("data-selected"),
    )
  })

  it("a save auto-refresh does NOT select the new milestone", async () => {
    render(<GitPanel {...defaultProps} />)
    await waitFor(() => expect(screen.getAllByTestId("git-panel-milestone").length).toBe(2))
    mockGetMilestones.mockClear()
    // A plain save bumps the history nonce → refresh only, no selection move.
    useGitStore.getState().notifyHistoryChanged()
    await waitFor(() => expect(mockGetMilestones).toHaveBeenCalled())
    expect(screen.getAllByTestId("git-panel-milestone")[0]).not.toHaveAttribute("data-selected")
  })

  it("auto-refreshes on a save/commit without collapsing an expanded milestone", async () => {
    mockGetMilestoneSaves.mockResolvedValue({
      saves: [{ sha: "s9", short_sha: "s9abc", message: "kept", timestamp: now(), files: [] }],
    })
    render(<GitPanel {...defaultProps} />)
    await waitFor(() => expect(screen.getAllByTestId("git-panel-milestone").length).toBe(2))
    fireEvent.click(screen.getAllByTestId("git-panel-milestone")[0]) // expand it
    await waitFor(() => expect(screen.getByTestId("git-panel-save")).toBeInTheDocument())
    mockGetMilestones.mockClear()
    // A save elsewhere bumps the history nonce → the panel re-fetches…
    useGitStore.getState().notifyHistoryChanged()
    await waitFor(() => expect(mockGetMilestones).toHaveBeenCalled())
    // …but the milestone the user opened stays expanded.
    expect(screen.getByTestId("git-panel-save")).toBeInTheDocument()
  })

  it("does not render the unwired v0 actions", async () => {
    render(<GitPanel {...defaultProps} />)
    await waitFor(() => expect(screen.getByTestId("git-panel")).toBeInTheDocument())
    expect(screen.queryByText("Save progress")).not.toBeInTheDocument()
    expect(screen.queryByText("Submit for review")).not.toBeInTheDocument()
    expect(screen.queryByText("Pull latest")).not.toBeInTheDocument()
  })

  it("offers 'new branch from here' (+ move on the latest) on right-click", async () => {
    render(<GitPanel {...defaultProps} />)
    await waitFor(() => expect(screen.getAllByTestId("git-panel-milestone").length).toBe(2))
    // latest milestone (index 0) → both create and create&move
    fireEvent.contextMenu(screen.getAllByTestId("git-panel-milestone")[0])
    await waitFor(() => expect(screen.getByTestId("git-panel-fork-menu")).toBeInTheDocument())
    expect(screen.getByTestId("git-panel-fork-here")).toBeInTheDocument()
    expect(screen.getByTestId("git-panel-fork-move")).toHaveTextContent(
      "Move the later saves to a new branch",
    )
  })

  it("an older milestone offers create-only (no move)", async () => {
    render(<GitPanel {...defaultProps} />)
    await waitFor(() => expect(screen.getAllByTestId("git-panel-milestone").length).toBe(2))
    fireEvent.contextMenu(screen.getAllByTestId("git-panel-milestone")[1]) // older
    await waitFor(() => expect(screen.getByTestId("git-panel-fork-menu")).toBeInTheDocument())
    expect(screen.queryByTestId("git-panel-fork-move")).not.toBeInTheDocument()
  })

  it("creates a branch from a chosen history point", async () => {
    mockCreateWorkingBranch.mockResolvedValue({
      working_branch: "spur", moved: false, switched: false, last_save_sha: null,
    })
    render(<GitPanel {...defaultProps} />)
    await waitFor(() => expect(screen.getAllByTestId("git-panel-milestone").length).toBe(2))
    fireEvent.contextMenu(screen.getAllByTestId("git-panel-milestone")[0])
    fireEvent.click(screen.getByTestId("git-panel-fork-here"))
    await waitFor(() => expect(screen.getByTestId("git-panel-fork-name")).toBeInTheDocument())
    fireEvent.change(screen.getByTestId("git-panel-fork-name"), { target: { value: "spur" } })
    fireEvent.click(screen.getByTestId("git-panel-fork-create"))
    await waitFor(() =>
      expect(mockCreateWorkingBranch).toHaveBeenCalledWith("spur", { at: "m1full", move: false, switch: false }),
    )
  })

  it("the row menu carries View and Start a branch beside the fork items on the current branch", async () => {
    render(<GitPanel {...defaultProps} />)
    await waitFor(() => expect(screen.getAllByTestId("git-panel-milestone").length).toBe(2))

    fireEvent.contextMenu(screen.getAllByTestId("git-panel-milestone")[0])
    await waitFor(() => expect(screen.getByTestId("git-panel-fork-menu")).toBeInTheDocument())
    expect(screen.getByTestId("git-panel-fork-here")).toHaveTextContent("stay on this branch")
    expect(screen.getByTestId("git-panel-menu-view")).toBeInTheDocument()
    expect(screen.queryByText("Move to this version")).not.toBeInTheDocument()

    // View side-by-side → opens the read-only comparison with the row's label
    // (version label preferred), then closes the menu.
    fireEvent.click(screen.getByTestId("git-panel-menu-view"))
    expect(useGitStore.getState().comparison).toEqual({ sha: "m1full", label: "1.0" })
    expect(screen.queryByTestId("git-panel-fork-menu")).not.toBeInTheDocument()

    // Start a branch from this version → the naming step for a branch opened there.
    fireEvent.contextMenu(screen.getAllByTestId("git-panel-milestone")[0])
    await waitFor(() => expect(screen.getByTestId("git-panel-fork-switch")).toBeInTheDocument())
    fireEvent.click(screen.getByTestId("git-panel-fork-switch"))
    expect(await screen.findByTestId("git-panel-fork-dialog")).toHaveTextContent(
      "Start a branch from this version",
    )
    expect(screen.queryByTestId("git-panel-fork-menu")).not.toBeInTheDocument()
  })

  it("right-clicking a row always preventDefaults (never falls through to the browser menu)", async () => {
    render(<GitPanel {...defaultProps} />)
    await waitFor(() => expect(screen.getAllByTestId("git-panel-milestone").length).toBe(2))
    // fireEvent returns false when the handler called preventDefault on the
    // cancelable contextmenu event — the app menu supplants the browser one.
    const notDefaulted = fireEvent.contextMenu(screen.getAllByTestId("git-panel-milestone")[0])
    expect(notDefaulted).toBe(false)
    await waitFor(() => expect(screen.getByTestId("git-panel-fork-menu")).toBeInTheDocument())
  })

  it("right-clicking an expanded save row opens the menu (view/start a branch, no move-work on a folded save)", async () => {
    mockGetMilestoneSaves.mockResolvedValue({
      saves: [{ sha: "s1", short_sha: "s1abc", message: "folded save", timestamp: now(), files: [] }],
    })
    render(<GitPanel {...defaultProps} />)
    await waitFor(() => expect(screen.getAllByTestId("git-panel-milestone").length).toBe(2))
    fireEvent.click(screen.getAllByTestId("git-panel-milestone")[0]) // expand m1
    await waitFor(() => expect(screen.getByTestId("git-panel-save")).toBeInTheDocument())

    // Expanded save rows now carry the context menu (previously no handler → a
    // browser-menu leak). A folded save can fork-from but not fork-&-move.
    const notDefaulted = fireEvent.contextMenu(screen.getByTestId("git-panel-save"))
    expect(notDefaulted).toBe(false)
    await waitFor(() => expect(screen.getByTestId("git-panel-fork-menu")).toBeInTheDocument())
    expect(screen.getByTestId("git-panel-fork-here")).toBeInTheDocument()
    expect(screen.queryByTestId("git-panel-fork-move")).not.toBeInTheDocument()
    expect(screen.getByTestId("git-panel-fork-switch")).toBeInTheDocument()
    expect(screen.getByTestId("git-panel-menu-view")).toBeInTheDocument()

    // View fires with the save's own message as the label.
    fireEvent.click(screen.getByTestId("git-panel-menu-view"))
    expect(useGitStore.getState().comparison).toEqual({ sha: "s1", label: "folded save" })
  })

  it("right-clicking a pending save row selects it (data-selected) while the menu opens", async () => {
    mockGetPendingSaves.mockResolvedValue({
      saves: [{ sha: "p1", short_sha: "p1abc", message: "pending save", timestamp: now(), files: [] }],
    })
    render(<GitPanel {...defaultProps} />)
    await waitFor(() => expect(screen.getByTestId("git-panel-pending-save")).toBeInTheDocument())
    const row = screen.getByTestId("git-panel-pending-save")
    expect(row).not.toHaveAttribute("data-selected")

    // Right-click both selects the save AND opens the fork menu.
    fireEvent.contextMenu(row)
    await waitFor(() => expect(screen.getByTestId("git-panel-fork-menu")).toBeInTheDocument())
    expect(screen.getByTestId("git-panel-pending-save")).toHaveAttribute("data-selected")
  })

  it("right-clicking an expanded save row selects it (data-selected) while the menu opens", async () => {
    mockGetMilestoneSaves.mockResolvedValue({
      saves: [{ sha: "s1", short_sha: "s1abc", message: "folded save", timestamp: now(), files: [] }],
    })
    render(<GitPanel {...defaultProps} />)
    await waitFor(() => expect(screen.getAllByTestId("git-panel-milestone").length).toBe(2))
    fireEvent.click(screen.getAllByTestId("git-panel-milestone")[0]) // expand m1
    await waitFor(() => expect(screen.getByTestId("git-panel-save")).toBeInTheDocument())
    expect(screen.getByTestId("git-panel-save")).not.toHaveAttribute("data-selected")

    fireEvent.contextMenu(screen.getByTestId("git-panel-save"))
    await waitFor(() => expect(screen.getByTestId("git-panel-fork-menu")).toBeInTheDocument())
    expect(screen.getByTestId("git-panel-save")).toHaveAttribute("data-selected")
  })

  it("right-clicking a milestone row shades it (data-menu-open) without selecting it, and clears on close", async () => {
    render(<GitPanel {...defaultProps} />)
    await waitFor(() => expect(screen.getAllByTestId("git-panel-milestone").length).toBe(2))
    const milestone = screen.getAllByTestId("git-panel-milestone")[0]
    expect(milestone).not.toHaveAttribute("data-menu-open")
    expect(milestone).not.toHaveAttribute("data-selected")

    // Right-click marks THIS row menu-open (keeps hover shading while the
    // backdrop steals the CSS :hover) but does NOT select it — milestone
    // selection is commit-driven, not right-click-driven.
    fireEvent.contextMenu(milestone)
    await waitFor(() => expect(screen.getByTestId("git-panel-fork-menu")).toBeInTheDocument())
    expect(screen.getAllByTestId("git-panel-milestone")[0]).toHaveAttribute("data-menu-open", "true")
    expect(screen.getAllByTestId("git-panel-milestone")[0]).not.toHaveAttribute("data-selected")
    // Only the right-clicked row is marked — the sibling milestone is not.
    expect(screen.getAllByTestId("git-panel-milestone")[1]).not.toHaveAttribute("data-menu-open")

    // Dismiss the menu via its backdrop → the shading attribute clears.
    const backdrop = document.querySelector(".fixed.inset-0.z-40") as HTMLElement
    fireEvent.click(backdrop)
    await waitFor(() => expect(screen.queryByTestId("git-panel-fork-menu")).not.toBeInTheDocument())
    expect(screen.getAllByTestId("git-panel-milestone")[0]).not.toHaveAttribute("data-menu-open")
  })

  it("while peeking, the row menu shows only view (fork, restore and start are current-branch only)", async () => {
    // Peek a spawned branch so the loaded rows belong to the peeked branch.
    mockGetMilestones.mockResolvedValue({
      working_branch: "pricing-dev",
      entries: [
        { sha: "b1full", short_sha: "b1abcd", message: "Spur milestone", timestamp: now(), version_label: null },
      ],
    })
    useGitStore.setState({ peekBranch: "pricing/nick/spur" })
    render(<GitPanel {...defaultProps} />)
    await waitFor(() => expect(screen.getByTestId("git-panel-peeking")).toBeInTheDocument())
    await waitFor(() => expect(screen.getAllByTestId("git-panel-milestone").length).toBe(1))

    // The menu still opens (preventDefault holds) but offers only view —
    // forking, restoring or starting a branch from another branch's history is
    // meaningless, so those items are gated out.
    const notDefaulted = fireEvent.contextMenu(screen.getAllByTestId("git-panel-milestone")[0])
    expect(notDefaulted).toBe(false)
    await waitFor(() => expect(screen.getByTestId("git-panel-fork-menu")).toBeInTheDocument())
    expect(screen.queryByTestId("git-panel-fork-here")).not.toBeInTheDocument()
    expect(screen.queryByTestId("git-panel-fork-move")).not.toBeInTheDocument()
    expect(screen.queryByTestId("git-panel-fork-switch")).not.toBeInTheDocument()
    expect(screen.getByTestId("git-panel-menu-view")).toBeInTheDocument()
    expect(screen.queryByTestId("git-panel-start-branch")).not.toBeInTheDocument()
  })

  it("right-clicking the menu backdrop dismisses it (no browser menu)", async () => {
    render(<GitPanel {...defaultProps} />)
    await waitFor(() => expect(screen.getAllByTestId("git-panel-milestone").length).toBe(2))
    fireEvent.contextMenu(screen.getAllByTestId("git-panel-milestone")[0])
    await waitFor(() => expect(screen.getByTestId("git-panel-fork-menu")).toBeInTheDocument())

    // The full-screen backdrop swallows a second right-click, closing the menu
    // rather than leaking the browser one.
    const backdrop = document.querySelector(".fixed.inset-0.z-40") as HTMLElement
    expect(backdrop).not.toBeNull()
    const notDefaulted = fireEvent.contextMenu(backdrop)
    expect(notDefaulted).toBe(false)
    await waitFor(() => expect(screen.queryByTestId("git-panel-fork-menu")).not.toBeInTheDocument())
  })

  it("a failed history read says so with Retry, never as an empty branch, and Retry reads it again", async () => {
    mockGetMilestones.mockRejectedValue(new Error("Request timed out"))
    render(<GitPanel {...defaultProps} />)

    const failure = await screen.findByTestId("git-panel-load-error")
    expect(failure).toHaveTextContent("Failed to load version history: Request timed out")
    expect(screen.queryByTestId("git-panel-empty")).not.toBeInTheDocument()
    expect(useToastStore.getState().toasts.map((t) => [t.type, t.text])).toContainEqual(
      ["error", "Failed to load version history: Request timed out"],
    )
    // Once the toast has faded the panel still says it.
    useToastStore.setState({ toasts: [] })
    expect(screen.getByTestId("git-panel-load-error")).toBeInTheDocument()

    mockGetMilestones.mockClear()
    mockGetMilestones.mockResolvedValue(milestones)
    fireEvent.click(within(failure).getByTestId("git-panel-load-retry"))
    await waitFor(() => expect(screen.getAllByTestId("git-panel-milestone")).toHaveLength(2))
    expect(mockGetMilestones).toHaveBeenCalledWith(50, "pricing-dev")
    expect(screen.queryByTestId("git-panel-load-error")).not.toBeInTheDocument()
  })

  // ── Graph rail ─────────────────────────────────────────────────────────

  it("renders the graph rail from the graph payload: dots, stubs, chips", async () => {
    mockGetGitGraph.mockResolvedValue(graphTwoBranch)
    mockGetPendingSaves.mockResolvedValue({
      saves: [{ sha: "p1", short_sha: "p1abc", message: "pending save", timestamp: now(), files: [] }],
    })
    render(<GitPanel {...defaultProps} />)
    await waitFor(() => expect(screen.getAllByTestId("git-graph-dot")).toHaveLength(3))

    const dots = screen.getAllByTestId("git-graph-dot")
    const milestoneDots = dots.filter((d) => d.getAttribute("data-kind") === "milestone")
    expect(milestoneDots).toHaveLength(2)
    // Both spine dots sit on the viewed lane with the order-derived colour.
    expect(milestoneDots[0]).toHaveAttribute("data-sha", "m1full")
    expect(milestoneDots[0]).toHaveAttribute("data-lane", "0")
    expect(milestoneDots[0]).toHaveAttribute("data-branch", "pricing-dev")
    expect(milestoneDots[0]).toHaveAttribute("data-color-index", "0")
    // The pending save renders as a hollow dot on the viewed lane.
    const pendingDot = dots.find((d) => d.getAttribute("data-kind") === "pending")
    expect(pendingDot).toHaveAttribute("data-sha", "p1")
    expect(pendingDot).toHaveAttribute("data-lane", "0")
    // The child forked at m2 departs as a spawn stub (no lane of its own) with
    // a peekable top chip.
    const chip = screen.getByTestId("git-graph-branch-chip")
    expect(chip).toHaveAttribute("data-branch", "pricing/nick/spur")
    const stub = screen.getByTestId("git-graph-spawn")
    expect(stub).toHaveAttribute("data-branch", "pricing/nick/spur")
    expect(stub).toHaveAttribute("data-slot", "0")
    const edgeKinds = screen.getAllByTestId("git-graph-edge").map((e) => e.getAttribute("data-edge-kind"))
    expect(edgeKinds).toContain("spawn")
    expect(edgeKinds).toContain("spine")
    expect(edgeKinds).not.toContain("fork") // the v1 departure lanes are gone
    expect(screen.getAllByTestId("git-graph-rail").length).toBeGreaterThan(0)
  })

  it("the magnifier toggles a fold-carrying milestone open and closed (data-expanded)", async () => {
    mockGetGitGraph.mockResolvedValue(graphTwoBranch)
    mockGetMilestoneSaves.mockResolvedValue({
      saves: [{ sha: "s2", short_sha: "s2abc", message: "folded save", timestamp: now(), files: [] }],
    })
    render(<GitPanel {...defaultProps} />)
    await waitFor(() => expect(screen.getByTestId("git-graph-magnifier")).toBeInTheDocument())
    // Only m1 qualifies: it folds saves (2 parents); m2 is zero-fold AND the
    // window-final row. Collapsed → zoom-in, no data-expanded.
    expect(screen.getAllByTestId("git-graph-magnifier")).toHaveLength(1)
    expect(screen.getByTestId("git-graph-magnifier")).toHaveAttribute("data-expands", "m1full")
    expect(screen.getByTestId("git-graph-magnifier")).not.toHaveAttribute("data-expanded")

    fireEvent.click(screen.getByTestId("git-graph-magnifier"))
    // The click expands (stopPropagation keeps the row button from toggling it
    // straight back) …
    await waitFor(() => expect(screen.getByTestId("git-panel-save")).toBeInTheDocument())
    expect(mockGetMilestoneSaves).toHaveBeenCalledWith("m1full")
    // … and the magnifier flips to the zoom-out (collapse) affordance.
    await waitFor(() =>
      expect(screen.getByTestId("git-graph-magnifier")).toHaveAttribute("data-expanded", "true"),
    )

    // Second click folds the saves back away.
    fireEvent.click(screen.getByTestId("git-graph-magnifier"))
    await waitFor(() => expect(screen.queryByTestId("git-panel-save")).not.toBeInTheDocument())
    expect(screen.getByTestId("git-graph-magnifier")).not.toHaveAttribute("data-expanded")
  })

  it("degrades to no rail when the graph fetch fails: list intact, no toast", async () => {
    mockGetGitGraph.mockRejectedValue(new Error("boom"))
    render(<GitPanel {...defaultProps} />)
    await waitFor(() => expect(screen.getAllByTestId("git-panel-milestone")).toHaveLength(2))
    expect(screen.queryAllByTestId("git-graph-rail")).toHaveLength(0)
    expect(screen.queryByTestId("git-graph-header")).not.toBeInTheDocument()
    expect(useToastStore.getState().toasts).toHaveLength(0)
  })

  it("right-clicking a milestone dot opens the commit menu: View fires the store action", async () => {
    mockGetGitGraph.mockResolvedValue(graphTwoBranch)
    render(<GitPanel {...defaultProps} />)
    await waitFor(() =>
      expect(
        screen.getAllByTestId("git-graph-dot").filter((d) => d.getAttribute("data-kind") === "milestone"),
      ).toHaveLength(2),
    )
    const dot = screen
      .getAllByTestId("git-graph-dot")
      .find((d) => d.getAttribute("data-sha") === "m1full")!

    fireEvent.contextMenu(dot)
    await waitFor(() => expect(screen.getByTestId("git-graph-dot-menu")).toBeInTheDocument())

    // View side-by-side → opens the read-only comparison with the row's label.
    fireEvent.click(screen.getByTestId("git-graph-dot-menu-view"))
    expect(useGitStore.getState().comparison).toEqual({ sha: "m1full", label: "1.0" })
    expect(screen.queryByTestId("git-graph-dot-menu")).not.toBeInTheDocument()
    // The context menu never toggled the row's expansion.
    expect(mockGetMilestoneSaves).not.toHaveBeenCalled()
  })

  it("the lane menu's Switch performs an in-app switch and records an undoable VC entry", async () => {
    // Peek the spur so its lane 0 line is a switchable (non-current) branch.
    useGitStore.setState({ peekBranch: "pricing/nick/spur" })
    mockGetGitGraph.mockResolvedValue(graphTwoBranch)
    mockGetMilestones.mockResolvedValue({
      working_branch: "pricing-dev",
      entries: [
        { sha: "b1full", short_sha: "b1abcd", message: "Spur milestone", timestamp: now(), version_label: null },
        { sha: "m2full", short_sha: "m2def", message: "Second milestone", timestamp: now(), version_label: null, is_root: true },
      ],
    })
    render(<GitPanel {...defaultProps} />)
    await waitFor(() => expect(screen.getAllByTestId("git-graph-rail").length).toBeGreaterThan(0))

    const spurEdge = screen
      .getAllByTestId("git-graph-edge")
      .find((e) => e.getAttribute("data-branch") === "pricing/nick/spur")!
    fireEvent.contextMenu(spurEdge)
    await waitFor(() => expect(screen.getByTestId("git-graph-lane-menu")).toBeInTheDocument())

    fireEvent.click(screen.getByTestId("git-graph-lane-menu-switch"))
    await waitFor(() => expect(mockSetWorkingBranch).toHaveBeenCalled())
    expect(mockSetWorkingBranch.mock.calls[0][0]).toBe("pricing/nick/spur")
    expect(mockSetWorkingBranch.mock.calls[0][1]).toBe(false)
    // No page reload: the switch lands in-app and records its inverse.
    await waitFor(() => expect(useGraphStore.getState().undoStack).toHaveLength(1))
    const entry = useGraphStore.getState().undoStack[0]
    expect(entry).toMatchObject({ kind: "vc", label: "switch to pricing/nick/spur" })
    // The panel returns to the (new) current branch's view.
    await waitFor(() => expect(useGitStore.getState().peekBranch).toBeNull())
  })

  it("a switch from the lane menu clears the branch manager's banner, as one from the manager does", async () => {
    mockGetWorkingBranches.mockResolvedValue({
      ...listed("pricing-dev"),
      branches: [
        ...listed("pricing-dev").branches,
        { ...listed("pricing-dev").branches[1], name: "pricing/nick/spur" },
      ],
    })
    mockDeleteBranch.mockRejectedValue(new Error("a file in the project is held open"))
    // Peek the spur so its lane 0 line is a switchable (non-current) branch.
    useGitStore.setState({ peekBranch: "pricing/nick/spur" })
    mockGetGitGraph.mockResolvedValue(graphTwoBranch)
    mockGetMilestones.mockResolvedValue({
      working_branch: "pricing-dev",
      entries: [
        { sha: "b1full", short_sha: "b1abcd", message: "Spur milestone", timestamp: now(), version_label: null },
        { sha: "m2full", short_sha: "m2def", message: "Second milestone", timestamp: now(), version_label: null, is_root: true },
      ],
    })
    render(<GitPanel {...defaultProps} />)
    await waitFor(() => expect(screen.getAllByTestId("git-graph-rail").length).toBeGreaterThan(0))
    await waitFor(() => expect(screen.getAllByTestId("branch-manager-delete")).toHaveLength(3))
    fireEvent.click(screen.getAllByTestId("branch-manager-delete")[1])
    fireEvent.click(screen.getByTestId("branch-manager-confirm-delete"))
    await waitFor(() => expect(screen.getByTestId("branch-manager-error")).toBeInTheDocument())

    const spurEdge = screen
      .getAllByTestId("git-graph-edge")
      .find((e) => e.getAttribute("data-branch") === "pricing/nick/spur")!
    fireEvent.contextMenu(spurEdge)
    fireEvent.click(await screen.findByTestId("git-graph-lane-menu-switch"))

    await waitFor(() => expect(mockSetWorkingBranch).toHaveBeenCalled())
    expect(screen.queryByTestId("branch-manager-error")).not.toBeInTheDocument()
  })

  it("guards a lane switch while the canvas is dirty", async () => {
    useGraphStore.setState({ dirty: true })
    useGitStore.setState({ peekBranch: "pricing/nick/spur" })
    mockGetGitGraph.mockResolvedValue(graphTwoBranch)
    mockGetMilestones.mockResolvedValue({
      working_branch: "pricing-dev",
      entries: [
        { sha: "b1full", short_sha: "b1abcd", message: "Spur milestone", timestamp: now(), version_label: null },
        { sha: "m2full", short_sha: "m2def", message: "Second milestone", timestamp: now(), version_label: null, is_root: true },
      ],
    })
    render(<GitPanel {...defaultProps} />)
    await waitFor(() => expect(screen.getAllByTestId("git-graph-rail").length).toBeGreaterThan(0))

    const spurEdge = screen
      .getAllByTestId("git-graph-edge")
      .find((e) => e.getAttribute("data-branch") === "pricing/nick/spur")!
    fireEvent.contextMenu(spurEdge)
    await waitFor(() => expect(screen.getByTestId("git-graph-lane-menu")).toBeInTheDocument())

    fireEvent.click(screen.getByTestId("git-graph-lane-menu-switch"))
    expect(mockSetWorkingBranch).not.toHaveBeenCalled()
    expect(screen.getByTestId("git-navigation-confirm")).toBeInTheDocument()

    fireEvent.click(screen.getByTestId("git-navigation-discard"))
    await waitFor(() => expect(mockSetWorkingBranch).toHaveBeenCalledWith("pricing/nick/spur", false))
  })

  it("drops the form's edits once a lane switch chosen over them succeeds", async () => {
    const reload = vi.fn(async () => {})
    useWorkbenchFormStore.setState({ reload })
    useWorkbenchStore.setState({ formDirty: true })
    useGitStore.setState({ peekBranch: "pricing/nick/spur" })
    mockGetGitGraph.mockResolvedValue(graphTwoBranch)
    mockGetMilestones.mockResolvedValue({
      working_branch: "pricing-dev",
      entries: [
        { sha: "b1full", short_sha: "b1abcd", message: "Spur milestone", timestamp: now(), version_label: null },
        { sha: "m2full", short_sha: "m2def", message: "Second milestone", timestamp: now(), version_label: null, is_root: true },
      ],
    })
    render(<GitPanel {...defaultProps} />)
    await waitFor(() => expect(screen.getAllByTestId("git-graph-rail").length).toBeGreaterThan(0))

    const spurEdge = screen
      .getAllByTestId("git-graph-edge")
      .find((e) => e.getAttribute("data-branch") === "pricing/nick/spur")!
    fireEvent.contextMenu(spurEdge)
    await waitFor(() => expect(screen.getByTestId("git-graph-lane-menu")).toBeInTheDocument())
    fireEvent.click(screen.getByTestId("git-graph-lane-menu-switch"))
    expect(screen.getByTestId("git-navigation-confirm")).toBeInTheDocument()
    expect(reload).not.toHaveBeenCalled()

    fireEvent.click(screen.getByTestId("git-navigation-discard"))
    await waitFor(() => expect(mockSetWorkingBranch).toHaveBeenCalledWith("pricing/nick/spur", false))
    await waitFor(() => expect(reload).toHaveBeenCalledTimes(1))
  })

  it("the lane menu disables Switch and View on the already-current, already-viewed lane", async () => {
    mockGetGitGraph.mockResolvedValue(graphSaveFork)
    render(<GitPanel {...defaultProps} />)
    await waitFor(() => expect(screen.getAllByTestId("git-graph-rail").length).toBeGreaterThan(0))

    // Viewing the working branch: its own lane line still opens the menu, but
    // both actions are no-ops there and must be disabled.
    const laneEdge = screen
      .getAllByTestId("git-graph-edge")
      .find((e) => e.getAttribute("data-branch") === "pricing-dev")!
    fireEvent.contextMenu(laneEdge)
    await waitFor(() => expect(screen.getByTestId("git-graph-lane-menu")).toBeInTheDocument())
    expect(screen.getByTestId("git-graph-lane-menu")).toHaveTextContent("pricing-dev")
    expect(screen.getByTestId("git-graph-lane-menu-switch")).toBeDisabled()
    expect(screen.getByTestId("git-graph-lane-menu-view")).toBeDisabled()
  })

  it("derives in-row spawn chips from graph topology (twin-a)", async () => {
    mockGetGitGraph.mockResolvedValue(graphTwoBranch)
    mockGetWorkingBranches.mockResolvedValue({ current: "pricing-dev", deleted: [], remote_branches: [], remotes: [], branches: [] })
    render(<GitPanel {...defaultProps} />)
    await waitFor(() => expect(screen.getByTestId("git-panel-fork-link")).toBeInTheDocument())
    const chip = screen.getByTestId("git-panel-fork-link")
    expect(chip).toHaveTextContent("spur")
    // The chip anchors on the fork-point milestone row (m2).
    const rows = screen.getAllByTestId("git-panel-milestone")
    expect(within(rows[1]).getByTestId("git-panel-fork-link")).toBe(chip)

    fireEvent.click(chip)
    await waitFor(() => expect(screen.getByTestId("git-panel-peeking")).toBeInTheDocument())
    expect(screen.getByTestId("git-panel-peeking")).toHaveTextContent("pricing/nick/spur")
  })

  it("moves the spawn chip from the credit milestone onto the source save row when expanded", async () => {
    mockGetGitGraph.mockResolvedValue(graphSaveFork)
    mockGetMilestoneSaves.mockResolvedValue({
      saves: [{ sha: "s2", short_sha: "s2abc", message: "spawned here", timestamp: now(), files: [] }],
    })
    render(<GitPanel {...defaultProps} />)
    await waitFor(() => expect(screen.getByTestId("git-panel-fork-link")).toBeInTheDocument())
    // Collapsed: the credit milestone (m1, which folds s2) wears the chip.
    const milestoneRows = screen.getAllByTestId("git-panel-milestone")
    expect(within(milestoneRows[0]).getByTestId("git-panel-fork-link")).toHaveTextContent("spur")

    fireEvent.click(milestoneRows[0]) // expand m1
    await waitFor(() => expect(screen.getByTestId("git-panel-save")).toBeInTheDocument())

    // Expanded: the chip sits on the source save row, not the milestone.
    await waitFor(() =>
      expect(within(screen.getByTestId("git-panel-save")).getByTestId("git-panel-fork-link")).toBeInTheDocument(),
    )
    expect(
      within(screen.getAllByTestId("git-panel-milestone")[0]).queryByTestId("git-panel-fork-link"),
    ).not.toBeInTheDocument()
  })

  it("clicking a top branch chip peeks that branch (A-15)", async () => {
    mockGetGitGraph.mockResolvedValue(graphTwoBranch)
    render(<GitPanel {...defaultProps} />)
    await waitFor(() => expect(screen.getByTestId("git-graph-branch-chip")).toBeInTheDocument())

    fireEvent.click(screen.getByTestId("git-graph-branch-chip"))

    await waitFor(() => expect(screen.getByTestId("git-panel-peeking")).toBeInTheDocument())
    expect(screen.getByTestId("git-panel-peeking")).toHaveTextContent("pricing/nick/spur")
  })

  it("drops the rail during a peek's in-flight window instead of mislabelling old rows", async () => {
    mockGetGitGraph.mockResolvedValue(graphTwoBranch)
    render(<GitPanel {...defaultProps} />)
    await waitFor(() => expect(screen.getAllByTestId("git-graph-rail").length).toBeGreaterThan(0))

    // pricing-dev's rows are on screen before the peek.
    expect(screen.getByText("First milestone")).toBeInTheDocument()

    // Peek the spur, holding its milestones fetch open: the previous branch's
    // rows are cleared immediately (they no longer describe the viewed branch),
    // so the panel shows its loading state and the rail renders nothing in the
    // in-flight window rather than mislabelling the stale rows.
    let resolveMilestones!: (value: unknown) => void
    mockGetMilestones.mockImplementation(
      () => new Promise((resolve) => { resolveMilestones = resolve }),
    )
    fireEvent.click(screen.getByTestId("git-graph-branch-chip"))
    await waitFor(() =>
      expect(mockGetMilestones).toHaveBeenCalledWith(50, "pricing/nick/spur"),
    )
    // The old rows vanish at once — no lingering pricing-dev history under the
    // spur's peek banner.
    await waitFor(() => expect(screen.queryByText("First milestone")).not.toBeInTheDocument())
    expect(screen.queryAllByTestId("git-panel-milestone")).toHaveLength(0)
    expect(screen.queryAllByTestId("git-graph-rail")).toHaveLength(0)

    resolveMilestones({
      working_branch: "pricing-dev",
      entries: [
        { sha: "b1full", short_sha: "b1abcd", message: "Spur milestone", timestamp: now(), version_label: null },
        { sha: "m2full", short_sha: "m2def", message: "Second milestone", timestamp: now(), version_label: null, is_root: true },
      ],
    })
    // The landed rows are the spur's — the rail comes back.
    await waitFor(() => expect(screen.getAllByTestId("git-graph-rail").length).toBeGreaterThan(0))
  })

  // ── Rail mode: row behaviours with the graph present ────────────────────
  // The rail restructures the row DOM (rail cell as first flex child, padding
  // moved onto the content side); re-run the highest-value list behaviours
  // under a real topology to pin that the affordances still fire.
  describe("with the graph rail present", () => {
    beforeEach(() => {
      mockGetGitGraph.mockResolvedValue(graphTwoBranch)
    })

    it("opens the fork menu on right-click", async () => {
      render(<GitPanel {...defaultProps} />)
      await waitFor(() => expect(screen.getAllByTestId("git-graph-rail").length).toBeGreaterThan(0))
      fireEvent.contextMenu(screen.getAllByTestId("git-panel-milestone")[0])
      await waitFor(() => expect(screen.getByTestId("git-panel-fork-menu")).toBeInTheDocument())
      expect(screen.getByTestId("git-panel-fork-here")).toBeInTheDocument()
      expect(screen.getByTestId("git-panel-fork-move")).toBeInTheDocument()
    })

    it("Eye and Start a branch affordances fire on a milestone row", async () => {
      render(<GitPanel {...defaultProps} />)
      await waitFor(() => expect(screen.getAllByTestId("git-graph-rail").length).toBeGreaterThan(0))
      fireEvent.click(screen.getAllByTestId("git-panel-view")[0])
      expect(useGitStore.getState().comparison).toEqual({ sha: "m1full", label: "1.0" })
      fireEvent.click(screen.getAllByTestId("git-panel-start-branch")[0])
      expect(await screen.findByTestId("git-panel-fork-dialog")).toHaveTextContent(
        "Start a branch from this version",
      )
    })

    it("row click toggles a milestone's expansion", async () => {
      mockGetMilestoneSaves.mockResolvedValue({
        saves: [{ sha: "s2", short_sha: "s2abc", message: "folded save", timestamp: now(), files: [] }],
      })
      render(<GitPanel {...defaultProps} />)
      await waitFor(() => expect(screen.getAllByTestId("git-graph-rail").length).toBeGreaterThan(0))
      const first = screen.getAllByTestId("git-panel-milestone")[0]
      fireEvent.click(first)
      await waitFor(() => expect(screen.getByTestId("git-panel-save")).toBeInTheDocument())
      fireEvent.click(first)
      await waitFor(() => expect(screen.queryByTestId("git-panel-save")).not.toBeInTheDocument())
    })

    it("selects a pending-save row on click", async () => {
      mockGetPendingSaves.mockResolvedValue({
        saves: [
          { sha: "p1", short_sha: "p1abc", message: "pending", timestamp: now(), files: [] },
          { sha: "p2", short_sha: "p2abc", message: "older pending", timestamp: now(), files: [] },
        ],
      })
      render(<GitPanel {...defaultProps} />)
      await waitFor(() => expect(screen.getAllByTestId("git-panel-pending-save")).toHaveLength(2))
      expect(screen.getAllByTestId("git-panel-pending-save")[1]).not.toHaveAttribute("data-selected")
      fireEvent.click(screen.getAllByTestId("git-panel-pending-save")[1])
      expect(screen.getAllByTestId("git-panel-pending-save")[1]).toHaveAttribute("data-selected")
    })
  })
})
