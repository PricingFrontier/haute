import { describe, it, expect, vi, beforeEach, afterEach } from "vitest"
import { render, screen, fireEvent, cleanup, waitFor, act } from "@testing-library/react"
// The manager with a host that holds its error banner's text, as the Git panel does.
import BranchManager from "../../test-utils/HostedBranchManager"
import useDocumentStatusStore from "../../stores/useDocumentStatusStore"
import useGitStore from "../../stores/useGitStore"
import useGraphStore from "../../stores/useGraphStore"
import useQuestionStore from "../../stores/useQuestionStore"
import useToastStore from "../../stores/useToastStore"
import useWorkbenchFormStore from "../../stores/useWorkbenchFormStore"
import useWorkbenchStore from "../../stores/useWorkbenchStore"
import { makeGitWorkingBranch, makeNode } from "../../test-utils/factories"

const mockGetWorkingBranches = vi.fn()
const mockSetWorkingBranch = vi.fn()
const mockCreateWorkingBranch = vi.fn()
const mockArchive = vi.fn()
const mockDelete = vi.fn()
const mockRestore = vi.fn()
const mockUndelete = vi.fn()
const mockGetWorkingBranch = vi.fn()
const mockGetPrefs = vi.fn()
const mockSetPrefs = vi.fn()
const mockGetGitRemotes = vi.fn()

vi.mock("../../api/client", () => ({
  getWorkingBranches: (...a: unknown[]) => mockGetWorkingBranches(...a),
  setWorkingBranch: (...a: unknown[]) => mockSetWorkingBranch(...a),
  createWorkingBranch: (...a: unknown[]) => mockCreateWorkingBranch(...a),
  gitArchiveBranch: (...a: unknown[]) => mockArchive(...a),
  gitDeleteBranch: (...a: unknown[]) => mockDelete(...a),
  restoreBranch: (...a: unknown[]) => mockRestore(...a),
  undeleteBranch: (...a: unknown[]) => mockUndelete(...a),
  getWorkingBranch: (...a: unknown[]) => mockGetWorkingBranch(...a),
  getGitPrefs: (...a: unknown[]) => mockGetPrefs(...a),
  setGitPrefs: (...a: unknown[]) => mockSetPrefs(...a),
  getGitRemotes: (...a: unknown[]) => mockGetGitRemotes(...a),
}))

const branch = (over: Partial<Record<string, unknown>> = {}) => ({
  name: "x",
  is_current: false,
  is_archived: false,
  has_unmerged_saves: false,
  has_uncommitted_changes: false,
  tip: "a".repeat(40),
  ledger_tip: "b".repeat(40),
  is_checked_out: false,
  ...over,
})

// What a delete's confirmation names back: the branch as the listing showed it.
const seenAs = (over: Partial<Record<string, unknown>> = {}) => {
  const b = branch(over)
  return { tip: b.tip, ledger_tip: b.ledger_tip, is_current: b.is_current, is_checked_out: b.is_checked_out }
}

const listing = {
  current: "demo",
  deleted: [],
  remote_branches: [],
  remotes: [],
  branches: [
    branch({ name: "demo", is_current: true }),
    branch({ name: "experiment", has_unmerged_saves: true }),
    branch({ name: "archive/old", is_archived: true }),
  ],
}

