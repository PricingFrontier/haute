import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

const mockDismissLockNotice = vi.fn()
const mockGetWorkingBranch = vi.fn()
vi.mock("../../api/client", async (importOriginal) => ({
  ...await importOriginal<typeof import("../../api/client")>(),
  dismissLockNotice: (...args: unknown[]) => mockDismissLockNotice(...args),
  getWorkingBranch: (...args: unknown[]) => mockGetWorkingBranch(...args),
}))

import LockNoticeBanner from "../LockNoticeBanner"
import useGitStore from "../../stores/useGitStore"
import useToastStore from "../../stores/useToastStore"
import type { GitLockNotice } from "../../api/types"
import { makeGitWorkingBranch } from "../../test-utils/factories"

const ready = (lock_notice: GitLockNotice | null) =>
  makeGitWorkingBranch({ state: "ready", working_branch: "dev", lock_notice })

describe("LockNoticeBanner", () => {
  beforeEach(() => {
    mockDismissLockNotice.mockReset()
    mockGetWorkingBranch.mockReset()
    useToastStore.setState({ toasts: [] })
    useGitStore.setState({ status: null })
  })
  afterEach(cleanup)

  it("shows nothing while the readiness carries no notice", () => {
    useGitStore.setState({ status: ready(null) })
    const { container } = render(<LockNoticeBanner />)
    expect(container.firstChild).toBeNull()
  })

  it("says a changed file means stopping haute serve and running the setup lines again", () => {
    useGitStore.setState({ status: ready({ state: "changed", detail: null }) })
    render(<LockNoticeBanner />)
    const text = screen.getByTestId("lock-notice-banner").textContent ?? ""
    expect(text).toContain("requirements.lock.txt changed.")
    expect(text).toContain("stop haute serve, run the setup's first two lines again")
    expect(text).toContain("Where uv is installed, run uv sync.")
  })

  it("says a removed file in its own words, never to install from it", () => {
    useGitStore.setState({ status: ready({ state: "removed", detail: null }) })
    render(<LockNoticeBanner />)
    const text = screen.getByTestId("lock-notice-banner").textContent ?? ""
    expect(text).toContain("requirements.lock.txt was removed.")
    expect(text).toContain("ask whoever maintains the project's dependencies")
    expect(text).not.toContain("setup's first two lines")
  })

  it("says why a file can't be read", () => {
    useGitStore.setState({
      status: ready({ state: "unreadable", detail: "IsADirectoryError: Is a directory" }),
    })
    render(<LockNoticeBanner />)
    expect(screen.getByTestId("lock-notice-banner")).toHaveTextContent(
      "requirements.lock.txt can't be read: IsADirectoryError: Is a directory.",
    )
  })

  it("shows the notice from the readiness a page reads as it loads, as after a restore's reload", async () => {
    mockGetWorkingBranch.mockResolvedValue(ready({ state: "changed", detail: null }))
    render(<LockNoticeBanner />)
    expect(screen.queryByTestId("lock-notice-banner")).toBeNull()

    await useGitStore.getState().loadStatus()

    await waitFor(() => expect(screen.getByTestId("lock-notice-banner")).toBeInTheDocument())
  })

  it("dismisses the notice and reads the readiness without it", async () => {
    useGitStore.setState({ status: ready({ state: "changed", detail: null }) })
    mockDismissLockNotice.mockResolvedValue(ready(null))
    mockGetWorkingBranch.mockResolvedValue(ready(null))
    render(<LockNoticeBanner />)

    fireEvent.click(screen.getByTestId("lock-notice-dismiss"))

    await waitFor(() => expect(screen.queryByTestId("lock-notice-banner")).toBeNull())
    expect(mockDismissLockNotice).toHaveBeenCalledTimes(1)
    expect(mockGetWorkingBranch).toHaveBeenCalled()
  })
})
