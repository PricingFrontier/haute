import { describe, it, expect, vi, beforeEach, afterEach } from "vitest"
import { render, screen, fireEvent, cleanup, waitFor, within } from "@testing-library/react"
import BringInDialog from "../BringInDialog"
import useGraphStore from "../../stores/useGraphStore"
import useToastStore from "../../stores/useToastStore"
import useWorkbenchStore from "../../stores/useWorkbenchStore"

const mockCheck = vi.fn()
const mockBringIn = vi.fn()

vi.mock("../../api/client", () => ({
  checkBringIn: (...a: unknown[]) => mockCheck(...a),
  bringIn: (...a: unknown[]) => mockBringIn(...a),
}))

const side = (over: Record<string, unknown> = {}) => ({
  state: "changed", code: null, settings: null, text: null, inputs: [], too_large: false, files: [], ...over,
})
const nodeConflict = {
  id: "node:main.py:priced",
  kind: "node",
  module_file: "main.py",
  node: "priced",
  label: "priced",
  yours: side({ code: "rate=1.1", settings: "{}", inputs: ["other_rows"] }),
  theirs: side({ code: "rate=1.2", settings: "{}", inputs: ["quotes"] }),
}
const fileConflict = {
  id: "file:utility/rates.py",
  kind: "file",
  module_file: null,
  node: null,
  label: "utility/rates.py",
  yours: side({ files: [{ path: "utility/rates.py", state: "changed", text: "BASE = 1.1\n", binary: false, too_large: false }] }),
  theirs: side({ files: [{ path: "utility/rates.py", state: "changed", text: null, binary: true, too_large: false }] }),
}
const check = (over: Record<string, unknown> = {}) => ({
  remote: "origin",
  default_branch: "main",
  working_branch: "mine",
  default_sha: "x".repeat(40),
  working_sha: "w".repeat(40),
  up_to_date: false,
  incoming: [{ sha: "x".repeat(40), short_sha: "xxxxxxx", subject: "Merge pull request #7", author: "Alice", timestamp: new Date().toISOString() }],
  incoming_more: 0,
  conflicts: [],
  pipelines_merged: false,
  unloadable: null,
  ...over,
})
const refusal = (message: string, detail: Record<string, unknown> | null = null) =>
  Object.assign(new Error(message), detail === null ? {} : { rawDetail: { message, ...detail } })

function open(props: Partial<React.ComponentProps<typeof BringInDialog>> = {}) {
  const handlers = {
    onPendingSaves: vi.fn(),
    onBroughtIn: vi.fn(),
    onClose: vi.fn(),
    ...props,
  }
  render(<BringInDialog remote="origin" defaultLabel="main" {...handlers} />)
  return handlers
}

