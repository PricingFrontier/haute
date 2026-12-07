import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

const mockCommit = vi.fn()
const mockGetWorkingBranch = vi.fn()
const mockGetVersionLabels = vi.fn()

// Spread the real module so `ApiError` (used for the 409 fork-gate path) stays
// the genuine class; only the network calls are stubbed.
vi.mock("../../api/client", async () => {
  const actual = await vi.importActual<typeof import("../../api/client")>("../../api/client")
  return {
    ...actual,
    commitMilestone: (...a: unknown[]) => mockCommit(...a),
    getWorkingBranch: (...a: unknown[]) => mockGetWorkingBranch(...a),
    getVersionLabels: (...a: unknown[]) => mockGetVersionLabels(...a),
  }
})

import MilestoneCommitModal from "../MilestoneCommitModal"
import useGitStore from "../../stores/useGitStore"
import useToastStore from "../../stores/useToastStore"
import { ApiError } from "../../api/client"
import { makeGitWorkingBranch } from "../../test-utils/factories"

const WORKING_BRANCH = makeGitWorkingBranch({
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

describe("MilestoneCommitModal", () => {
  beforeEach(() => {
    vi.clearAllMocks()
    mockCommit.mockResolvedValue({
      sha: "abc1234def",
      short_sha: "abc1234",
      working_branch: "dev",
      version_label: null,
      checks_left_to_ci: false,
    })
    mockGetWorkingBranch.mockResolvedValue(WORKING_BRANCH)
    mockGetVersionLabels.mockResolvedValue({ labels: [] })
    useGitStore.setState({
      status: WORKING_BRANCH,
      modal: "milestone",
      pendingAction: null,
      loading: false,
    })
  })
  afterEach(cleanup)

  it("disables Commit until a message is entered", () => {
    render(<MilestoneCommitModal onConfirmed={vi.fn()} onClose={vi.fn()} />)
    expect(screen.getByTestId("milestone-confirm")).toBeDisabled()
    fireEvent.change(screen.getByTestId("milestone-message"), {
      target: { value: "New banding" },
    })
    expect(screen.getByTestId("milestone-confirm")).not.toBeDisabled()
  })

  it("explains the 500-character message limit", () => {
    render(<MilestoneCommitModal onConfirmed={vi.fn()} onClose={vi.fn()} />)
    fireEvent.change(screen.getByTestId("milestone-message"), {
      target: { value: "x".repeat(501) },
    })
    expect(screen.getByRole("alert")).toHaveTextContent("500 characters or fewer")
    expect(screen.getByTestId("milestone-confirm")).toBeDisabled()
  })

  it("commits with message and optional version label", async () => {
    const onConfirmed = vi.fn()
    render(<MilestoneCommitModal onConfirmed={onConfirmed} onClose={vi.fn()} />)
    fireEvent.change(screen.getByTestId("milestone-message"), {
      target: { value: "New banding" },
    })
    fireEvent.change(screen.getByTestId("milestone-version"), { target: { value: "2.1" } })
    fireEvent.click(screen.getByTestId("milestone-confirm"))
    await waitFor(() =>
      expect(mockCommit).toHaveBeenCalledWith("New banding", "2.1", { allowFork: false }),
    )
    await waitFor(() => expect(onConfirmed).toHaveBeenCalledOnce())
  })

  it("says a commit succeeded with a toast that goes when ruff checked it", async () => {
    useToastStore.setState({ toasts: [], _toastCounter: 0 })
    render(<MilestoneCommitModal onConfirmed={vi.fn()} onClose={vi.fn()} />)
    fireEvent.change(screen.getByTestId("milestone-message"), { target: { value: "Banding" } })
    fireEvent.click(screen.getByTestId("milestone-confirm"))

    await waitFor(() => expect(useToastStore.getState().toasts).toHaveLength(1))
    const [toast] = useToastStore.getState().toasts
    expect(toast).toMatchObject({ type: "success", text: "Committed milestone abc1234" })
    expect(toast.sticky).toBeUndefined()
  })

  it("says a commit ruff didn't check, for want of uv, with a warning that stays", async () => {
    useToastStore.setState({ toasts: [], _toastCounter: 0 })
    mockCommit.mockResolvedValue({
      sha: "abc1234def",
      short_sha: "abc1234",
      working_branch: "dev",
      version_label: "2.1",
      checks_left_to_ci: true,
    })
    render(<MilestoneCommitModal onConfirmed={vi.fn()} onClose={vi.fn()} />)
    fireEvent.change(screen.getByTestId("milestone-message"), { target: { value: "Banding" } })
    fireEvent.change(screen.getByTestId("milestone-version"), { target: { value: "2.1" } })
    fireEvent.click(screen.getByTestId("milestone-confirm"))

    await waitFor(() => expect(useToastStore.getState().toasts).toHaveLength(1))
    expect(useToastStore.getState().toasts[0]).toMatchObject({
      type: "warning",
      sticky: true,
      text:
        "Committed milestone abc1234 (2.1). uv wasn't found on this computer, so ruff didn't " +
        "check this commit. Check it where uv is installed, such as CI, before merging.",
    })
  })

  it("names the current version under the box and how many days ago, and no line without one", async () => {
    // Only the clock is pinned; local times, so the days are the same in every time zone.
    vi.useFakeTimers({ toFake: ["Date"] })
    vi.setSystemTime(new Date("2026-12-15T12:00:00"))
    try {
      mockGetVersionLabels.mockResolvedValueOnce({
        labels: [
          { label: "1.9.4", timestamp: "2026-12-14T09:00:00", message: "Hotfix" },
          { label: "2024-Q3", timestamp: "2026-12-10T09:00:00", message: "Quarter" },
          { label: "1.10", timestamp: "2026-12-03T10:00:00", message: "Age banding" },
        ],
      })
      render(<MilestoneCommitModal onConfirmed={vi.fn()} onClose={vi.fn()} />)
      const line = await screen.findByTestId("milestone-current-version")
      expect(line).toHaveTextContent(/^Current version: 1\.10 · 12 days ago$/)
      expect(line).toHaveAttribute("title", "Age banding")
      expect(screen.getByTestId("milestone-bump-minor")).toHaveAttribute("title", "1.11")
      cleanup()

      mockGetVersionLabels.mockResolvedValueOnce({
        labels: [{ label: "launch", timestamp: "2026-12-14T09:00:00", message: "Launch" }],
      })
      render(<MilestoneCommitModal onConfirmed={vi.fn()} onClose={vi.fn()} />)
      expect(await screen.findByTestId("milestone-bump-major")).toHaveAttribute("title", "1.0")
      expect(screen.queryByTestId("milestone-current-version")).not.toBeInTheDocument()
    } finally {
      vi.useRealTimers()
    }
  })

  it("fills the box from a bump button, past the highest label, and shows it pressed", async () => {
    mockGetVersionLabels.mockResolvedValueOnce({
      labels: [{ label: "2.0", timestamp: "2026-12-03T10:00:00+00:00", message: "Age banding" }],
    })
    render(<MilestoneCommitModal onConfirmed={vi.fn()} onClose={vi.fn()} />)
    fireEvent.change(screen.getByTestId("milestone-message"), { target: { value: "Banding" } })
    fireEvent.click(await screen.findByTestId("milestone-bump-minor"))

    expect(screen.getByTestId("milestone-version")).toHaveValue("2.1")
    expect(screen.getByTestId("milestone-bump-minor")).toHaveAttribute("aria-pressed", "true")
    expect(screen.getByTestId("milestone-bump-major")).toHaveAttribute("aria-pressed", "false")
    fireEvent.click(screen.getByTestId("milestone-confirm"))
    await waitFor(() =>
      expect(mockCommit).toHaveBeenCalledWith("Banding", "2.1", { allowFork: false }),
    )
  })

  it("says a failed label read in a toast, offers no bump and still commits", async () => {
    useToastStore.setState({ toasts: [], _toastCounter: 0 })
    mockGetVersionLabels.mockRejectedValueOnce(new Error("disk unreadable"))
    render(<MilestoneCommitModal onConfirmed={vi.fn()} onClose={vi.fn()} />)

    await waitFor(() =>
      expect(useToastStore.getState().toasts.map((toast) => toast.text)).toContain(
        "Could not read the version labels: disk unreadable",
      ),
    )
    expect(screen.queryByTestId("milestone-bump-major")).not.toBeInTheDocument()
    expect(screen.queryByTestId("milestone-current-version")).not.toBeInTheDocument()
    fireEvent.change(screen.getByTestId("milestone-message"), { target: { value: "Banding" } })
    fireEvent.change(screen.getByTestId("milestone-version"), { target: { value: "3.0" } })
    fireEvent.click(screen.getByTestId("milestone-confirm"))
    await waitFor(() =>
      expect(mockCommit).toHaveBeenCalledWith("Banding", "3.0", { allowFork: false }),
    )
  })

  it("passes null version label when left blank", async () => {
    render(<MilestoneCommitModal onConfirmed={vi.fn()} onClose={vi.fn()} />)
    fireEvent.change(screen.getByTestId("milestone-message"), {
      target: { value: "Just a message" },
    })
    fireEvent.click(screen.getByTestId("milestone-confirm"))
    await waitFor(() =>
      expect(mockCommit).toHaveBeenCalledWith("Just a message", null, { allowFork: false }),
    )
  })

  it("warns on a 409 fork, then commits anyway on override (U4/D4)", async () => {
    const onConfirmed = vi.fn()
    const fork = {
      status: "would_fork",
      remote: "origin",
      working: { status: "behind", ahead: 0, behind: 1 },
      message: "Saving a milestone now will fork 'origin'. Commit anyway to create a fork.",
    }
    // First attempt forks; the override (allowFork: true) succeeds.
    mockCommit.mockRejectedValueOnce(
      new ApiError("HTTP 409", 409, JSON.stringify({ detail: fork }), { detail: fork }),
    )
    render(<MilestoneCommitModal onConfirmed={onConfirmed} onClose={vi.fn()} />)
    fireEvent.change(screen.getByTestId("milestone-message"), {
      target: { value: "My milestone" },
    })
    fireEvent.click(screen.getByTestId("milestone-confirm"))

    await waitFor(() => expect(screen.getByTestId("milestone-fork-confirm")).toBeInTheDocument())
    expect(screen.getByTestId("milestone-fork-confirm")).toHaveTextContent("fork")
    expect(onConfirmed).not.toHaveBeenCalled() // not committed yet - it's a warning

    fireEvent.click(screen.getByTestId("milestone-fork-anyway"))
    await waitFor(() =>
      expect(mockCommit).toHaveBeenLastCalledWith("My milestone", null, { allowFork: true }),
    )
    await waitFor(() => expect(onConfirmed).toHaveBeenCalledOnce())
  })

  it("surfaces a malformed matching fork response instead of leaking a parser rejection", async () => {
    const malformed = { detail: { status: "would_fork", remote: "origin" } }
    mockCommit.mockRejectedValueOnce(
      new ApiError("HTTP 409", 409, JSON.stringify(malformed), malformed),
    )
    render(<MilestoneCommitModal onConfirmed={vi.fn()} onClose={vi.fn()} />)
    fireEvent.change(screen.getByTestId("milestone-message"), {
      target: { value: "My milestone" },
    })
    fireEvent.click(screen.getByTestId("milestone-confirm"))

    await waitFor(() => {
      expect(useToastStore.getState().toasts.some(
        (toast) => toast.type === "error" && toast.text.includes("Could not commit:"),
      )).toBe(true)
    })
    expect(screen.queryByTestId("milestone-fork-confirm")).not.toBeInTheDocument()
  })

  it("names the status, not the raw body, for a 409 it cannot read", async () => {
    const unknown = { detail: { status: "something_else", oops: true } }
    mockCommit.mockRejectedValueOnce(
      new ApiError("HTTP 409", 409, JSON.stringify(unknown), unknown),
    )
    render(<MilestoneCommitModal onConfirmed={vi.fn()} onClose={vi.fn()} />)
    fireEvent.change(screen.getByTestId("milestone-message"), {
      target: { value: "My milestone" },
    })
    fireEvent.click(screen.getByTestId("milestone-confirm"))

    await waitFor(() => {
      expect(useToastStore.getState().toasts.map((toast) => toast.text)).toContain(
        "Could not commit: HTTP 409",
      )
    })
    expect(screen.queryByTestId("milestone-fork-confirm")).not.toBeInTheDocument()
  })

  it("can back out of the fork warning without committing", async () => {
    const fork = {
      status: "would_fork",
      remote: "origin",
      working: { status: "behind", ahead: 0, behind: 2 },
      message: "would fork 'origin'",
    }
    mockCommit.mockRejectedValueOnce(
      new ApiError("HTTP 409", 409, JSON.stringify({ detail: fork }), { detail: fork }),
    )
    render(<MilestoneCommitModal onConfirmed={vi.fn()} onClose={vi.fn()} />)
    fireEvent.change(screen.getByTestId("milestone-message"), { target: { value: "Mine" } })
    fireEvent.click(screen.getByTestId("milestone-confirm"))
    await waitFor(() => expect(screen.getByTestId("milestone-fork-confirm")).toBeInTheDocument())
    fireEvent.click(screen.getByText("Back"))
    await waitFor(() =>
      expect(screen.queryByTestId("milestone-fork-confirm")).not.toBeInTheDocument(),
    )
    expect(mockCommit).toHaveBeenCalledTimes(1) // no second (override) call
  })
})