describe("BranchManager", () => {
  beforeEach(() => {
    vi.clearAllMocks()
    useGitStore.setState({
      status: null,
      loading: false,
      statusError: null,
      branches: [],
      branchesLoaded: false,
      branchesLoading: false,
      branchesError: null,
      modal: null,
      pendingAction: null,
      peekBranch: null,
      historyNonce: 0,
      commitNonce: 0,
    })
    // In-app branch ops record undoable VC entries on the graph store.
    useGraphStore.setState({ undoStack: [], redoStack: [], vcBusy: false, dirty: false })
    useWorkbenchStore.setState({ formDirty: false })
    mockGetWorkingBranches.mockResolvedValue(listing)
    mockSetWorkingBranch.mockResolvedValue({})
    mockCreateWorkingBranch.mockResolvedValue({ working_branch: "x", moved: false, switched: false, last_save_sha: null })
    mockArchive.mockResolvedValue({ archived_as: "archive/x" })
    mockDelete.mockResolvedValue({ status: "deleted", branch: "x", trash_id: "x@20261027T131400Z" })
    mockRestore.mockResolvedValue({ restored_as: "old" })
    mockGetWorkingBranch.mockResolvedValue({ working_branch: "demo", state: "ready" })
    mockGetPrefs.mockResolvedValue({ skip_switch_confirm: false })
    mockSetPrefs.mockResolvedValue({ skip_switch_confirm: true })
    mockGetGitRemotes.mockResolvedValue({ remotes: [{ name: "origin" }], working_branch: "demo" })
  })
  afterEach(cleanup)

  it("lists the current branch (marked) + others + archived", async () => {
    render(<BranchManager />)
    await waitFor(() => expect(screen.getByTestId("branch-manager-current")).toBeInTheDocument())
    expect(screen.getByText("demo")).toBeInTheDocument()
    expect(screen.getByText("experiment")).toBeInTheDocument()
    expect(screen.getByTestId("branch-manager-archived")).toHaveTextContent("archive/old")
  })

  it("lists a pair a crash split above the branches, with its Repair", async () => {
    useGitStore.setState({
      status: makeGitWorkingBranch({
        working_branch: "demo",
        state: "ready",
        broken_pairs: [{ kind: "half-archived", ledger: "old-save", working: "archive/old" }],
      }),
    })
    render(<BranchManager />)
    await waitFor(() => expect(screen.getByTestId("branch-manager-current")).toBeInTheDocument())

    expect(screen.getByTestId("git-broken-pair")).toHaveTextContent(
      "Archiving 'archive/old' stopped part way: its saves were not archived with it.",
    )
    expect(screen.getByTestId("git-broken-pair-repair")).toHaveTextContent("Repair")
  })

  it("offers Archive on the current branch too (save-and-archive)", async () => {
    render(<BranchManager />)
    await waitFor(() => expect(screen.getByTestId("branch-manager-current")).toBeInTheDocument())
    // current (demo) + non-current (experiment); archived has no archive button
    expect(screen.getAllByTestId("branch-manager-archive")).toHaveLength(2)
  })

  it("peeks a branch on name click without switching", async () => {
    const onPeek = vi.fn()
    render(<BranchManager onPeek={onPeek} />)
    await waitFor(() => expect(screen.getByText("experiment")).toBeInTheDocument())
    fireEvent.click(screen.getByText("experiment"))
    expect(onPeek).toHaveBeenCalledWith("experiment")
    expect(mockSetWorkingBranch).not.toHaveBeenCalled() // peek ≠ switch
  })

  it("creates a parallel branch (no move) at the latest milestone", async () => {
    render(<BranchManager />)
    await waitFor(() => expect(screen.getByTestId("branch-manager-create-input")).toBeInTheDocument())
    fireEvent.change(screen.getByTestId("branch-manager-create-input"), { target: { value: "new-line" } })
    fireEvent.click(screen.getByTestId("branch-manager-create"))
    await waitFor(() => expect(mockCreateWorkingBranch).toHaveBeenCalledWith("new-line", { move: false }))
  })

  it("creates & moves via the dropdown after confirming", async () => {
    render(<BranchManager />)
    await waitFor(() => expect(screen.getByTestId("branch-manager-create-input")).toBeInTheDocument())
    fireEvent.change(screen.getByTestId("branch-manager-create-input"), { target: { value: "moved" } })
    fireEvent.click(screen.getByTestId("branch-manager-create-menu"))
    fireEvent.click(screen.getByTestId("branch-manager-create-move"))
    await waitFor(() => expect(screen.getByTestId("branch-manager-confirm-move")).toBeInTheDocument())
    fireEvent.click(screen.getByTestId("branch-manager-confirm-move-go"))
    await waitFor(() => expect(mockCreateWorkingBranch).toHaveBeenCalledWith("moved", { move: true }))
  })

  it("creates a branch where a remote's default branch is now, via the dropdown", async () => {
    mockCreateWorkingBranch.mockResolvedValue({ working_branch: "next-change", moved: false, switched: true, last_save_sha: "c".repeat(40) })
    render(<BranchManager />)
    await waitFor(() => expect(screen.getByTestId("branch-manager-create-input")).toBeInTheDocument())
    fireEvent.change(screen.getByTestId("branch-manager-create-input"), { target: { value: "next-change" } })
    fireEvent.click(screen.getByTestId("branch-manager-create-menu"))
    const fromOrigin = await screen.findByTestId("branch-manager-create-from-origin")
    expect(fromOrigin).toHaveTextContent("Create from origin's default branch")
    fireEvent.click(fromOrigin)
    await waitFor(() => expect(mockCreateWorkingBranch).toHaveBeenCalledWith("next-change", { fromRemote: "origin" }))
  })

  it("keeps every unsaved edit when one was made while the branch was read from the remote", async () => {
    // A page reload would lose the edit, and is a no-op in jsdom: replace it to see it.
    const pageReload = vi.fn()
    Object.defineProperty(window, "location", { configurable: true, value: { ...window.location, reload: pageReload } })
    const reload = vi.fn(async () => {})
    useWorkbenchFormStore.setState({ reload })
    useGraphStore.getState().loadGraphSnapshot({ nodes: [makeNode("step", "ratingStep")], edges: [], preamble: "", submodels: {} })
    let created: (value: unknown) => void = () => {}
    mockCreateWorkingBranch.mockReturnValueOnce(new Promise((resolve) => (created = resolve)))
    render(<BranchManager />)
    await waitFor(() => expect(screen.getByTestId("branch-manager-create-input")).toBeInTheDocument())
    fireEvent.change(screen.getByTestId("branch-manager-create-input"), { target: { value: "next-change" } })
    fireEvent.click(screen.getByTestId("branch-manager-create-menu"))
    fireEvent.click(await screen.findByTestId("branch-manager-create-from-origin"))
    await waitFor(() => expect(mockCreateWorkingBranch).toHaveBeenCalledWith("next-change", { fromRemote: "origin" }))

    useGraphStore.getState().setNodes((nodes) => nodes.map((node) => ({ ...node, data: { ...node.data, label: "Default 1.5" } })))
    await act(async () => created({ working_branch: "next-change", moved: false, switched: true, last_save_sha: "c".repeat(40) }))

    await waitFor(() => expect(mockGetWorkingBranch).toHaveBeenCalled())
    expect(pageReload).not.toHaveBeenCalled()
    expect(useGraphStore.getState().nodes[0].data.label).toBe("Default 1.5")
    expect(useGraphStore.getState().dirty).toBe(true)
    expect(reload).not.toHaveBeenCalled()
  })

  it("asks about unsaved edits before it starts a branch from a remote, and drops the ones chosen over", async () => {
    const pageReload = vi.fn()
    Object.defineProperty(window, "location", { configurable: true, value: { ...window.location, reload: pageReload } })
    useGraphStore.setState({ dirty: true })
    const resyncs = useDocumentStatusStore.getState().resyncRequests
    mockCreateWorkingBranch.mockResolvedValue({ working_branch: "next-change", moved: false, switched: true, last_save_sha: "c".repeat(40) })
    render(<BranchManager />)
    await waitFor(() => expect(screen.getByTestId("branch-manager-create-input")).toBeInTheDocument())
    fireEvent.change(screen.getByTestId("branch-manager-create-input"), { target: { value: "next-change" } })
    fireEvent.click(screen.getByTestId("branch-manager-create-menu"))
    fireEvent.click(await screen.findByTestId("branch-manager-create-from-origin"))
    expect(mockCreateWorkingBranch).not.toHaveBeenCalled()
    fireEvent.click(await screen.findByTestId("git-navigation-discard"))
    await waitFor(() => expect(mockCreateWorkingBranch).toHaveBeenCalledWith("next-change", { fromRemote: "origin" }))
    await waitFor(() => expect(useDocumentStatusStore.getState().resyncRequests).toBe(resyncs + 1))
    expect(useGraphStore.getState().dirty).toBe(false)
    expect(pageReload).not.toHaveBeenCalled()
  })

  it("offers no remote to start from when the remotes cannot be read", async () => {
    mockGetGitRemotes.mockRejectedValue(new Error("offline"))
    render(<BranchManager />)
    await waitFor(() => expect(screen.getByTestId("branch-manager-create-input")).toBeInTheDocument())
    fireEvent.change(screen.getByTestId("branch-manager-create-input"), { target: { value: "next-change" } })
    fireEvent.click(screen.getByTestId("branch-manager-create-menu"))
    await waitFor(() => expect(mockGetGitRemotes).toHaveBeenCalled())
    expect(screen.getByTestId("branch-manager-create-move")).toBeInTheDocument()
    expect(screen.queryByTestId("branch-manager-create-from-origin")).toBeNull()
  })

  it("switches only after the confirm dialog", async () => {
    render(<BranchManager />)
    await waitFor(() => expect(screen.getByTestId("branch-manager-switch")).toBeInTheDocument())
    fireEvent.click(screen.getByTestId("branch-manager-switch"))
    await waitFor(() => expect(screen.getByTestId("branch-manager-confirm-switch")).toBeInTheDocument())
    expect(mockSetWorkingBranch).not.toHaveBeenCalled() // not yet
    fireEvent.click(screen.getByTestId("branch-manager-confirm-switch-go"))
    await waitFor(() => expect(mockSetWorkingBranch).toHaveBeenCalledWith("experiment", false))
  })

  it("guards a dirty switch after the ordinary confirmation until it is discarded", async () => {
    useGraphStore.setState({ dirty: true })
    render(<BranchManager />)
    await waitFor(() => expect(screen.getByTestId("branch-manager-switch")).toBeInTheDocument())
    fireEvent.click(screen.getByTestId("branch-manager-switch"))
    fireEvent.click(await screen.findByTestId("branch-manager-confirm-switch-go"))
    expect(await screen.findByTestId("git-navigation-confirm")).toBeInTheDocument()
    fireEvent.click(screen.getByTestId("git-navigation-cancel"))
    expect(mockSetWorkingBranch).not.toHaveBeenCalled()

    fireEvent.click(screen.getByTestId("branch-manager-switch"))
    fireEvent.click(await screen.findByTestId("branch-manager-confirm-switch-go"))
    fireEvent.click(await screen.findByTestId("git-navigation-discard"))
    await waitFor(() => expect(mockSetWorkingBranch).toHaveBeenCalledWith("experiment", false))
  })

  it("only continues a dirty switch after onSave succeeds", async () => {
    useGraphStore.setState({ dirty: true })
    const onSave = vi.fn().mockResolvedValueOnce(false).mockResolvedValueOnce(true)
    render(<BranchManager onSave={onSave} />)
    await waitFor(() => expect(screen.getByTestId("branch-manager-switch")).toBeInTheDocument())
    fireEvent.click(screen.getByTestId("branch-manager-switch"))
    fireEvent.click(await screen.findByTestId("branch-manager-confirm-switch-go"))
    fireEvent.click(await screen.findByTestId("git-navigation-save"))
    await waitFor(() => expect(onSave).toHaveBeenCalledOnce())
    expect(mockSetWorkingBranch).not.toHaveBeenCalled()
    fireEvent.click(screen.getByTestId("git-navigation-save"))
    await waitFor(() => expect(mockSetWorkingBranch).toHaveBeenCalledWith("experiment", false))
  })

  it("guards a switch while the workbench's form has unsaved edits, as it guards the canvas", async () => {
    useWorkbenchStore.setState({ formDirty: true })
    render(<BranchManager />)
    await waitFor(() => expect(screen.getByTestId("branch-manager-switch")).toBeInTheDocument())
    fireEvent.click(screen.getByTestId("branch-manager-switch"))
    fireEvent.click(await screen.findByTestId("branch-manager-confirm-switch-go"))
    expect(await screen.findByTestId("git-navigation-confirm")).toBeInTheDocument()
    expect(mockSetWorkingBranch).not.toHaveBeenCalled()
  })

  it("drops the form's edits once a switch chosen over them succeeds, and keeps them when it fails", async () => {
    const reload = vi.fn(async () => {})
    useWorkbenchFormStore.setState({ reload })
    useWorkbenchStore.setState({ formDirty: true })
    mockSetWorkingBranch.mockRejectedValueOnce(new Error("no such branch"))
    render(<BranchManager />)
    await waitFor(() => expect(screen.getByTestId("branch-manager-switch")).toBeInTheDocument())

    fireEvent.click(screen.getByTestId("branch-manager-switch"))
    fireEvent.click(await screen.findByTestId("branch-manager-confirm-switch-go"))
    fireEvent.click(await screen.findByTestId("git-navigation-discard"))
    await waitFor(() => expect(mockSetWorkingBranch).toHaveBeenCalledTimes(1))
    await waitFor(() => expect(screen.getAllByText(/Could not switch/).length).toBeGreaterThan(0))
    expect(reload).not.toHaveBeenCalled()

    fireEvent.click(screen.getByTestId("branch-manager-switch"))
    fireEvent.click(await screen.findByTestId("branch-manager-confirm-switch-go"))
    fireEvent.click(await screen.findByTestId("git-navigation-discard"))
    await waitFor(() => expect(reload).toHaveBeenCalledTimes(1))
  })

  it("keeps every unsaved edit when one was made while the switch ran", async () => {
    const reload = vi.fn(async () => {})
    useWorkbenchFormStore.setState({ reload })
    useWorkbenchStore.setState({ formDirty: true })
    useGraphStore.getState().loadGraphSnapshot({ nodes: [makeNode("step", "ratingStep")], edges: [], preamble: "", submodels: {} })
    useGraphStore.getState().setNodes((nodes) => nodes.map((node) => ({ ...node, data: { ...node.data, label: "Default 1.2" } })))
    let switched: (value: unknown) => void = () => {}
    mockSetWorkingBranch.mockReturnValueOnce(new Promise((resolve) => (switched = resolve)))
    render(<BranchManager />)
    await waitFor(() => expect(screen.getByTestId("branch-manager-switch")).toBeInTheDocument())
    fireEvent.click(screen.getByTestId("branch-manager-switch"))
    fireEvent.click(await screen.findByTestId("branch-manager-confirm-switch-go"))
    fireEvent.click(await screen.findByTestId("git-navigation-discard"))
    await waitFor(() => expect(mockSetWorkingBranch).toHaveBeenCalledWith("experiment", false))

    useGraphStore.getState().setNodes((nodes) => nodes.map((node) => ({ ...node, data: { ...node.data, label: "Default 1.5" } })))
    await act(async () => switched({ working_branch: "experiment" }))

    expect(useGraphStore.getState().nodes[0].data.label).toBe("Default 1.5")
    expect(useGraphStore.getState().dirty).toBe(true)
    expect(reload).not.toHaveBeenCalled()
  })

  it("drops the canvas's edits and asks for the document once a switch chosen over them succeeds, and keeps them when it fails", async () => {
    useGraphStore.setState({ dirty: true })
    const resyncs = useDocumentStatusStore.getState().resyncRequests
    mockSetWorkingBranch.mockRejectedValueOnce(new Error("no such branch"))
    render(<BranchManager />)
    await waitFor(() => expect(screen.getByTestId("branch-manager-switch")).toBeInTheDocument())

    fireEvent.click(screen.getByTestId("branch-manager-switch"))
    fireEvent.click(await screen.findByTestId("branch-manager-confirm-switch-go"))
    fireEvent.click(await screen.findByTestId("git-navigation-discard"))
    await waitFor(() => expect(screen.getAllByText(/Could not switch/).length).toBeGreaterThan(0))
    expect(useGraphStore.getState().dirty).toBe(true)
    expect(useDocumentStatusStore.getState().resyncRequests).toBe(resyncs)

    fireEvent.click(screen.getByTestId("branch-manager-switch"))
    fireEvent.click(await screen.findByTestId("branch-manager-confirm-switch-go"))
    fireEvent.click(await screen.findByTestId("git-navigation-discard"))
    await waitFor(() => expect(useGraphStore.getState().dirty).toBe(false))
    expect(useDocumentStatusStore.getState().resyncRequests).toBe(resyncs + 1)
  })

  it("does not let the skip-switch-confirm preference bypass the dirty guard", async () => {
    mockGetPrefs.mockResolvedValue({ skip_switch_confirm: true })
    useGraphStore.setState({ dirty: true })
    render(<BranchManager />)
    await waitFor(() => expect(mockGetPrefs).toHaveBeenCalledOnce())
    fireEvent.click(await screen.findByTestId("branch-manager-switch"))
    expect(await screen.findByTestId("git-navigation-confirm")).toBeInTheDocument()
    expect(screen.queryByTestId("branch-manager-confirm-switch")).not.toBeInTheDocument()
    expect(mockSetWorkingBranch).not.toHaveBeenCalled()
  })

  it("guards dirty Create & Move before calling the create API", async () => {
    useGraphStore.setState({ dirty: true })
    render(<BranchManager />)
    await waitFor(() => expect(screen.getByTestId("branch-manager-create-input")).toBeInTheDocument())
    fireEvent.change(screen.getByTestId("branch-manager-create-input"), { target: { value: "moved" } })
    fireEvent.click(screen.getByTestId("branch-manager-create-menu"))
    fireEvent.click(screen.getByTestId("branch-manager-create-move"))
    fireEvent.click(await screen.findByTestId("branch-manager-confirm-move-go"))
    expect(await screen.findByTestId("git-navigation-confirm")).toBeInTheDocument()
    expect(mockCreateWorkingBranch).not.toHaveBeenCalled()
    fireEvent.click(screen.getByTestId("git-navigation-discard"))
    await waitFor(() => expect(mockCreateWorkingBranch).toHaveBeenCalledWith("moved", { move: true }))
  })

  it("persists 'don't ask again' on switch", async () => {
    render(<BranchManager />)
    await waitFor(() => expect(screen.getByTestId("branch-manager-switch")).toBeInTheDocument())
    fireEvent.click(screen.getByTestId("branch-manager-switch"))
    await waitFor(() => expect(screen.getByTestId("branch-manager-dont-ask")).toBeInTheDocument())
    fireEvent.click(screen.getByTestId("branch-manager-dont-ask"))
    fireEvent.click(screen.getByTestId("branch-manager-confirm-switch-go"))
    await waitFor(() => expect(mockSetPrefs).toHaveBeenCalledWith({ skip_switch_confirm: true }))
  })

  it("reports a \"don't ask again\" it could not save, and still switches", async () => {
    mockSetPrefs.mockRejectedValue(new Error("the preferences file is read-only"))
    render(<BranchManager />)
    await waitFor(() => expect(screen.getByTestId("branch-manager-switch")).toBeInTheDocument())
    fireEvent.click(screen.getByTestId("branch-manager-switch"))
    fireEvent.click(await screen.findByTestId("branch-manager-dont-ask"))
    fireEvent.click(screen.getByTestId("branch-manager-confirm-switch-go"))

    await waitFor(() => expect(mockSetWorkingBranch).toHaveBeenCalledWith("experiment", false))
    await waitFor(() =>
      expect(useToastStore.getState().toasts.map((t) => [t.type, t.text])).toContainEqual([
        "error",
        "Couldn't save \"Don't ask again\" on this machine: the preferences file is read-only",
      ]),
    )
  })

  it("switches in-app: no page reload, and records an undoable VC entry", async () => {
    // window.location.reload is a no-op in jsdom; replace it so we can assert
    // the switch flow does NOT take the reload branch any more.
    const reloadSpy = vi.fn()
    Object.defineProperty(window, "location", {
      configurable: true,
      value: { ...window.location, reload: reloadSpy },
    })
    render(<BranchManager />)
    await waitFor(() => expect(screen.getByTestId("branch-manager-switch")).toBeInTheDocument())
    fireEvent.click(screen.getByTestId("branch-manager-switch"))
    await waitFor(() => expect(screen.getByTestId("branch-manager-confirm-switch")).toBeInTheDocument())
    fireEvent.click(screen.getByTestId("branch-manager-confirm-switch-go"))
    await waitFor(() => expect(mockSetWorkingBranch).toHaveBeenCalledWith("experiment", false))

    // The completed switch is an undoable history entry (feedback round 2)…
    await waitFor(() => expect(useGraphStore.getState().undoStack).toHaveLength(1))
    expect(useGraphStore.getState().undoStack[0]).toMatchObject({
      kind: "vc",
      label: "switch to experiment",
    })
    // …and the branch list re-fetches in place instead of reloading the app.
    await waitFor(() => expect(mockGetWorkingBranches.mock.calls.length).toBeGreaterThan(1))
    expect(reloadSpy).not.toHaveBeenCalled()
  })

  it("archives a non-current branch directly", async () => {
    render(<BranchManager />)
    await waitFor(() => expect(screen.getAllByTestId("branch-manager-archive").length).toBe(2))
    // archive order: demo(current)[0], experiment[1]
    fireEvent.click(screen.getAllByTestId("branch-manager-archive")[1])
    await waitFor(() => expect(mockArchive).toHaveBeenCalledWith("experiment"))
  })

  it("asks to record or put back the files an archive of the current branch is refused over", async () => {
    const files = ["rating/files/data/rates.csv"]
    const message = "rating/files/data/rates.csv has changed on disk outside Haute since the last save."
    const refusal = Object.assign(new Error(message), {
      rawDetail: { error_code: "unrecorded_files", message, files, token: "t1" },
    })
    mockArchive.mockRejectedValueOnce(refusal).mockResolvedValueOnce({ archived_as: "archive/demo" })
    mockGetWorkingBranches.mockResolvedValue({
      current: "demo",
      deleted: [],
      remote_branches: [],
      remotes: [],
      branches: [branch({ name: "demo", is_current: true, has_uncommitted_changes: true })],
    })
    render(<BranchManager />)
    await waitFor(() => expect(screen.getByTestId("branch-manager-archive")).toBeInTheDocument())
    fireEvent.click(screen.getByTestId("branch-manager-archive"))

    await waitFor(() => expect(useQuestionStore.getState().question?.list).toEqual(files))
    act(() => useQuestionStore.getState().answer({ choice: "other", reason: "" }))

    await waitFor(() => expect(mockArchive).toHaveBeenCalledTimes(2))
    expect(mockArchive.mock.calls[1]).toEqual(["demo", { settle: { choice: "record", files, token: "t1" } }])
  })

  it("deletes an unmerged branch with confirm=true, saying it and its saves can be restored", async () => {
    render(<BranchManager />)
    await waitFor(() => expect(screen.getAllByTestId("branch-manager-delete").length).toBeGreaterThan(1))
    // delete order: current(demo)[0], experiment[1]
    fireEvent.click(screen.getAllByTestId("branch-manager-delete")[1])
    const dialog = await screen.findByTestId("branch-manager-confirm")
    expect(dialog).toHaveTextContent(
      "Delete experiment? It goes to Deleted, with its saves not yet in a milestone, and can be restored from there.",
    )
    expect(dialog).not.toHaveTextContent(/permanently|lost/i)
    fireEvent.click(screen.getByTestId("branch-manager-confirm-delete"))
    await waitFor(() => expect(mockDelete).toHaveBeenCalledWith("experiment", seenAs(), true))
  })

  it.each([
    [
      "a branch with nothing unsaved",
      branch({ name: "demo", is_current: true }),
      "Delete demo? It goes to Deleted and can be restored from there. You'll be returned to the branch chooser.",
    ],
    [
      "the current branch with changes since its last save",
      branch({ name: "demo", is_current: true, has_uncommitted_changes: true }),
      "Delete demo? It goes to Deleted and can be restored from there. The project's changes since the last save are lost. You'll be returned to the branch chooser.",
    ],
  ])("the delete dialog for %s says what can be restored and what is lost", async (_name, current, said) => {
    mockGetWorkingBranches.mockResolvedValue({ current: "demo", deleted: [], remote_branches: [], remotes: [], branches: [current] })
    render(<BranchManager />)
    fireEvent.click(await screen.findByTestId("branch-manager-delete"))
    expect(await screen.findByTestId("branch-manager-confirm")).toHaveTextContent(said)
  })

  it("lists deleted branches collapsed and restores one from the trash", async () => {
    mockGetWorkingBranches.mockResolvedValue({
      ...listing,
      deleted: [
        { id: "gone@20261027T131400Z", branch: "gone", deleted_at: "2026-10-27T13:14:00+00:00", was_archived: false },
      ],
      remote_branches: [],
      remotes: [],
    })
    mockUndelete.mockResolvedValue({ status: "restored", branch: "gone" })
    render(<BranchManager />)
    await waitFor(() => expect(screen.getByTestId("branch-manager-deleted")).toHaveTextContent("Deleted (1)"))
    expect(screen.queryByTestId("branch-manager-deleted-row")).not.toBeInTheDocument()

    fireEvent.click(screen.getByTestId("branch-manager-deleted-toggle"))
    expect(screen.getByTestId("branch-manager-deleted-row")).toHaveTextContent("gone")
    fireEvent.click(screen.getByTestId("branch-manager-undelete"))

    await waitFor(() => expect(mockUndelete).toHaveBeenCalledWith("gone@20261027T131400Z", null))
    expect(screen.queryByTestId("branch-manager-restore-as-input")).not.toBeInTheDocument()
  })

  it("asks for another name when a branch has the deleted one's name again", async () => {
    mockGetWorkingBranches.mockResolvedValue({
      ...listing,
      deleted: [
        { id: "experiment@20261027T131400Z", branch: "experiment", deleted_at: null, was_archived: false },
      ],
      remote_branches: [],
      remotes: [],
    })
    mockUndelete.mockResolvedValue({ status: "restored", branch: "experiment-old" })
    render(<BranchManager />)
    await waitFor(() => expect(screen.getByTestId("branch-manager-deleted")).toBeInTheDocument())
    fireEvent.click(screen.getByTestId("branch-manager-deleted-toggle"))
    fireEvent.click(screen.getByTestId("branch-manager-undelete"))

    expect(mockUndelete).not.toHaveBeenCalled()
    const input = screen.getByTestId("branch-manager-restore-as-input")
    expect(input).toHaveValue("experiment-restored")
    fireEvent.change(input, { target: { value: "experiment-old" } })
    fireEvent.click(screen.getByTestId("branch-manager-restore-as-go"))

    await waitFor(() =>
      expect(mockUndelete).toHaveBeenCalledWith("experiment@20261027T131400Z", "experiment-old"),
    )
  })

  it("opens the name box when the server finds the name taken by a hidden ref", async () => {
    mockGetWorkingBranches.mockResolvedValue({
      ...listing,
      deleted: [{ id: "gone@20261027T131400Z", branch: "gone", deleted_at: null, was_archived: false }],
      remote_branches: [],
      remotes: [],
    })
    mockUndelete.mockRejectedValue(
      new Error("A branch named 'gone-save' already exists. Restore it under another name."),
    )
    render(<BranchManager />)
    await waitFor(() => expect(screen.getByTestId("branch-manager-deleted")).toBeInTheDocument())
    fireEvent.click(screen.getByTestId("branch-manager-deleted-toggle"))
    fireEvent.click(screen.getByTestId("branch-manager-undelete"))

    await waitFor(() => expect(screen.getByTestId("branch-manager-restore-as-input")).toHaveValue("gone-restored"))
    expect(screen.getByTestId("branch-manager-error")).toHaveTextContent("Restore it under another name")
  })

  it("a delete refused because the branch moved closes its confirmation and lists the branch again", async () => {
    const moved = "'experiment' changed since you chose to delete it: the project is on it now. Look again, then retry."
    mockDelete.mockRejectedValue(new Error(moved))
    render(<BranchManager />)
    await waitFor(() => expect(screen.getAllByTestId("branch-manager-delete").length).toBeGreaterThan(1))
    fireEvent.click(screen.getAllByTestId("branch-manager-delete")[1])
    const listedBefore = mockGetWorkingBranches.mock.calls.length
    fireEvent.click(screen.getByTestId("branch-manager-confirm-delete"))

    await waitFor(() => expect(screen.getByTestId("branch-manager-error")).toHaveTextContent(moved))
    expect(screen.queryByTestId("branch-manager-confirm")).not.toBeInTheDocument()
    await waitFor(() => expect(mockGetWorkingBranches.mock.calls.length).toBeGreaterThan(listedBefore))
    expect(useGraphStore.getState().undoStack).toHaveLength(0)
  })

  it("records the delete's trash entry for undo", async () => {
    mockDelete.mockResolvedValue({ status: "deleted", branch: "experiment", trash_id: "experiment@20261027T131400Z" })
    render(<BranchManager />)
    await waitFor(() => expect(screen.getAllByTestId("branch-manager-delete").length).toBeGreaterThan(1))
    fireEvent.click(screen.getAllByTestId("branch-manager-delete")[1])
    fireEvent.click(screen.getByTestId("branch-manager-confirm-delete"))
    await waitFor(() => expect(useGraphStore.getState().undoStack).toHaveLength(1))

    await act(async () => {
      await useGraphStore.getState().undo()
    })
    expect(mockUndelete).toHaveBeenCalledWith("experiment@20261027T131400Z")
  })

  it("restores an archived branch", async () => {
    render(<BranchManager />)
    await waitFor(() => expect(screen.getByTestId("branch-manager-restore")).toBeInTheDocument())
    fireEvent.click(screen.getByTestId("branch-manager-restore"))
    await waitFor(() => expect(mockRestore).toHaveBeenCalledWith("archive/old"))
  })

  it("shows both uncommitted and unsaved indicators on the current branch", async () => {
    mockGetWorkingBranches.mockResolvedValue({
      current: "demo",
      deleted: [],
      remote_branches: [],
      remotes: [],
      branches: [branch({ name: "demo", is_current: true, has_uncommitted_changes: true, has_unmerged_saves: true })],
    })
    render(<BranchManager />)
    await waitFor(() => expect(screen.getByTestId("branch-manager-uncommitted")).toBeInTheDocument())
    expect(screen.getByTestId("branch-manager-unsaved")).toBeInTheDocument()
  })

  it("clears stale branch badges after a milestone commit", async () => {
    mockGetWorkingBranches
      .mockResolvedValueOnce({
        current: "demo",
        deleted: [],
        remote_branches: [],
        remotes: [],
        branches: [branch({
          name: "demo",
          is_current: true,
          has_uncommitted_changes: true,
          has_unmerged_saves: true,
        })],
      })
      .mockResolvedValue({
        current: "demo",
        deleted: [],
        remote_branches: [],
        remotes: [],
        branches: [branch({ name: "demo", is_current: true })],
      })

    render(<BranchManager />)
    await waitFor(() => expect(screen.getByTestId("branch-manager-unsaved")).toBeInTheDocument())

    useGitStore.getState().notifyMilestoneCommitted()

    await waitFor(() => {
      expect(screen.queryByTestId("branch-manager-uncommitted")).not.toBeInTheDocument()
      expect(screen.queryByTestId("branch-manager-unsaved")).not.toBeInTheDocument()
    })
  })

  it("does not let an older branch refresh restore stale badges", async () => {
    let resolveInitial!: (value: typeof listing) => void
    const initial = new Promise<typeof listing>((resolve) => { resolveInitial = resolve })
    mockGetWorkingBranches
      .mockReturnValueOnce(initial)
      .mockResolvedValue({
        current: "demo",
        deleted: [],
        remote_branches: [],
        remotes: [],
        branches: [branch({ name: "demo", is_current: true })],
      })

    render(<BranchManager />)
    await waitFor(() => expect(mockGetWorkingBranches).toHaveBeenCalledOnce())
    useGitStore.getState().notifyHistoryChanged()
    expect(mockGetWorkingBranches).toHaveBeenCalledOnce()

    await act(async () => {
      resolveInitial({
        current: "demo",
        deleted: [],
        remote_branches: [],
        remotes: [],
        branches: [branch({
          name: "demo",
          is_current: true,
          has_uncommitted_changes: true,
          has_unmerged_saves: true,
        })],
      })
      await initial
    })

    await waitFor(() => expect(mockGetWorkingBranches).toHaveBeenCalledTimes(2))
    await waitFor(() => expect(screen.getByTestId("branch-manager-current")).toBeInTheDocument())
    expect(screen.queryByTestId("branch-manager-uncommitted")).not.toBeInTheDocument()
    expect(screen.queryByTestId("branch-manager-unsaved")).not.toBeInTheDocument()
  })

  it("keeps delete enabled even with uncommitted changes (always deletable)", async () => {
    mockGetWorkingBranches.mockResolvedValue({
      current: "demo",
      deleted: [],
      remote_branches: [],
      remotes: [],
      branches: [branch({ name: "demo", is_current: true, has_uncommitted_changes: true })],
    })
    render(<BranchManager />)
    await waitFor(() => expect(screen.getByTestId("branch-manager-uncommitted")).toBeInTheDocument())
    expect(screen.getByTestId("branch-manager-delete")).not.toBeDisabled()
  })

  it("shows a persistent error banner when an action fails", async () => {
    mockArchive.mockRejectedValue(new Error("can't archive: unsaved changes"))
    render(<BranchManager />)
    await waitFor(() => expect(screen.getAllByTestId("branch-manager-archive").length).toBe(2))
    fireEvent.click(screen.getAllByTestId("branch-manager-archive")[1]) // experiment
    await waitFor(() => expect(screen.getByTestId("branch-manager-error")).toHaveTextContent("unsaved changes"))
    expect(screen.getByTestId("branch-manager-error")).toBeInTheDocument()
    // A held file can leave the clone interrupted: the toolbar status is read again.
    await waitFor(() => expect(mockGetWorkingBranch).toHaveBeenCalled())
  })

  // ── Row context menu ─────────────────────────────────────────────────────
  // Right-click on a branch row: the row's actions as a menu, routing through
  // the SAME handlers as the row buttons (dialogs included).
  describe("row context menu", () => {
    let reloadSpy: ReturnType<typeof vi.fn>

    beforeEach(() => {
      reloadSpy = vi.fn()
      Object.defineProperty(window, "location", {
        configurable: true,
        value: { ...window.location, reload: reloadSpy },
      })
    })

    // Row order: current (demo, boxed) first, then others, then archived.
    const openMenuOn = async (rowIndex: number) => {
      await waitFor(() => expect(screen.getAllByTestId("branch-manager-branch")).toHaveLength(3))
      fireEvent.contextMenu(screen.getAllByTestId("branch-manager-branch")[rowIndex])
      await waitFor(() => expect(screen.getByTestId("branch-manager-row-menu")).toBeInTheDocument())
    }

    it("opens on right-click with the live row's actions (no Restore)", async () => {
      render(<BranchManager />)
      await openMenuOn(1) // experiment
      expect(screen.getByTestId("branch-manager-row-menu")).toHaveTextContent("experiment")
      expect(screen.getByTestId("branch-manager-row-menu-select")).toBeInTheDocument()
      expect(screen.getByTestId("branch-manager-row-menu-switch")).toBeInTheDocument()
      expect(screen.getByTestId("branch-manager-row-menu-archive")).toBeInTheDocument()
      expect(screen.getByTestId("branch-manager-row-menu-delete")).toBeInTheDocument()
      expect(screen.queryByTestId("branch-manager-row-menu-restore")).not.toBeInTheDocument()
    })

    it("hides Switch on the current branch's own row", async () => {
      render(<BranchManager />)
      await openMenuOn(0) // demo (current)
      expect(screen.queryByTestId("branch-manager-row-menu-switch")).not.toBeInTheDocument()
      expect(screen.getByTestId("branch-manager-row-menu-archive")).toBeInTheDocument()
    })

    it("Select peeks the branch's history without switching", async () => {
      const onPeek = vi.fn()
      render(<BranchManager onPeek={onPeek} />)
      await openMenuOn(1)
      fireEvent.click(screen.getByTestId("branch-manager-row-menu-select"))
      expect(onPeek).toHaveBeenCalledWith("experiment")
      expect(mockSetWorkingBranch).not.toHaveBeenCalled()
      expect(screen.queryByTestId("branch-manager-row-menu")).not.toBeInTheDocument()
    })

    it("Switch routes through the confirm flow and never reloads the page", async () => {
      render(<BranchManager />)
      await openMenuOn(1)
      fireEvent.click(screen.getByTestId("branch-manager-row-menu-switch"))
      // Same gate as the row button: nothing happens until the confirm.
      await waitFor(() => expect(screen.getByTestId("branch-manager-confirm-switch")).toBeInTheDocument())
      expect(mockSetWorkingBranch).not.toHaveBeenCalled()
      fireEvent.click(screen.getByTestId("branch-manager-confirm-switch-go"))
      await waitFor(() => expect(mockSetWorkingBranch).toHaveBeenCalledWith("experiment", false))
      await waitFor(() => expect(useGraphStore.getState().undoStack).toHaveLength(1))
      expect(useGraphStore.getState().undoStack[0]).toMatchObject({
        kind: "vc",
        label: "switch to experiment",
      })
      expect(reloadSpy).not.toHaveBeenCalled()
    })

    it("Archive routes to the archive flow and records the undo entry", async () => {
      render(<BranchManager />)
      await openMenuOn(1)
      fireEvent.click(screen.getByTestId("branch-manager-row-menu-archive"))
      await waitFor(() => expect(mockArchive).toHaveBeenCalledWith("experiment"))
      await waitFor(() => expect(useGraphStore.getState().undoStack).toHaveLength(1))
      expect(useGraphStore.getState().undoStack[0]).toMatchObject({
        kind: "vc",
        label: "archive experiment",
      })
      expect(reloadSpy).not.toHaveBeenCalled()
    })

    it("Restore replaces Archive/Switch on an archived row and routes to restore", async () => {
      render(<BranchManager />)
      await openMenuOn(2) // archive/old
      expect(screen.queryByTestId("branch-manager-row-menu-switch")).not.toBeInTheDocument()
      expect(screen.queryByTestId("branch-manager-row-menu-archive")).not.toBeInTheDocument()
      fireEvent.click(screen.getByTestId("branch-manager-row-menu-restore"))
      await waitFor(() => expect(mockRestore).toHaveBeenCalledWith("archive/old"))
      await waitFor(() => expect(useGraphStore.getState().undoStack).toHaveLength(1))
      expect(useGraphStore.getState().undoStack[0]).toMatchObject({
        kind: "vc",
        label: "restore old",
      })
    })

    it("Delete routes through the same confirm dialog as the row button", async () => {
      render(<BranchManager />)
      await openMenuOn(1)
      fireEvent.click(screen.getByTestId("branch-manager-row-menu-delete"))
      await waitFor(() => expect(screen.getByTestId("branch-manager-confirm")).toBeInTheDocument())
      expect(mockDelete).not.toHaveBeenCalled()
      fireEvent.click(screen.getByTestId("branch-manager-confirm-delete"))
      await waitFor(() => expect(mockDelete).toHaveBeenCalledWith("experiment", seenAs(), true))
      await waitFor(() => expect(useGraphStore.getState().undoStack).toHaveLength(1))
      expect(useGraphStore.getState().undoStack[0]).toMatchObject({
        kind: "vc",
        label: "delete experiment",
      })
      expect(reloadSpy).not.toHaveBeenCalled()
    })

    it("dismisses on backdrop click without acting", async () => {
      render(<BranchManager />)
      await openMenuOn(1)
      fireEvent.click(screen.getByTestId("branch-manager-row-menu").previousSibling as Element)
      await waitFor(() =>
        expect(screen.queryByTestId("branch-manager-row-menu")).not.toBeInTheDocument(),
      )
      expect(mockSetWorkingBranch).not.toHaveBeenCalled()
      expect(mockArchive).not.toHaveBeenCalled()
      expect(mockDelete).not.toHaveBeenCalled()
    })
  })
})