describe("BringInDialog", () => {
  beforeEach(() => {
    vi.clearAllMocks()
    useGraphStore.setState({ dirty: false })
    useWorkbenchStore.setState({ formDirty: false })
    useToastStore.setState({ toasts: [] })
    mockBringIn.mockResolvedValue({ sha: "m".repeat(40), short_sha: "mmmmmmm", working_branch: "mine", default_branch: "main", labels_added: [] })
  })
  afterEach(cleanup)

  it("checks as it opens and lists what comes in", async () => {
    mockCheck.mockResolvedValue(check())
    open()
    expect(screen.getByTestId("bring-in-checking")).toHaveTextContent("Checking origin…")
    await waitFor(() => expect(screen.getByTestId("bring-in-incoming-commit")).toHaveTextContent("Merge pull request #7"))
    expect(mockCheck).toHaveBeenCalledWith("origin")
    expect(screen.getByTestId("bring-in-go")).toBeEnabled()
  })

  it("says when the branch already has the latest default", async () => {
    mockCheck.mockResolvedValue(check({ up_to_date: true, incoming: [] }))
    open()
    await waitFor(() => expect(screen.getByTestId("bring-in-up-to-date")).toHaveTextContent("mine has the latest main."))
    expect(screen.queryByTestId("bring-in-go")).toBeNull()
  })

  it("says a refusal", async () => {
    mockCheck.mockRejectedValue(refusal("'origin' has changes to 'mine' that this project does not have. Catch up first."))
    open()
    await waitFor(() => expect(screen.getByTestId("bring-in-refusal")).toHaveTextContent("Catch up first."))
  })

  it("hands saves since the last milestone to the milestone dialog", async () => {
    mockCheck.mockRejectedValue(refusal("Commit your saves as a milestone before bringing in main.", { error_code: "pending_saves" }))
    const handlers = open()
    await waitFor(() => expect(handlers.onPendingSaves).toHaveBeenCalledOnce())
  })

  it("groups conflicts, shows both versions, and brings in once every one has a choice", async () => {
    mockCheck.mockResolvedValue(check({ conflicts: [nodeConflict, fileConflict], pipelines_merged: true }))
    const handlers = open()
    const groups = await screen.findAllByTestId("bring-in-group")
    expect(groups.map((g) => g.firstChild?.textContent)).toEqual(["main.py", "Files"])
    fireEvent.click(within(groups[0]).getByTestId("bring-in-conflict-toggle"))
    const sides = within(groups[0]).getAllByTestId("bring-in-side")
    expect(sides[0]).toHaveTextContent("rate=1.1")
    expect(sides[1]).toHaveTextContent("rate=1.2")
    expect(within(sides[0]).getByTestId("bring-in-side-inputs")).toHaveTextContent("other_rows")
    expect(within(sides[1]).getByTestId("bring-in-side-inputs")).toHaveTextContent("quotes")
    fireEvent.click(within(groups[1]).getByTestId("bring-in-conflict-toggle"))
    expect(within(groups[1]).getAllByTestId("bring-in-side")[1]).toHaveTextContent("not text")

    expect(screen.getByTestId("bring-in-go")).toBeDisabled()
    fireEvent.click(within(groups[0]).getByTestId("bring-in-theirs"))
    expect(screen.getByTestId("bring-in-go")).toBeDisabled()
    fireEvent.click(within(groups[1]).getByTestId("bring-in-yours"))
    fireEvent.click(screen.getByTestId("bring-in-go"))
    await waitFor(() => expect(mockBringIn).toHaveBeenCalledWith("origin", {
      working_branch: "mine",
      default_branch: "main",
      default_sha: "x".repeat(40),
      working_sha: "w".repeat(40),
      choices: [{ id: nodeConflict.id, take: "theirs" }, { id: fileConflict.id, take: "yours" }],
      whole_pipelines: null,
    }))
    await waitFor(() => expect(handlers.onBroughtIn).toHaveBeenCalled())
    expect(handlers.onClose).toHaveBeenCalled()
    expect(useToastStore.getState().toasts.map((t) => t.text)).toContain("Brought in the latest main")
  })

  it("the whole choice settles every pipeline conflict, and is required when the merge would not load", async () => {
    mockCheck.mockResolvedValue(check({ pipelines_merged: true, unloadable: { path: "main.py", message: "Node names must be unique: rates, Rates" } }))
    open()
    await waitFor(() => expect(screen.getByTestId("bring-in-unloadable")).toHaveTextContent("main.py: Node names must be unique"))
    expect(screen.getByTestId("bring-in-go")).toBeDisabled()
    fireEvent.click(screen.getByTestId("bring-in-whole-yours"))
    fireEvent.click(screen.getByTestId("bring-in-go"))
    await waitFor(() => expect(mockBringIn).toHaveBeenCalledWith("origin", expect.objectContaining({ choices: [], whole_pipelines: "yours" })))
  })

  it("asks about unsaved edits before it brings in", async () => {
    mockCheck.mockResolvedValue(check())
    useGraphStore.setState({ dirty: true })
    open({ onSave: vi.fn().mockResolvedValue(true) })
    await waitFor(() => expect(screen.getByTestId("bring-in-go")).toBeEnabled())
    fireEvent.click(screen.getByTestId("bring-in-go"))
    expect(screen.getByText("You have unsaved changes. Save them before bringing in main?")).toBeInTheDocument()
    expect(mockBringIn).not.toHaveBeenCalled()
    fireEvent.click(screen.getByRole("button", { name: "Discard" }))
    await waitFor(() => expect(mockBringIn).toHaveBeenCalled())
  })

  it("hands a Bring in refused over a save just made to the milestone dialog", async () => {
    // Save first records the canvas's edits as a save: the milestone comes first.
    mockCheck.mockResolvedValue(check())
    mockBringIn.mockRejectedValue(refusal("Commit your saves as a milestone before bringing in main.", { error_code: "pending_saves" }))
    useGraphStore.setState({ dirty: true })
    const handlers = open({ onSave: vi.fn().mockResolvedValue(true) })
    await waitFor(() => expect(screen.getByTestId("bring-in-go")).toBeEnabled())
    fireEvent.click(screen.getByTestId("bring-in-go"))
    fireEvent.click(screen.getByRole("button", { name: "Save first" }))
    await waitFor(() => expect(handlers.onPendingSaves).toHaveBeenCalledOnce())
    expect(handlers.onClose).not.toHaveBeenCalled()
  })

  it("keeps the choices and shows a merge that does not load beside its pipeline", async () => {
    mockCheck.mockResolvedValue(check({ conflicts: [nodeConflict], pipelines_merged: true }))
    mockBringIn.mockRejectedValue(refusal("Node names must be unique: rates, Rates", { error_code: "git_merge_unloadable", path: "main.py" }))
    const handlers = open()
    fireEvent.click(await screen.findByTestId("bring-in-yours"))
    fireEvent.click(screen.getByTestId("bring-in-go"))
    await waitFor(() => expect(screen.getByTestId("bring-in-unloadable")).toHaveTextContent("main.py: Node names must be unique"))
    expect(screen.getByTestId("bring-in-yours")).toHaveAttribute("aria-pressed", "true")
    expect(handlers.onClose).not.toHaveBeenCalled()
  })

  it("checks again when the branch changed since the check", async () => {
    mockCheck.mockResolvedValue(check())
    mockBringIn.mockRejectedValueOnce(refusal("'mine' changed since you checked. Check again."))
    open()
    fireEvent.click(await screen.findByTestId("bring-in-go"))
    await waitFor(() => expect(mockCheck).toHaveBeenCalledTimes(2))
  })
})
