import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

const mockTurnOnCiLock = vi.fn()
const mockDismissCiLockOffer = vi.fn()
const mockGetWorkingBranch = vi.fn()
vi.mock("../../api/client", async (importOriginal) => ({
  ...await importOriginal<typeof import("../../api/client")>(),
  turnOnCiLock: (...args: unknown[]) => mockTurnOnCiLock(...args),
  dismissCiLockOffer: (...args: unknown[]) => mockDismissCiLockOffer(...args),
  getWorkingBranch: (...args: unknown[]) => mockGetWorkingBranch(...args),
}))

import CiLockOfferBanner from "../CiLockOfferBanner"
import { ApiError } from "../../api/client"
import useGitStore from "../../stores/useGitStore"
import useToastStore from "../../stores/useToastStore"
import { makeGitWorkingBranch } from "../../test-utils/factories"

const ready = (ci_lock_offer: boolean) =>
  makeGitWorkingBranch({ state: "ready", working_branch: "dev", ci_lock_offer })

const REFUSAL = "The project locks Haute 1.0.0, newer than this editor's 0.9.0."

const toasts = () => useToastStore.getState().toasts.map((t) => [t.type, t.text])

describe("CiLockOfferBanner", () => {
  beforeEach(() => {
    mockTurnOnCiLock.mockReset()
    mockDismissCiLockOffer.mockReset()
    mockGetWorkingBranch.mockReset()
    useToastStore.setState({ toasts: [] })
    useGitStore.setState({ status: null })
  })
  afterEach(cleanup)

  it("shows nothing while the readiness does not offer it", () => {
    useGitStore.setState({ status: ready(false) })
    const { container } = render(<CiLockOfferBanner />)
    expect(container.firstChild).toBeNull()
  })

  it("shows nothing while the readiness names no working branch to hold the request to", () => {
    useGitStore.setState({ status: { ...ready(true), working_branch: null } })
    const { container } = render(<CiLockOfferBanner />)
    expect(container.firstChild).toBeNull()
  })

  it("says uv isn't on this computer and offers Have CI make it and Not now", () => {
    useGitStore.setState({ status: ready(true) })
    render(<CiLockOfferBanner />)
    expect(screen.getByTestId("ci-lock-offer-banner")).toHaveTextContent(
      "uv isn't on this computer. CI can make the project's package lock instead.",
    )
    expect(screen.getByTestId("ci-lock-offer-turn-on")).toHaveTextContent("Have CI make it")
    expect(screen.getByTestId("ci-lock-offer-not-now")).toHaveTextContent("Not now")
  })

  it("turns it on, says it is saved, and reads the readiness without the offer", async () => {
    useGitStore.setState({ status: ready(true) })
    mockTurnOnCiLock.mockResolvedValue({ files: ["haute.toml"], haute_requirement: null })
    mockGetWorkingBranch.mockResolvedValue(ready(false))
    render(<CiLockOfferBanner />)

    fireEvent.click(screen.getByTestId("ci-lock-offer-turn-on"))

    await waitFor(() => expect(screen.queryByTestId("ci-lock-offer-banner")).toBeNull())
    expect(mockTurnOnCiLock).toHaveBeenCalledTimes(1)
    // The branch this tab shows goes with it, so the server refuses once the project has
    // moved on (second branch review P06-1).
    expect(mockTurnOnCiLock.mock.calls[0][0]).toBe("dev")
    expect(toasts()).toEqual([
      ["success", "Saved: CI makes the package lock once your next commit is pushed."],
    ])
  })

  it("names the haute requirement when it was raised", async () => {
    useGitStore.setState({ status: ready(true) })
    mockTurnOnCiLock.mockResolvedValue({
      files: ["haute.toml", "pyproject.toml"],
      haute_requirement: "haute[databricks]>=0.9.0",
    })
    mockGetWorkingBranch.mockResolvedValue(ready(false))
    render(<CiLockOfferBanner />)

    fireEvent.click(screen.getByTestId("ci-lock-offer-turn-on"))

    await waitFor(() => expect(toasts()).toHaveLength(1))
    expect(toasts()[0][1]).toBe(
      "Saved: CI makes the package lock once your next commit is pushed. pyproject.toml now asks for haute[databricks]>=0.9.0.",
    )
  })

  it("says a refusal in the server's words, reads the readiness again and keeps the banner", async () => {
    useGitStore.setState({ status: ready(true) })
    mockTurnOnCiLock.mockRejectedValue(
      new ApiError(REFUSAL, 400, REFUSAL),
    )
    mockGetWorkingBranch.mockResolvedValue(ready(true))
    render(<CiLockOfferBanner />)

    fireEvent.click(screen.getByTestId("ci-lock-offer-turn-on"))

    await waitFor(() => expect(toasts()).toHaveLength(1))
    expect(toasts()[0]).toEqual([
      "error",
      "The project locks Haute 1.0.0, newer than this editor's 0.9.0.",
    ])
    await waitFor(() => expect(mockGetWorkingBranch).toHaveBeenCalled())
    await waitFor(() => expect(screen.getByTestId("ci-lock-offer-turn-on")).not.toBeDisabled())
    expect(screen.getByTestId("ci-lock-offer-banner")).toBeInTheDocument()
  })

  it("goes once a failure that stopped part-way leaves the readiness interrupted", async () => {
    // Second branch review P04-2: the clone is interrupted, so the toolbar shows Unfinished
    // with Retry, and the readiness withholds the offer until Retry.
    const stopped =
      "Having CI make the package lock stopped part-way: haute.toml, pyproject.toml. " +
      "Choose Retry to finish it or put it back."
    useGitStore.setState({ status: ready(true) })
    mockTurnOnCiLock.mockRejectedValue(new ApiError(stopped, 400, stopped))
    mockGetWorkingBranch.mockResolvedValue(
      makeGitWorkingBranch({
        state: "interrupted",
        working_branch: "dev",
        ci_lock_offer: false,
        errors: ["Having CI make the package lock stopped part-way: haute.toml, pyproject.toml."],
      }),
    )
    render(<CiLockOfferBanner />)

    fireEvent.click(screen.getByTestId("ci-lock-offer-turn-on"))

    await waitFor(() => expect(screen.queryByTestId("ci-lock-offer-banner")).toBeNull())
    expect(toasts()).toEqual([["error", stopped]])
    expect(useGitStore.getState().status?.state).toBe("interrupted")
  })

  it("Not now takes the dismiss route's readiness", async () => {
    useGitStore.setState({ status: ready(true) })
    mockDismissCiLockOffer.mockResolvedValue(ready(false))
    mockGetWorkingBranch.mockResolvedValue(ready(false))
    render(<CiLockOfferBanner />)

    fireEvent.click(screen.getByTestId("ci-lock-offer-not-now"))

    await waitFor(() => expect(screen.queryByTestId("ci-lock-offer-banner")).toBeNull())
    expect(mockDismissCiLockOffer).toHaveBeenCalledTimes(1)
    expect(mockTurnOnCiLock).not.toHaveBeenCalled()
  })
})