describe("BranchManager reload-on-state-change navigation", () => {
  let reloadSpy: ReturnType<typeof vi.fn>

  beforeEach(() => {
    vi.clearAllMocks()
    useGitStore.setState({ status: null, loading: false, modal: null, pendingAction: null, peekBranch: null })
    useGraphStore.setState({ dirty: false })
    mockGetWorkingBranches.mockResolvedValue({
      current: "demo",
      deleted: [],
      remote_branches: [],
      remotes: [],
      branches: [branch({ name: "demo", is_current: true })],
    })
    mockSetWorkingBranch.mockResolvedValue({})
    mockCreateWorkingBranch.mockResolvedValue({ working_branch: "x", moved: false, switched: false, last_save_sha: null })
    mockArchive.mockResolvedValue({ archived_as: "archive/x" })
    mockDelete.mockResolvedValue({ status: "deleted", branch: "x", trash_id: "x@20261027T131400Z" })
    mockRestore.mockResolvedValue({ restored_as: "old" })
    mockGetWorkingBranch.mockResolvedValue({ working_branch: "demo", state: "ready" })
    mockGetPrefs.mockResolvedValue({ skip_switch_confirm: false })
    mockSetPrefs.mockResolvedValue({ skip_switch_confirm: true })

    // window.location.reload is a no-op in jsdom; replace it so we can assert
    // the component took the reload branch.
    reloadSpy = vi.fn()
    Object.defineProperty(window, "location", {
      configurable: true,
      value: { ...window.location, reload: reloadSpy },
    })
  })
  afterEach(cleanup)

  it("reloads the app when a parallel create reports switched=true", async () => {
    mockCreateWorkingBranch.mockResolvedValue({
      working_branch: "spinoff",
      moved: false,
      switched: true,
      last_save_sha: null,
    })
    render(<BranchManager />)
    await waitFor(() => expect(screen.getByTestId("branch-manager-create-input")).toBeInTheDocument())
    fireEvent.change(screen.getByTestId("branch-manager-create-input"), { target: { value: "spinoff" } })
    fireEvent.click(screen.getByTestId("branch-manager-create"))
    await waitFor(() => expect(mockCreateWorkingBranch).toHaveBeenCalledWith("spinoff", { move: false }))
    await waitFor(() => expect(reloadSpy).toHaveBeenCalled())
  })

  it("does not reload when create reports switched=false", async () => {
    mockCreateWorkingBranch.mockResolvedValue({
      working_branch: "parallel",
      moved: false,
      switched: false,
      last_save_sha: null,
    })
    render(<BranchManager />)
    await waitFor(() => expect(screen.getByTestId("branch-manager-create-input")).toBeInTheDocument())
    fireEvent.change(screen.getByTestId("branch-manager-create-input"), { target: { value: "parallel" } })
    fireEvent.click(screen.getByTestId("branch-manager-create"))
    await waitFor(() => expect(mockCreateWorkingBranch).toHaveBeenCalledWith("parallel", { move: false }))
    // refresh runs again on completion (no reload path).
    await waitFor(() => expect(mockGetWorkingBranches.mock.calls.length).toBeGreaterThan(1))
    expect(reloadSpy).not.toHaveBeenCalled()
  })

  it("reloads after deleting the current branch (is_current)", async () => {
    render(<BranchManager />)
    await waitFor(() => expect(screen.getByTestId("branch-manager-delete")).toBeInTheDocument())
    fireEvent.click(screen.getByTestId("branch-manager-delete")) // current branch row
    await waitFor(() =>
      expect(screen.getByTestId("branch-manager-confirm")).toHaveTextContent("branch chooser"),
    )
    fireEvent.click(screen.getByTestId("branch-manager-confirm-delete"))
    await waitFor(() => expect(mockDelete).toHaveBeenCalledWith("demo", seenAs({ is_current: true }), true))
    await waitFor(() => expect(reloadSpy).toHaveBeenCalled())
  })

  it("guards dirty canvas work before deleting the current branch", async () => {
    useGraphStore.setState({ dirty: true })
    render(<BranchManager />)
    await waitFor(() => expect(screen.getByTestId("branch-manager-delete")).toBeInTheDocument())
    fireEvent.click(screen.getByTestId("branch-manager-delete"))
    fireEvent.click(await screen.findByTestId("branch-manager-confirm-delete"))

    expect(await screen.findByTestId("git-navigation-confirm")).toBeInTheDocument()
    expect(mockDelete).not.toHaveBeenCalled()

    fireEvent.click(screen.getByTestId("git-navigation-discard"))
    await waitFor(() => expect(mockDelete).toHaveBeenCalledWith("demo", seenAs({ is_current: true }), true))
    await waitFor(() => expect(reloadSpy).toHaveBeenCalled())
  })

  it("reloads after archiving the current (clean) branch", async () => {
    render(<BranchManager />)
    await waitFor(() => expect(screen.getByTestId("branch-manager-archive")).toBeInTheDocument())
    fireEvent.click(screen.getByTestId("branch-manager-archive")) // current branch, clean
    await waitFor(() => expect(mockArchive).toHaveBeenCalledWith("demo"))
    await waitFor(() => expect(reloadSpy).toHaveBeenCalled())
  })

  it("guards dirty canvas work before archiving the current branch", async () => {
    useGraphStore.setState({ dirty: true })
    render(<BranchManager />)
    fireEvent.click(await screen.findByTestId("branch-manager-archive"))

    expect(await screen.findByTestId("git-navigation-confirm")).toBeInTheDocument()
    expect(mockArchive).not.toHaveBeenCalled()

    fireEvent.click(screen.getByTestId("git-navigation-discard"))
    await waitFor(() => expect(mockArchive).toHaveBeenCalledWith("demo"))
    await waitFor(() => expect(reloadSpy).toHaveBeenCalled())
  })
})
