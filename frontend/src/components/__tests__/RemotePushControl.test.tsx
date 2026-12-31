import { describe, it, expect, vi, beforeEach, afterEach } from "vitest"
import { act, render, screen, fireEvent, cleanup, waitFor, within } from "@testing-library/react"
import RemotePushControl from "../RemotePushControl"
import { ApiError } from "../../api/client"
import useGitStore from "../../stores/useGitStore"
import useGraphStore from "../../stores/useGraphStore"
import useWorkbenchFormStore from "../../stores/useWorkbenchFormStore"
import useWorkbenchStore from "../../stores/useWorkbenchStore"
import { makeGitWorkingBranch, makeNode } from "../../test-utils/factories"

const mockGetGitRemotes = vi.fn()
const mockGitPush = vi.fn()
const mockFastForward = vi.fn()
const mockBranchAway = vi.fn()
const mockSetCiSecrets = vi.fn()
const mockGetWorkingBranch = vi.fn()
const mockAddToast = vi.fn()
const mockCheckBringIn = vi.fn()
const mockGetRemoteAccess = vi.fn()
const mockSignIn = vi.fn()
const mockPipelineSignIn = vi.fn()

// Spread the real module so `ApiError` (used for the 409 rejection path) stays
// the genuine class — only the network calls are stubbed.
vi.mock("../../api/client", async () => {
  const actual = await vi.importActual<typeof import("../../api/client")>("../../api/client")
  return {
    ...actual,
    getGitRemotes: (...a: unknown[]) => mockGetGitRemotes(...a),
    gitPush: (...a: unknown[]) => mockGitPush(...a),
    gitFastForward: (...a: unknown[]) => mockFastForward(...a),
    gitBranchAway: (...a: unknown[]) => mockBranchAway(...a),
    gitSetCiSecrets: (...a: unknown[]) => mockSetCiSecrets(...a),
    checkBringIn: (...a: unknown[]) => mockCheckBringIn(...a),
    getGitRemoteAccess: (...a: unknown[]) => mockGetRemoteAccess(...a),
    gitSignIn: (...a: unknown[]) => mockSignIn(...a),
    gitPipelineSignIn: (...a: unknown[]) => mockPipelineSignIn(...a),
    // The readiness a catch-up or a spin-off reads again once it succeeded.
    getWorkingBranch: (...a: unknown[]) => mockGetWorkingBranch(...a),
  }
})

vi.mock("../../stores/useToastStore", () => ({
  default: (selector: (s: { addToast: typeof mockAddToast }) => unknown) =>
    selector({ addToast: mockAddToast }),
}))

const remote = (over: Partial<Record<string, unknown>> = {}) => ({
  name: "origin",
  url: "git@example.com:x.git",
  working: null,
  ledger: null,
  default_branch: null,
  pipeline_sign_in: false,
  ...over,
})

const access = (name: string, state: "ready" | "sign_in" | "unreachable", message: string | null = null) => ({
  remote: name,
  host: "dev.azure.com",
  state,
  message,
})

/** A remote action refused because the remote needs the analyst to sign in. */
const signInRequired = () =>
  Object.assign(new Error("Sign in to dev.azure.com to reach 'origin', then try again."), {
    rawDetail: {
      error_code: "sign_in_required",
      message: "Sign in to dev.azure.com to reach 'origin', then try again.",
      remote: "origin",
      host: "dev.azure.com",
    },
  })

describe("RemotePushControl remote access", () => {
  beforeEach(() => {
    vi.clearAllMocks()
    mockGetGitRemotes.mockResolvedValue({ remotes: [remote()], working_branch: "dev" })
    mockGetRemoteAccess.mockImplementation(async (name: string) => access(name, "ready"))
  })

  afterEach(cleanup)

  it.each(["ready", "unreachable"] as const)("checks the selected remote once and shows nothing when it is %s", async (state) => {
    mockGetRemoteAccess.mockResolvedValue(access("origin", state, state === "ready" ? null : "Could not refresh 'origin'."))
    render(<RemotePushControl pendingSaveCount={0} />)
    await waitFor(() => expect(mockGetRemoteAccess).toHaveBeenCalledTimes(1))
    expect(mockGetRemoteAccess.mock.calls[0][0]).toBe("origin")
    await waitFor(() => expect(screen.getByTestId("git-push-button")).toBeEnabled())
    expect(screen.queryByTestId("git-remote-sign-in")).not.toBeInTheDocument()
    expect(mockSignIn).not.toHaveBeenCalled()
  })

  it("names the host to sign in to, only while that remote is selected", async () => {
    mockGetGitRemotes.mockResolvedValue({
      remotes: [remote(), remote({ name: "github", url: "https://github.com/x.git" })],
      working_branch: "dev",
    })
    mockGetRemoteAccess.mockImplementation(async (name: string) =>
      name === "origin" ? access(name, "sign_in", "Sign in to dev.azure.com to reach 'origin', then try again.") : access(name, "ready"),
    )
    render(<RemotePushControl pendingSaveCount={0} />)
    await waitFor(() => expect(screen.getByTestId("git-push-remote")).toBeInTheDocument())
    expect(mockGetRemoteAccess).not.toHaveBeenCalled()

    fireEvent.change(screen.getByTestId("git-push-remote"), { target: { value: "origin" } })
    const line = await screen.findByTestId("git-remote-sign-in")
    expect(line).toHaveTextContent("Not signed in to dev.azure.com")

    fireEvent.change(screen.getByTestId("git-push-remote"), { target: { value: "github" } })
    await waitFor(() => expect(mockGetRemoteAccess).toHaveBeenCalledWith("github", expect.anything()))
    expect(screen.queryByTestId("git-remote-sign-in")).not.toBeInTheDocument()
  })

  it("signs in to the selected remote, saying what it waits on, and clears the line", async () => {
    mockGetRemoteAccess.mockResolvedValue(access("origin", "sign_in"))
    let finish: (value: unknown) => void = () => undefined
    mockSignIn.mockReturnValue(new Promise((resolve) => { finish = resolve }))
    render(<RemotePushControl pendingSaveCount={0} />)
    fireEvent.click(await screen.findByTestId("git-remote-sign-in-button"))

    expect(mockSignIn).toHaveBeenCalledWith("origin")
    await waitFor(() =>
      expect(screen.getByTestId("git-remote-sign-in")).toHaveTextContent("Finish signing in in the window that opened"),
    )
    expect(screen.getByTestId("git-remote-sign-in-button")).toBeDisabled()

    await act(async () => finish(access("origin", "ready")))
    await waitFor(() => expect(screen.queryByTestId("git-remote-sign-in")).not.toBeInTheDocument())
    expect(mockAddToast).toHaveBeenCalledWith("success", "Signed in to dev.azure.com")
  })

  it("says the caution of a remote that took the sign-in and refuses a push", async () => {
    mockGetRemoteAccess.mockResolvedValue(access("origin", "sign_in"))
    const caution = "dev.azure.com refused permission to push to 'origin' (HTTP 403), so a Push will be refused."
    mockSignIn.mockResolvedValue(access("origin", "ready", caution))
    render(<RemotePushControl pendingSaveCount={0} />)
    fireEvent.click(await screen.findByTestId("git-remote-sign-in-button"))

    await waitFor(() => expect(mockAddToast).toHaveBeenCalledWith("warning", caution))
    expect(mockAddToast).not.toHaveBeenCalledWith("success", expect.anything())
    // Signing in again would change nothing, so the line goes.
    expect(screen.queryByTestId("git-remote-sign-in")).not.toBeInTheDocument()
  })

  it("says a remote that could not be reached for a push, and offers no sign-in for it", async () => {
    mockGetRemoteAccess.mockResolvedValue(access("origin", "sign_in"))
    const unreached = "Could not reach 'origin' for a push. Check your connection or credentials and try again."
    mockSignIn.mockResolvedValue(access("origin", "unreachable", unreached))
    render(<RemotePushControl pendingSaveCount={0} />)
    fireEvent.click(await screen.findByTestId("git-remote-sign-in-button"))

    await waitFor(() => expect(mockAddToast).toHaveBeenCalledWith("error", unreached))
    expect(mockAddToast).not.toHaveBeenCalledWith("success", expect.anything())
    expect(screen.queryByTestId("git-remote-sign-in")).not.toBeInTheDocument()
  })

  it("shows nothing when the check itself fails: the actions say their own failures", async () => {
    mockGetRemoteAccess.mockRejectedValue(new Error("the server did not answer"))
    render(<RemotePushControl pendingSaveCount={0} />)

    await waitFor(() => expect(mockGetRemoteAccess).toHaveBeenCalledTimes(1))
    await waitFor(() => expect(screen.getByTestId("git-push-button")).toBeEnabled())
    expect(screen.queryByTestId("git-remote-sign-in")).not.toBeInTheDocument()
    expect(mockAddToast).not.toHaveBeenCalled()
  })

  it("says a sign-in the server could not start, and keeps the line to press again", async () => {
    mockGetRemoteAccess.mockResolvedValue(access("origin", "sign_in"))
    mockSignIn.mockRejectedValue(new Error("Haute is already signing in. Finish in the sign-in window."))
    render(<RemotePushControl pendingSaveCount={0} />)
    fireEvent.click(await screen.findByTestId("git-remote-sign-in-button"))

    await waitFor(() =>
      expect(mockAddToast).toHaveBeenCalledWith(
        "error",
        "Couldn't sign in: Haute is already signing in. Finish in the sign-in window.",
      ),
    )
    expect(screen.getByTestId("git-remote-sign-in")).toHaveTextContent("Not signed in to dev.azure.com")
    expect(screen.getByTestId("git-remote-sign-in-button")).toBeEnabled()
  })

  it("says what a sign-in found after the control has gone", async () => {
    mockGetRemoteAccess.mockResolvedValue(access("origin", "sign_in"))
    let finish: (value: unknown) => void = () => undefined
    mockSignIn.mockReturnValue(new Promise((resolve) => { finish = resolve }))
    const { unmount } = render(<RemotePushControl pendingSaveCount={0} />)
    fireEvent.click(await screen.findByTestId("git-remote-sign-in-button"))
    await waitFor(() => expect(mockSignIn).toHaveBeenCalledWith("origin"))

    unmount()
    await act(async () => finish(access("origin", "ready")))

    await waitFor(() => expect(mockAddToast).toHaveBeenCalledWith("success", "Signed in to dev.azure.com"))
  })

  it("keeps the line with the server's words when the sign-in did not finish", async () => {
    mockGetRemoteAccess.mockResolvedValue(access("origin", "sign_in"))
    const unfinished = "Signing in to dev.azure.com did not finish. If no sign-in window opened, sign in once from a terminal in the project folder: git ls-remote origin"
    mockSignIn.mockResolvedValue(access("origin", "sign_in", unfinished))
    render(<RemotePushControl pendingSaveCount={0} />)
    fireEvent.click(await screen.findByTestId("git-remote-sign-in-button"))

    await waitFor(() => expect(mockAddToast).toHaveBeenCalledWith("error", unfinished))
    expect(screen.getByTestId("git-remote-sign-in")).toHaveTextContent("Not signed in to dev.azure.com")
    expect(screen.getByTestId("git-remote-sign-in-button")).toBeEnabled()
  })

  it("shows the line beside the toast when a push or a catch-up needs a sign-in", async () => {
    mockGitPush.mockRejectedValue(signInRequired())
    render(<RemotePushControl pendingSaveCount={0} />)
    await waitFor(() => expect(screen.getByTestId("git-push-button")).toBeEnabled())
    expect(screen.queryByTestId("git-remote-sign-in")).not.toBeInTheDocument()

    fireEvent.click(screen.getByTestId("git-push-button"))

    const line = await screen.findByTestId("git-remote-sign-in")
    expect(line).toHaveTextContent("Not signed in to dev.azure.com")
    expect(mockAddToast).toHaveBeenCalledWith(
      "error",
      expect.stringContaining("Sign in to dev.azure.com to reach 'origin'"),
    )
  })

  it("keeps what a push said when the check it overtook answers afterwards", async () => {
    // A remote anyone may read answers the check, yet asks for a sign-in to push.
    let checked: (value: unknown) => void = () => undefined
    mockGetRemoteAccess.mockReturnValue(new Promise((resolve) => { checked = resolve }))
    mockGitPush.mockRejectedValue(signInRequired())
    render(<RemotePushControl pendingSaveCount={0} />)
    await waitFor(() => expect(screen.getByTestId("git-push-button")).toBeEnabled())
    await waitFor(() => expect(mockGetRemoteAccess).toHaveBeenCalledTimes(1))

    fireEvent.click(screen.getByTestId("git-push-button"))
    expect(await screen.findByTestId("git-remote-sign-in")).toHaveTextContent("Not signed in to dev.azure.com")

    await act(async () => checked(access("origin", "ready")))
    expect(screen.getByTestId("git-remote-sign-in")).toHaveTextContent("Not signed in to dev.azure.com")
    expect(mockGetRemoteAccess).toHaveBeenCalledTimes(1)
  })

  it("shows the line when a catch-up needs a sign-in", async () => {
    mockGetGitRemotes.mockResolvedValue({
      remotes: [remote({ working: { status: "behind", ahead: 0, behind: 1 } })],
      working_branch: "dev",
    })
    mockFastForward.mockRejectedValue(signInRequired())
    render(<RemotePushControl pendingSaveCount={0} />)
    fireEvent.click(await screen.findByTestId("git-catch-up-button"))

    expect(await screen.findByTestId("git-remote-sign-in")).toHaveTextContent("Not signed in to dev.azure.com")
  })
})

describe("RemotePushControl sign-in to Azure DevOps' pipelines", () => {
  const listing = (...remotes: ReturnType<typeof remote>[]) => ({ remotes, working_branch: "dev" })
  const needsOne = () => remote({ url: "https://dev.azure.com/acme/Pricing/_git/motor", pipeline_sign_in: true })
  const signedIn = () => listing(remote({ url: "https://dev.azure.com/acme/Pricing/_git/motor" }))
  const line = () => screen.queryByTestId("git-pipeline-sign-in")
  /** A sign-in that waits until it is finished or refused by hand. */
  const waiting = () => {
    let finish: (value: unknown) => void = () => undefined
    let refuse: (error: Error) => void = () => undefined
    const asked = new Promise((resolve, reject) => { finish = resolve; refuse = reject })
    mockPipelineSignIn.mockReturnValueOnce(asked)
    return { finish: () => finish(signedIn()), refuse: (words: string) => refuse(new Error(words)) }
  }

  beforeEach(() => {
    vi.clearAllMocks()
    mockGetGitRemotes.mockResolvedValue(listing(needsOne()))
    mockGetRemoteAccess.mockImplementation(async (name: string) => access(name, "ready"))
  })

  afterEach(cleanup)

  it("is offered for the selected remote that needs one, before any Push", async () => {
    mockGetGitRemotes.mockResolvedValue(listing(needsOne(), remote({ name: "github" })))
    render(<RemotePushControl pendingSaveCount={0} />)
    const choose = await screen.findByTestId("git-push-remote")
    await waitFor(() => expect(within(choose).getAllByRole("option")).toHaveLength(3))
    expect(line()).not.toBeInTheDocument()

    fireEvent.change(choose, { target: { value: "origin" } })
    expect(line()).toHaveTextContent("Not signed in to Azure DevOps pipelines")

    fireEvent.change(choose, { target: { value: "github" } })
    expect(line()).not.toBeInTheDocument()
    expect(mockGitPush).not.toHaveBeenCalled()
    expect(mockPipelineSignIn).not.toHaveBeenCalled()
  })

  it("gives way to signing in to the remote itself", async () => {
    mockGetRemoteAccess.mockResolvedValue(access("origin", "sign_in"))
    render(<RemotePushControl pendingSaveCount={0} />)

    expect(await screen.findByTestId("git-remote-sign-in")).toBeInTheDocument()
    expect(line()).not.toBeInTheDocument()
  })

  it("says what it waits on, then shows the remotes it was answered", async () => {
    const { finish } = waiting()
    render(<RemotePushControl pendingSaveCount={0} />)
    fireEvent.click(await screen.findByTestId("git-pipeline-sign-in-button"))

    expect(mockPipelineSignIn).toHaveBeenCalledWith("origin")
    expect(line()).toHaveTextContent("Finish signing in in the browser")
    expect(screen.getByTestId("git-push-button")).toBeEnabled()

    await act(async () => finish())
    expect(line()).not.toBeInTheDocument()
    expect(mockAddToast).toHaveBeenCalledWith("success", "Signed in to Azure DevOps pipelines. Your next Push uses it.")
    expect(mockGetGitRemotes).toHaveBeenCalledTimes(1)
  })

  it("keeps the line and says why when no sign-in was made", async () => {
    const why = "Azure DevOps did not accept that account for acme. Press Sign in to choose another."
    mockPipelineSignIn.mockRejectedValue(new Error(why))
    render(<RemotePushControl pendingSaveCount={0} />)
    fireEvent.click(await screen.findByTestId("git-pipeline-sign-in-button"))

    await waitFor(() => expect(mockAddToast).toHaveBeenCalledWith("error", `Couldn't sign in: ${why}`))
    expect(line()).toHaveTextContent("Not signed in to Azure DevOps pipelines")
  })

  it("pressed again, since the page may have been closed, waits for the later press alone", async () => {
    const [earlier, later] = [waiting(), waiting()]
    render(<RemotePushControl pendingSaveCount={0} />)
    fireEvent.click(await screen.findByTestId("git-pipeline-sign-in-button"))
    fireEvent.click(screen.getByTestId("git-pipeline-sign-in-button"))
    expect(mockPipelineSignIn).toHaveBeenCalledTimes(2)

    await act(async () => earlier.refuse("Sign in was pressed again, so this sign-in was left."))
    expect(mockAddToast).not.toHaveBeenCalled()
    expect(line()).toHaveTextContent("Finish signing in in the browser")

    await act(async () => later.finish())
    expect(mockAddToast).toHaveBeenCalledTimes(1)
    expect(line()).not.toBeInTheDocument()
  })

  it("takes a double click as one press", async () => {
    waiting()
    render(<RemotePushControl pendingSaveCount={0} />)
    const button = await screen.findByTestId("git-pipeline-sign-in-button")
    fireEvent.click(button, { detail: 1 })
    fireEvent.click(button, { detail: 2 })

    expect(mockPipelineSignIn).toHaveBeenCalledTimes(1)
  })

  it("drops a read of the remotes asked before the sign-in was held", async () => {
    const { finish } = waiting()
    const { rerender } = render(<RemotePushControl pendingSaveCount={0} />)
    fireEvent.click(await screen.findByTestId("git-pipeline-sign-in-button"))
    let listed: (value: unknown) => void = () => undefined
    mockGetGitRemotes.mockReturnValue(new Promise((resolve) => { listed = resolve }))
    rerender(<RemotePushControl pendingSaveCount={0} refreshNonce={1} />)

    await act(async () => finish())
    await act(async () => listed(listing(needsOne())))

    expect(line()).not.toBeInTheDocument()
  })

  it("says a sign-in that ends after the control has gone, and nothing of one that was not made", async () => {
    const [refused, made] = [waiting(), waiting()]
    for (const { end, toasts } of [
      { end: () => refused.refuse("Timed out"), toasts: 0 },
      { end: () => made.finish(), toasts: 1 },
    ]) {
      const { unmount } = render(<RemotePushControl pendingSaveCount={0} />)
      fireEvent.click(await screen.findByTestId("git-pipeline-sign-in-button"))
      unmount()
      await act(async () => end())
      expect(mockAddToast).toHaveBeenCalledTimes(toasts)
    }
  })
})

describe("RemotePushControl", () => {
  beforeEach(() => {
    vi.clearAllMocks()
    mockGetGitRemotes.mockResolvedValue({ remotes: [], working_branch: "dev" })
    mockGitPush.mockResolvedValue({
      remote: "origin",
      working_branch: "dev",
      ledger_branch: "dev-save",
      pushed_refs: ["dev", "dev-save"],
      default_branch: "main",
      bootstrapped_default: false,
    })
    mockFastForward.mockResolvedValue({
      remote: "origin",
      working_branch: "dev",
      fast_forwarded: ["dev", "dev-save"],
      labels_added: [],
    })
    mockBranchAway.mockResolvedValue({
      working_branch: "dev",
      set_aside_as: "dev-local-20260621",
    })
    mockGetWorkingBranch.mockResolvedValue(makeGitWorkingBranch({ working_branch: "dev", state: "ready" }))
    mockGetRemoteAccess.mockImplementation(async (name: string) => access(name, "ready"))
  })

  afterEach(cleanup)

  it("shows the no-remotes hint when offline", async () => {
    render(<RemotePushControl pendingSaveCount={0} />)
    await waitFor(() => expect(screen.getByTestId("git-push-no-remotes")).toBeInTheDocument())
  })

  it("auto-selects the sole remote and pushes it", async () => {
    mockGetGitRemotes.mockResolvedValue({ remotes: [remote()], working_branch: "dev" })
    render(<RemotePushControl pendingSaveCount={0} />)
    // `git-push-control` is in the DOM from the FIRST commit, before the
    // remotes load has resolved — so waiting for it can resume the test while
    // the push button is still disabled (no selection yet), and under machine
    // load the click below lands on the disabled button and is silently
    // swallowed (seen once in a full-suite preflight run, 2026-07-09 — same
    // commit-vs-later-scheduler-task race class as the ComparisonView
    // fit-race fix). Wait for the button to be ENABLED instead: that state
    // only exists once the load has committed the auto-selected remote. Same
    // pattern in every test below that clicks or asserts right after render.
    await waitFor(() => expect(screen.getByTestId("git-push-button")).toBeEnabled())
    fireEvent.click(screen.getByTestId("git-push-button"))
    await waitFor(() => expect(mockGitPush).toHaveBeenCalledWith("origin"))
  })

  it("does not push merely from mounting or selecting the sole remote", async () => {
    mockGetGitRemotes.mockResolvedValue({ remotes: [remote()], working_branch: "dev" })
    render(<RemotePushControl pendingSaveCount={0} />)
    await waitFor(() => expect(screen.getByTestId("git-push-button")).toBeEnabled())
    expect(mockGitPush).not.toHaveBeenCalled()
  })

  it("uses the exact bootstrap tooltip and reports a custom default branch", async () => {
    mockGetGitRemotes.mockResolvedValue({ remotes: [remote()], working_branch: "dev" })
    mockGitPush.mockResolvedValue({
      remote: "origin",
      working_branch: "dev",
      ledger_branch: "dev-save",
      pushed_refs: ["trunk", "dev", "dev-save"],
      default_branch: "trunk",
      bootstrapped_default: true,
    })
    render(<RemotePushControl pendingSaveCount={0} />)
    await waitFor(() => expect(screen.getByTestId("git-push-button")).toBeEnabled())
    expect(
      screen.getByRole("tooltip", {
        name: "Push your branch and save history. If the remote is empty, Haute also publishes the default branch as your merge target.",
      }),
    ).toBeInTheDocument()
    fireEvent.click(screen.getByTestId("git-push-button"))
    await waitFor(() =>
      expect(mockAddToast).toHaveBeenCalledWith(
        "success",
        "Published trunk and your branch history to origin",
      ),
    )
  })

  it("opens Push's tooltip above it, off the Sign in a Push may ask for", async () => {
    // The pointer is still on Push when the panel says to press Sign in, on the line below.
    mockGetGitRemotes.mockResolvedValue({ remotes: [remote()], working_branch: "dev" })
    render(<RemotePushControl pendingSaveCount={0} />)
    const push = await screen.findByTestId("git-push-button")
    const hovered = push.parentElement!
    const box = { left: 400, top: 120, width: 60, height: 26, right: 460, bottom: 146, x: 400, y: 120 }
    hovered.getBoundingClientRect = () => ({ ...box, toJSON: () => ({}) }) as DOMRect

    fireEvent.mouseEnter(hovered)

    const tip = document.getElementById(push.getAttribute("aria-describedby")!)!
    expect(tip).not.toHaveClass("hidden")
    expect(parseFloat(tip.style.top)).toBeLessThan(box.top)
  })

  it("keeps the ordinary pushed-ref count toast when default bootstrap was not needed", async () => {
    mockGetGitRemotes.mockResolvedValue({ remotes: [remote()], working_branch: "dev" })
    mockGitPush.mockResolvedValue({
      remote: "origin",
      working_branch: "dev",
      ledger_branch: "dev-save",
      pushed_refs: ["dev", "dev-save"],
      default_branch: "trunk",
      bootstrapped_default: false,
    })
    render(<RemotePushControl pendingSaveCount={0} />)
    await waitFor(() => expect(screen.getByTestId("git-push-button")).toBeEnabled())
    fireEvent.click(screen.getByTestId("git-push-button"))
    await waitFor(() =>
      expect(mockAddToast).toHaveBeenCalledWith("success", "Pushed 2 branches to origin"),
    )
  })

  it("uses the bootstrap toast only for the first of two explicit pushes", async () => {
    mockGetGitRemotes.mockResolvedValue({ remotes: [remote()], working_branch: "dev" })
    mockGitPush
      .mockResolvedValueOnce({
        remote: "origin",
        working_branch: "dev",
        ledger_branch: "dev-save",
        pushed_refs: ["release", "dev", "dev-save"],
        default_branch: "release",
        bootstrapped_default: true,
      })
      .mockResolvedValueOnce({
        remote: "origin",
        working_branch: "dev",
        ledger_branch: "dev-save",
        pushed_refs: ["dev", "dev-save"],
        default_branch: "release",
        bootstrapped_default: false,
      })
    render(<RemotePushControl pendingSaveCount={0} />)
    await waitFor(() => expect(screen.getByTestId("git-push-button")).toBeEnabled())

    fireEvent.click(screen.getByTestId("git-push-button"))
    await waitFor(() =>
      expect(mockAddToast).toHaveBeenCalledWith(
        "success",
        "Published release and your branch history to origin",
      ),
    )

    fireEvent.click(screen.getByTestId("git-push-button"))
    await waitFor(() =>
      expect(mockAddToast).toHaveBeenCalledWith("success", "Pushed 2 branches to origin"),
    )
    expect(mockGitPush).toHaveBeenCalledTimes(2)
  })

  it("requires a deliberate selection when there are multiple remotes", async () => {
    mockGetGitRemotes.mockResolvedValue({
      remotes: [remote({ name: "origin" }), remote({ name: "backup" })],
      working_branch: "dev",
    })
    render(<RemotePushControl pendingSaveCount={0} />)
    // Wait for the loaded options, not the control: pre-load, the disabled
    // assertion passes vacuously and the change below has no "backup" option
    // to select yet.
    await waitFor(() => expect(screen.getByRole("option", { name: /backup/ })).toBeInTheDocument())
    expect(screen.getByTestId("git-push-button")).toBeDisabled()
    fireEvent.change(screen.getByTestId("git-push-remote"), { target: { value: "backup" } })
    fireEvent.click(screen.getByTestId("git-push-button"))
    await waitFor(() => expect(mockGitPush).toHaveBeenCalledWith("backup"))
  })

  it("preserves the pending-save confirmation before an explicit push", async () => {
    mockGetGitRemotes.mockResolvedValue({ remotes: [remote()], working_branch: "dev" })
    render(<RemotePushControl pendingSaveCount={3} />)
    await waitFor(() => expect(screen.getByTestId("git-push-button")).toBeEnabled())
    fireEvent.click(screen.getByTestId("git-push-button"))
    await waitFor(() => expect(screen.getByTestId("git-push-confirm")).toBeInTheDocument())
    expect(mockGitPush).not.toHaveBeenCalled() // a warning, not auto-push
    fireEvent.click(screen.getByTestId("git-push-confirm-go"))
    await waitFor(() => expect(mockGitPush).toHaveBeenCalledWith("origin"))
  })

  it("does not push when the integrity prompt is cancelled", async () => {
    mockGetGitRemotes.mockResolvedValue({ remotes: [remote()], working_branch: "dev" })
    render(<RemotePushControl pendingSaveCount={1} />)
    await waitFor(() => expect(screen.getByTestId("git-push-button")).toBeEnabled())
    fireEvent.click(screen.getByTestId("git-push-button"))
    await waitFor(() => expect(screen.getByTestId("git-push-confirm")).toBeInTheDocument())
    fireEvent.click(screen.getByText("Cancel"))
    await waitFor(() => expect(screen.queryByTestId("git-push-confirm")).not.toBeInTheDocument())
    expect(mockGitPush).not.toHaveBeenCalled()
  })

  it("shows ahead/behind for the selected remote", async () => {
    mockGetGitRemotes.mockResolvedValue({
      remotes: [remote({ working: { status: "diverged", ahead: 2, behind: 1 } })],
      working_branch: "dev",
    })
    render(<RemotePushControl pendingSaveCount={0} />)
    await waitFor(() => expect(screen.getByTestId("git-push-aheadbehind")).toHaveTextContent("2"))
    expect(screen.getByTestId("git-push-aheadbehind")).toHaveTextContent("1")
  })

  it("shows 'synced' when level with the remote", async () => {
    mockGetGitRemotes.mockResolvedValue({
      remotes: [remote({ working: { status: "synced", ahead: 0, behind: 0 } })],
      working_branch: "dev",
    })
    render(<RemotePushControl pendingSaveCount={0} />)
    await waitFor(() => expect(screen.getByTestId("git-push-aheadbehind")).toHaveTextContent("synced"))
  })

  it("distinguishes 'never pushed' (-) from 'couldn't read' (?) - F2 honesty", async () => {
    mockGetGitRemotes.mockResolvedValue({
      remotes: [
        remote({ working: { status: "unknown", ahead: null, behind: null } }),
      ],
      working_branch: "dev",
    })
    render(<RemotePushControl pendingSaveCount={0} />)
    await waitFor(() => expect(screen.getByTestId("git-push-aheadbehind")).toHaveTextContent("?"))
  })

  it("surfaces a behind ledger - newer saves on the remote (the two-machine signal)", async () => {
    mockGetGitRemotes.mockResolvedValue({
      remotes: [
        remote({
          working: { status: "synced", ahead: 0, behind: 0 },
          ledger: { status: "behind", ahead: 0, behind: 2 },
        }),
      ],
      working_branch: "dev",
    })
    render(<RemotePushControl pendingSaveCount={0} />)
    await waitFor(() =>
      expect(screen.getByTestId("git-push-ledger-status")).toHaveTextContent("2 saves"),
    )
  })

  it("surfaces a forked ledger - diverged save history", async () => {
    mockGetGitRemotes.mockResolvedValue({
      remotes: [
        remote({
          working: { status: "synced", ahead: 0, behind: 0 },
          ledger: { status: "diverged", ahead: 1, behind: 2 },
        }),
      ],
      working_branch: "dev",
    })
    render(<RemotePushControl pendingSaveCount={0} />)
    await waitFor(() =>
      expect(screen.getByTestId("git-push-ledger-status")).toHaveTextContent("forked"),
    )
  })

  it("shows the honest fork modal on a 409 rejection - never a dead-end (M7)", async () => {
    mockGetGitRemotes.mockResolvedValue({ remotes: [remote()], working_branch: "dev" })
    const rejection = {
      status: "rejected_diverged",
      remote: "origin",
      working: { status: "diverged", ahead: 1, behind: 2 },
      ledger: { status: "ahead", ahead: 1, behind: 0 },
      message:
        "The working branch on 'origin' changed since you last synced. " +
        "haute never force-pushes - your local work is safe.",
      is_rewrite: false,
    }
    mockGitPush.mockRejectedValue(
      new ApiError("HTTP 409", 409, JSON.stringify({ detail: rejection }), { detail: rejection }),
    )
    render(<RemotePushControl pendingSaveCount={0} />)
    await waitFor(() => expect(screen.getByTestId("git-push-button")).toBeEnabled())
    fireEvent.click(screen.getByTestId("git-push-button"))
    await waitFor(() => expect(screen.getByTestId("git-push-rejected")).toBeInTheDocument())
    expect(screen.getByTestId("git-push-rejected")).toHaveTextContent("never force-pushes")
    // Both legs are listed so the user sees which one forked.
    expect(screen.getAllByTestId("git-push-rejected-leg")).toHaveLength(2)
    fireEvent.click(screen.getByTestId("git-push-rejected-dismiss"))
    await waitFor(() =>
      expect(screen.queryByTestId("git-push-rejected")).not.toBeInTheDocument(),
    )
  })

  it("falls back to a toast when a non-409 push error occurs", async () => {
    mockGetGitRemotes.mockResolvedValue({ remotes: [remote()], working_branch: "dev" })
    mockGitPush.mockRejectedValue(new ApiError("HTTP 500", 500, "server boom"))
    render(<RemotePushControl pendingSaveCount={0} />)
    await waitFor(() => expect(screen.getByTestId("git-push-button")).toBeEnabled())
    fireEvent.click(screen.getByTestId("git-push-button"))
    await waitFor(() => expect(mockGitPush).toHaveBeenCalled())
    expect(screen.queryByTestId("git-push-rejected")).not.toBeInTheDocument()
  })

  it("reads the readiness again after a refused push, so an interrupted take-in shows Retry", async () => {
    // Second branch review P04-2: the take-in of CI's lock before the push stopped part-way,
    // and the Push is refused naming it; the toolbar's Unfinished comes from the readiness.
    const stopped = "Bringing in the package lock CI made stopped part-way. Choose Retry first."
    mockGetGitRemotes.mockResolvedValue({ remotes: [remote()], working_branch: "dev" })
    mockGitPush.mockRejectedValue(new ApiError(stopped, 400, stopped))
    mockGetWorkingBranch.mockResolvedValue(
      makeGitWorkingBranch({
        working_branch: "dev",
        state: "interrupted",
        errors: ["Bringing in the package lock CI made stopped part-way: uv.lock."],
      }),
    )
    render(<RemotePushControl pendingSaveCount={0} />)
    await waitFor(() => expect(screen.getByTestId("git-push-button")).toBeEnabled())
    mockGetWorkingBranch.mockClear()

    fireEvent.click(screen.getByTestId("git-push-button"))

    await waitFor(() => expect(mockAddToast).toHaveBeenCalledWith("error", `Push failed: ${stopped}`))
    await waitFor(() => expect(mockGetWorkingBranch).toHaveBeenCalled())
    await waitFor(() => expect(useGitStore.getState().status?.state).toBe("interrupted"))
  })

  it("offers Catch up when a leg is behind-clean and fast-forwards on click (D1/D2)", async () => {
    mockGetGitRemotes.mockResolvedValue({
      remotes: [
        remote({
          working: { status: "behind", ahead: 0, behind: 1 },
          ledger: { status: "behind", ahead: 0, behind: 1 },
        }),
      ],
      working_branch: "dev",
    })
    render(<RemotePushControl pendingSaveCount={0} />)
    await waitFor(() => expect(screen.getByTestId("git-catch-up-button")).toBeInTheDocument())
    fireEvent.click(screen.getByTestId("git-catch-up-button"))
    await waitFor(() => expect(mockFastForward).toHaveBeenCalledWith("origin"))
  })

  it("does NOT offer Catch up when a leg is diverged (forked, not behind-clean)", async () => {
    mockGetGitRemotes.mockResolvedValue({
      remotes: [
        remote({
          working: { status: "diverged", ahead: 1, behind: 1 },
          ledger: { status: "diverged", ahead: 1, behind: 1 },
        }),
      ],
      working_branch: "dev",
    })
    render(<RemotePushControl pendingSaveCount={0} />)
    // Wait for a post-load signal (the ahead/behind badge) — pre-load the
    // absence assertion passes vacuously, before Catch up could ever render.
    await waitFor(() => expect(screen.getByTestId("git-push-aheadbehind")).toBeInTheDocument())
    expect(screen.queryByTestId("git-catch-up-button")).not.toBeInTheDocument()
  })

  it("rejection modal offers Catch up for a behind-only fork", async () => {
    mockGetGitRemotes.mockResolvedValue({ remotes: [remote()], working_branch: "dev" })
    const rejection = {
      status: "rejected_diverged",
      remote: "origin",
      working: { status: "behind", ahead: 0, behind: 2 },
      ledger: { status: "behind", ahead: 0, behind: 2 },
      message: "behind 'origin' - never force-pushes.",
      is_rewrite: false,
    }
    mockGitPush.mockRejectedValue(
      new ApiError("HTTP 409", 409, JSON.stringify({ detail: rejection }), { detail: rejection }),
    )
    render(<RemotePushControl pendingSaveCount={0} />)
    await waitFor(() => expect(screen.getByTestId("git-push-button")).toBeEnabled())
    fireEvent.click(screen.getByTestId("git-push-button"))
    await waitFor(() => expect(screen.getByTestId("git-push-rejected-catch-up")).toBeInTheDocument())
    fireEvent.click(screen.getByTestId("git-push-rejected-catch-up"))
    await waitFor(() => expect(mockFastForward).toHaveBeenCalledWith("origin"))
  })

  it("diverged fork offers Spin off a copy (branch-away), not Catch up (M3)", async () => {
    mockGetGitRemotes.mockResolvedValue({ remotes: [remote()], working_branch: "dev" })
    const rejection = {
      status: "rejected_diverged",
      remote: "origin",
      working: { status: "diverged", ahead: 1, behind: 2 },
      ledger: { status: "diverged", ahead: 1, behind: 2 },
      message: "forked 'origin' - never force-pushes.",
      is_rewrite: false,
    }
    mockGitPush.mockRejectedValue(
      new ApiError("HTTP 409", 409, JSON.stringify({ detail: rejection }), { detail: rejection }),
    )
    render(<RemotePushControl pendingSaveCount={0} />)
    await waitFor(() => expect(screen.getByTestId("git-push-button")).toBeEnabled())
    fireEvent.click(screen.getByTestId("git-push-button"))
    await waitFor(() => expect(screen.getByTestId("git-push-rejected")).toBeInTheDocument())
    expect(screen.queryByTestId("git-push-rejected-catch-up")).not.toBeInTheDocument()
    fireEvent.click(screen.getByTestId("git-push-rejected-branch-away"))
    await waitFor(() => expect(mockBranchAway).toHaveBeenCalledWith("origin"))
  })

  it("shows a distinct 'history rewritten' heading for a rewrite fork (X3)", async () => {
    mockGetGitRemotes.mockResolvedValue({ remotes: [remote()], working_branch: "dev" })
    const rejection = {
      status: "rejected_diverged",
      remote: "origin",
      working: { status: "diverged", ahead: 1, behind: 1 },
      ledger: { status: "diverged", ahead: 1, behind: 1 },
      message: "history was rewritten - a person needs to reconcile.",
      is_rewrite: true,
    }
    mockGitPush.mockRejectedValue(
      new ApiError("HTTP 409", 409, JSON.stringify({ detail: rejection }), { detail: rejection }),
    )
    render(<RemotePushControl pendingSaveCount={0} />)
    await waitFor(() => expect(screen.getByTestId("git-push-button")).toBeEnabled())
    fireEvent.click(screen.getByTestId("git-push-button"))
    await waitFor(() =>
      expect(screen.getByTestId("git-push-rejected-heading")).toHaveTextContent("rewritten"),
    )
    // A rewrite is still escapable via branch-away (preserves local work).
    expect(screen.getByTestId("git-push-rejected-branch-away")).toBeInTheDocument()
  })

  it("shows no ledger chip when the save history is in sync", async () => {
    mockGetGitRemotes.mockResolvedValue({
      remotes: [
        remote({ working: { status: "synced", ahead: 0, behind: 0 }, ledger: { status: "synced", ahead: 0, behind: 0 } }),
      ],
      working_branch: "dev",
    })
    render(<RemotePushControl pendingSaveCount={0} />)
    await waitFor(() => expect(screen.getByTestId("git-push-aheadbehind")).toBeInTheDocument())
    expect(screen.queryByTestId("git-push-ledger-status")).not.toBeInTheDocument()
  })

  describe("the deploy's secrets", () => {
    const pushed = (over: Record<string, unknown> = {}) => ({
      remote: "origin",
      working_branch: "dev",
      ledger_branch: "dev-save",
      pushed_refs: ["dev", "dev-save"],
      default_branch: "main",
      bootstrapped_default: false,
      ci_secrets: null,
      ...over,
    })
    const secrets = (over: Record<string, unknown> = {}) => ({
      repository: "acme/motor",
      state: "ready",
      missing: [],
      newly_set: [],
      problem: null,
      ...over,
    })
    const missingTwo = secrets({
      state: "missing",
      missing: ["DATABRICKS_RATING_HOST", "DATABRICKS_RATING_TOKEN"],
    })

    async function pushOnce() {
      await waitFor(() => expect(screen.getByTestId("git-push-button")).toBeEnabled())
      fireEvent.click(screen.getByTestId("git-push-button"))
      await waitFor(() => expect(mockGitPush).toHaveBeenCalled())
    }

    beforeEach(() => {
      mockGetGitRemotes.mockResolvedValue({ remotes: [remote()], working_branch: "dev" })
    })

    it("toasts the secrets a first publication set", async () => {
      mockGitPush.mockResolvedValue(
        pushed({
          bootstrapped_default: true,
          pushed_refs: ["main", "dev", "dev-save"],
          ci_secrets: secrets({ newly_set: ["DATABRICKS_RATING_HOST", "DATABRICKS_RATING_TOKEN"] }),
        }),
      )
      render(<RemotePushControl pendingSaveCount={0} />)
      await pushOnce()

      await waitFor(() =>
        expect(mockAddToast).toHaveBeenCalledWith(
          "success",
          "Set 2 deploy secrets on acme/motor from .env",
        ),
      )
      expect(screen.queryByTestId("git-ci-secrets-missing")).not.toBeInTheDocument()
    })

    it("warns with a first publication's problem and offers Set from .env", async () => {
      mockGitPush.mockResolvedValue(
        pushed({
          bootstrapped_default: true,
          ci_secrets: { ...missingTwo, problem: "Still .env.example's placeholder: X." },
        }),
      )
      render(<RemotePushControl pendingSaveCount={0} />)
      await pushOnce()

      await waitFor(() =>
        expect(mockAddToast).toHaveBeenCalledWith(
          "warning",
          "Couldn't set the deploy's secrets on acme/motor: Still .env.example's placeholder: X.",
        ),
      )
      expect(screen.getByTestId("git-ci-secrets-missing")).toHaveTextContent(
        "2 deploy secrets missing on GitHub",
      )
      expect(
        screen.getByRole("tooltip", { name: "DATABRICKS_RATING_HOST, DATABRICKS_RATING_TOKEN" }),
      ).toBeInTheDocument()
    })

    it("warns when a first publication could not read the secrets", async () => {
      const problem = "The GitHub CLI (gh) is not installed."
      mockGitPush.mockResolvedValue(
        pushed({ bootstrapped_default: true, ci_secrets: secrets({ state: "unknown", problem }) }),
      )
      render(<RemotePushControl pendingSaveCount={0} />)
      await pushOnce()

      await waitFor(() =>
        expect(mockAddToast).toHaveBeenCalledWith(
          "warning",
          `Couldn't set the deploy's secrets on acme/motor: ${problem}`,
        ),
      )
      expect(screen.queryByTestId("git-ci-secrets-missing")).not.toBeInTheDocument()
    })

    it("says nothing when a later Push cannot read the secrets", async () => {
      mockGitPush.mockResolvedValue(
        pushed({ ci_secrets: secrets({ state: "unknown", problem: "HTTP 403: no admin rights" }) }),
      )
      render(<RemotePushControl pendingSaveCount={0} />)
      await pushOnce()

      await waitFor(() =>
        expect(mockAddToast).toHaveBeenCalledWith("success", "Pushed 2 branches to origin"),
      )
      expect(mockAddToast).toHaveBeenCalledTimes(1)
      expect(screen.queryByTestId("git-ci-secrets-missing")).not.toBeInTheDocument()
    })

    it("shows the missing secrets only while their remote is selected", async () => {
      mockGetGitRemotes.mockResolvedValue({
        remotes: [remote({ name: "origin" }), remote({ name: "backup" })],
        working_branch: "dev",
      })
      mockGitPush.mockResolvedValue(pushed({ ci_secrets: missingTwo }))
      render(<RemotePushControl pendingSaveCount={0} />)
      await waitFor(() => expect(screen.getByRole("option", { name: /backup/ })).toBeInTheDocument())
      fireEvent.change(screen.getByTestId("git-push-remote"), { target: { value: "origin" } })
      await pushOnce()

      await waitFor(() => expect(screen.getByTestId("git-ci-secrets-missing")).toBeInTheDocument())
      fireEvent.change(screen.getByTestId("git-push-remote"), { target: { value: "backup" } })
      expect(screen.queryByTestId("git-ci-secrets-missing")).not.toBeInTheDocument()
      fireEvent.change(screen.getByTestId("git-push-remote"), { target: { value: "origin" } })
      expect(screen.getByTestId("git-ci-secrets-missing")).toBeInTheDocument()
    })

    it("Set from .env sets the selected remote's secrets and clears the line", async () => {
      mockGitPush.mockResolvedValue(pushed({ ci_secrets: missingTwo }))
      mockSetCiSecrets.mockResolvedValue(
        secrets({ newly_set: ["DATABRICKS_RATING_HOST", "DATABRICKS_RATING_TOKEN"] }),
      )
      render(<RemotePushControl pendingSaveCount={0} />)
      await pushOnce()
      await waitFor(() => expect(screen.getByTestId("git-ci-secrets-set")).toBeEnabled())

      fireEvent.click(screen.getByTestId("git-ci-secrets-set"))

      await waitFor(() =>
        expect(mockAddToast).toHaveBeenCalledWith(
          "success",
          "Set 2 deploy secrets on acme/motor from .env",
        ),
      )
      expect(mockSetCiSecrets).toHaveBeenCalledWith("origin")
      expect(screen.queryByTestId("git-ci-secrets-missing")).not.toBeInTheDocument()
    })

    it("keeps the line and toasts the error when Set from .env fails", async () => {
      mockGitPush.mockResolvedValue(pushed({ ci_secrets: missingTwo }))
      mockSetCiSecrets.mockRejectedValue(new Error("Still .env.example's placeholder: X."))
      render(<RemotePushControl pendingSaveCount={0} />)
      await pushOnce()
      await waitFor(() => expect(screen.getByTestId("git-ci-secrets-set")).toBeEnabled())

      fireEvent.click(screen.getByTestId("git-ci-secrets-set"))

      await waitFor(() =>
        expect(mockAddToast).toHaveBeenCalledWith(
          "error",
          "Couldn't set the deploy's secrets: Still .env.example's placeholder: X.",
        ),
      )
      expect(screen.getByTestId("git-ci-secrets-set")).toBeEnabled()
      expect(screen.getByTestId("git-ci-secrets-missing")).toBeInTheDocument()
    })

    it("clears the line when a later Push reports none missing", async () => {
      mockGitPush
        .mockResolvedValueOnce(pushed({ ci_secrets: missingTwo }))
        .mockResolvedValueOnce(pushed({ ci_secrets: secrets() }))
      render(<RemotePushControl pendingSaveCount={0} />)
      await pushOnce()
      await waitFor(() => expect(screen.getByTestId("git-ci-secrets-missing")).toBeInTheDocument())

      fireEvent.click(screen.getByTestId("git-push-button"))

      await waitFor(() =>
        expect(screen.queryByTestId("git-ci-secrets-missing")).not.toBeInTheDocument(),
      )
      expect(mockGitPush).toHaveBeenCalledTimes(2)
    })
  })

  describe("the Azure DevOps pipeline", () => {
    const repository = "acme/Pricing Models/motor"
    const pushed = (over: Record<string, unknown> = {}) => ({
      remote: "origin",
      working_branch: "dev",
      ledger_branch: "dev-save",
      pushed_refs: ["dev", "dev-save"],
      default_branch: "main",
      bootstrapped_default: false,
      ci_secrets: null,
      ci_pipeline: null,
      ...over,
    })
    const pipeline = (over: Record<string, unknown> = {}) => ({
      repository,
      state: "ready",
      missing: [],
      created: [],
      problem: null,
      ...over,
    })
    const refused = `Pull requests into main are not checked on ${repository}: the policy that runs motor on them could not be made: Azure DevOps answered HTTP 403: TF401027.`
    const noPolicy = pipeline({
      state: "missing",
      missing: ["policy"],
      created: ["pipeline"],
      problem: refused,
    })

    async function pushOnce() {
      await waitFor(() => expect(screen.getByTestId("git-push-button")).toBeEnabled())
      fireEvent.click(screen.getByTestId("git-push-button"))
      await waitFor(() => expect(mockGitPush).toHaveBeenCalled())
    }

    beforeEach(() => {
      mockGetGitRemotes.mockResolvedValue({ remotes: [remote()], working_branch: "dev" })
    })

    it("toasts the pull request check a Push made, and shows no line", async () => {
      mockGitPush.mockResolvedValue(
        pushed({ ci_pipeline: pipeline({ created: ["pipeline", "policy"] }) }),
      )
      render(<RemotePushControl pendingSaveCount={0} />)
      await pushOnce()

      await waitFor(() =>
        expect(mockAddToast).toHaveBeenCalledWith(
          "success",
          `Pull requests are now checked on ${repository}`,
        ),
      )
      expect(screen.queryByTestId("git-ci-pipeline-unchecked")).not.toBeInTheDocument()
    })

    it("says nothing of a repository that already checks pull requests", async () => {
      mockGitPush.mockResolvedValue(pushed({ ci_pipeline: pipeline() }))
      render(<RemotePushControl pendingSaveCount={0} />)
      await pushOnce()

      await waitFor(() =>
        expect(mockAddToast).toHaveBeenCalledWith("success", "Pushed 2 branches to origin"),
      )
      expect(mockAddToast).toHaveBeenCalledTimes(1)
      expect(screen.queryByTestId("git-ci-pipeline-unchecked")).not.toBeInTheDocument()
    })

    it("shows that pull requests are not checked, with the reason, and no toast", async () => {
      mockGitPush.mockResolvedValue(pushed({ ci_pipeline: noPolicy }))
      render(<RemotePushControl pendingSaveCount={0} />)
      await pushOnce()

      await waitFor(() =>
        expect(screen.getByTestId("git-ci-pipeline-unchecked")).toHaveTextContent(
          "Pull requests not checked on Azure DevOps",
        ),
      )
      expect(screen.getByRole("tooltip", { name: refused })).toBeInTheDocument()
      expect(mockAddToast).toHaveBeenCalledTimes(1)
      expect(mockAddToast).toHaveBeenCalledWith("success", "Pushed 2 branches to origin")
    })

    it("shows that the checks could not be confirmed when Azure DevOps was not read", async () => {
      const problem = "The Azure CLI (az) is not installed."
      mockGitPush.mockResolvedValue(
        pushed({ ci_pipeline: pipeline({ state: "unknown", problem }) }),
      )
      render(<RemotePushControl pendingSaveCount={0} />)
      await pushOnce()

      await waitFor(() =>
        expect(screen.getByTestId("git-ci-pipeline-unchecked")).toHaveTextContent(
          "Pull request checks not confirmed on Azure DevOps",
        ),
      )
      expect(screen.getByRole("tooltip", { name: problem })).toBeInTheDocument()
      expect(mockAddToast).toHaveBeenCalledTimes(1)
    })

    it("shows the line only while its remote is selected", async () => {
      mockGetGitRemotes.mockResolvedValue({
        remotes: [remote({ name: "origin" }), remote({ name: "backup" })],
        working_branch: "dev",
      })
      mockGitPush.mockResolvedValue(pushed({ ci_pipeline: noPolicy }))
      render(<RemotePushControl pendingSaveCount={0} />)
      await waitFor(() => expect(screen.getByRole("option", { name: /backup/ })).toBeInTheDocument())
      fireEvent.change(screen.getByTestId("git-push-remote"), { target: { value: "origin" } })
      await pushOnce()

      await waitFor(() =>
        expect(screen.getByTestId("git-ci-pipeline-unchecked")).toBeInTheDocument(),
      )
      fireEvent.change(screen.getByTestId("git-push-remote"), { target: { value: "backup" } })
      expect(screen.queryByTestId("git-ci-pipeline-unchecked")).not.toBeInTheDocument()
      fireEvent.change(screen.getByTestId("git-push-remote"), { target: { value: "origin" } })
      expect(screen.getByTestId("git-ci-pipeline-unchecked")).toBeInTheDocument()
    })

    it("clears the line when a later Push finds pull requests checked", async () => {
      mockGitPush
        .mockResolvedValueOnce(pushed({ ci_pipeline: noPolicy }))
        .mockResolvedValueOnce(pushed({ ci_pipeline: pipeline() }))
      render(<RemotePushControl pendingSaveCount={0} />)
      await pushOnce()
      await waitFor(() =>
        expect(screen.getByTestId("git-ci-pipeline-unchecked")).toBeInTheDocument(),
      )

      fireEvent.click(screen.getByTestId("git-push-button"))

      await waitFor(() =>
        expect(screen.queryByTestId("git-ci-pipeline-unchecked")).not.toBeInTheDocument(),
      )
      expect(mockGitPush).toHaveBeenCalledTimes(2)
    })
  })

  // A project whose computers bar uv: CI makes its package lock, and Push brings it in.
  describe("the package lock CI made", () => {
    const pushed = (over: Record<string, unknown> = {}) => ({
      remote: "origin",
      working_branch: "dev",
      ledger_branch: "dev-save",
      pushed_refs: ["dev", "dev-save"],
      default_branch: "main",
      bootstrapped_default: false,
      ci_secrets: null,
      ci_pipeline: null,
      package_lock: null,
      ...over,
    })

    async function pushOnce() {
      await waitFor(() => expect(screen.getByTestId("git-push-button")).toBeEnabled())
      fireEvent.click(screen.getByTestId("git-push-button"))
      await waitFor(() => expect(mockGitPush).toHaveBeenCalled())
    }

    beforeEach(() => {
      mockGetGitRemotes.mockResolvedValue({ remotes: [remote()], working_branch: "dev" })
    })

    it("says a lock it committed went with the push", async () => {
      mockGitPush.mockResolvedValue(pushed({ package_lock: { state: "committed" } }))
      render(<RemotePushControl pendingSaveCount={0} />)
      await pushOnce()

      await waitFor(() =>
        expect(mockAddToast).toHaveBeenCalledWith(
          "success",
          "Brought in the package lock CI made, committed and pushed it",
        ),
      )
    })

    it("says a lock it saved goes with the next commit", async () => {
      mockGitPush.mockResolvedValue(pushed({ package_lock: { state: "saved" } }))
      render(<RemotePushControl pendingSaveCount={0} />)
      await pushOnce()

      await waitFor(() =>
        expect(mockAddToast).toHaveBeenCalledWith(
          "info",
          "Brought in the package lock CI made as a save: it goes with your next commit",
        ),
      )
    })

    it("says nothing of a lock when none was brought in", async () => {
      mockGitPush.mockResolvedValue(pushed())
      render(<RemotePushControl pendingSaveCount={0} />)
      await pushOnce()

      await waitFor(() =>
        expect(mockAddToast).toHaveBeenCalledWith("success", "Pushed 2 branches to origin"),
      )
      expect(mockAddToast).not.toHaveBeenCalledWith(
        expect.anything(),
        expect.stringContaining("package lock"),
      )
    })

    it("warns of a lock it did not take, with the reason, after the push's own toast", async () => {
      const reason = "Git holds no sign-in for github.com to read the repository's workflow runs with: press Sign in, then Push again."
      mockGitPush.mockResolvedValue(pushed({ package_lock: { state: "not-taken", reason } }))
      render(<RemotePushControl pendingSaveCount={0} />)
      await pushOnce()

      const warning = `The package lock CI made wasn't brought in: ${reason}`
      await waitFor(() => expect(mockAddToast).toHaveBeenCalledWith("warning", warning))
      const said = mockAddToast.mock.calls.map((call) => call[1])
      expect(said.indexOf("Pushed 2 branches to origin")).toBeLessThan(said.indexOf(warning))
      expect(said.indexOf("Pushed 2 branches to origin")).toBeGreaterThanOrEqual(0)
    })

    it("says what is awaited where the Push itself started CI's Package lock run", async () => {
      // Azure DevOps: no push starts a run for a working branch, so the Push does.
      const reason = "Push started CI's Package lock run (run 12 of acme/Pricing/marine). Push again once it has finished, in a few minutes, to bring the lock in."
      mockGitPush.mockResolvedValue(pushed({ package_lock: { state: "pending", reason } }))
      render(<RemotePushControl pendingSaveCount={0} />)
      await pushOnce()

      await waitFor(() => expect(mockAddToast).toHaveBeenCalledWith("info", reason))
      expect(mockAddToast).not.toHaveBeenCalledWith("warning", expect.anything())
    })
  })

  // Catch up and Spin off a copy rewrite the project's files from the remote: like a
  // switch, they ask first about unsaved edits in the canvas or the workbench's form.
  describe("unsaved edits before Catch up and Spin off a copy", () => {
    const behind = { status: "behind", ahead: 0, behind: 2 }
    const diverged = { status: "diverged", ahead: 1, behind: 2 }
    const rejectPushWith = (leg: typeof behind) => {
      const rejection = {
        status: "rejected_diverged",
        remote: "origin",
        working: leg,
        ledger: leg,
        message: "origin has changed - haute never force-pushes.",
        is_rewrite: false,
      }
      mockGetGitRemotes.mockResolvedValue({ remotes: [remote()], working_branch: "dev" })
      mockGitPush.mockRejectedValue(
        new ApiError("HTTP 409", 409, JSON.stringify({ detail: rejection }), { detail: rejection }),
      )
    }
    const pushToTheDialog = async () => {
      await waitFor(() => expect(screen.getByTestId("git-push-button")).toBeEnabled())
      fireEvent.click(screen.getByTestId("git-push-button"))
    }
    const CATCH_UP = "Save them before catching up? Catching up replaces the project's files with origin's."
    const SPIN_OFF =
      "Save them before spinning off a copy? Spinning off sets your version aside and replaces the project's files with origin's."

    // Each way in: how it is set up and clicked, the request it sends, its question, and
    // whether the question sits inside the rejection dialog.
    const ways = [
      {
        name: "the standalone Catch up",
        question: CATCH_UP,
        request: mockFastForward,
        inDialog: false,
        setUp: () =>
          mockGetGitRemotes.mockResolvedValue({
            remotes: [remote({ working: behind, ledger: behind })],
            working_branch: "dev",
          }),
        click: async () => {
          fireEvent.click(await screen.findByTestId("git-catch-up-button"))
        },
      },
      {
        name: "the rejection dialog's Catch up",
        question: CATCH_UP,
        request: mockFastForward,
        inDialog: true,
        setUp: () => rejectPushWith(behind),
        click: async () => {
          await pushToTheDialog()
          fireEvent.click(await screen.findByTestId("git-push-rejected-catch-up"))
        },
      },
      {
        name: "the rejection dialog's Spin off a copy",
        question: SPIN_OFF,
        request: mockBranchAway,
        inDialog: true,
        setUp: () => rejectPushWith(diverged),
        click: async () => {
          await pushToTheDialog()
          fireEvent.click(await screen.findByTestId("git-push-rejected-branch-away"))
        },
      },
    ]

    afterEach(() => {
      useGraphStore.getState().resetForTests()
      useWorkbenchStore.setState({ formDirty: false, formEdits: null })
      useWorkbenchFormStore.setState({ reload: useWorkbenchFormStore.getInitialState().reload })
    })

    describe.each(ways)("$name with unsaved canvas edits", ({ question, request, inDialog, setUp, click }) => {
      beforeEach(() => {
        setUp()
        useGraphStore.setState({ dirty: true })
      })

      it("asks first, naming the remote whose files replace the project's, and Cancel sends nothing", async () => {
        render(<RemotePushControl pendingSaveCount={0} onSave={vi.fn()} />)
        await click()

        const confirm = await screen.findByTestId("git-navigation-confirm")
        expect(confirm).toHaveTextContent(`You have unsaved changes. ${question}`)
        if (inDialog) {
          expect(within(screen.getByTestId("git-push-rejected")).getByTestId("git-navigation-confirm")).toBe(confirm)
        }
        fireEvent.click(screen.getByTestId("git-navigation-cancel"))
        expect(screen.queryByTestId("git-navigation-confirm")).not.toBeInTheDocument()
        expect(request).not.toHaveBeenCalled()
      })

      it("Discard sends it, then drops the canvas's and the form's edits and reads the branch again", async () => {
        const reload = vi.fn(async () => {})
        useWorkbenchFormStore.setState({ reload })
        useWorkbenchStore.setState({ formDirty: true })
        const historyNonce = useGitStore.getState().historyNonce
        render(<RemotePushControl pendingSaveCount={0} onSave={vi.fn()} />)
        await click()

        fireEvent.click(await screen.findByTestId("git-navigation-discard"))
        await waitFor(() => expect(request).toHaveBeenCalledWith("origin"))
        await waitFor(() => expect(reload).toHaveBeenCalledOnce())
        expect(useGraphStore.getState().dirty).toBe(false)
        await waitFor(() => expect(useGitStore.getState().historyNonce).toBe(historyNonce + 1))
        expect(mockGetWorkingBranch).toHaveBeenCalled()
      })

      it("Save first saves, and only then sends it", async () => {
        const onSave = vi.fn(async () => {
          expect(request).not.toHaveBeenCalled()
          return true
        })
        render(<RemotePushControl pendingSaveCount={0} onSave={onSave} />)
        await click()

        fireEvent.click(await screen.findByTestId("git-navigation-save"))
        await waitFor(() => expect(request).toHaveBeenCalledWith("origin"))
        expect(onSave).toHaveBeenCalledOnce()
      })

      it("keeps every unsaved edit when one was made while it ran", async () => {
        const reload = vi.fn(async () => {})
        useWorkbenchFormStore.setState({ reload })
        useWorkbenchStore.setState({ formDirty: true })
        useGraphStore.getState().loadGraphSnapshot({ nodes: [makeNode("step", "ratingStep")], edges: [], preamble: "", submodels: {} })
        useGraphStore.getState().setNodes((nodes) => nodes.map((node) => ({ ...node, data: { ...node.data, label: "Default 1.2" } })))
        let answered: (value: unknown) => void = () => {}
        request.mockReturnValueOnce(new Promise((resolve) => (answered = resolve)))
        render(<RemotePushControl pendingSaveCount={0} onSave={vi.fn()} />)
        await click()
        fireEvent.click(await screen.findByTestId("git-navigation-discard"))
        await waitFor(() => expect(request).toHaveBeenCalledWith("origin"))

        // The Git panel is no concern of the edit: the Default is set while the answer waits.
        useGraphStore.getState().setNodes((nodes) => nodes.map((node) => ({ ...node, data: { ...node.data, label: "Default 1.5" } })))
        await act(async () => answered({ remote: "origin", fast_forwarded: ["dev"], labels_added: [], set_aside_as: "dev-aside" }))

        expect(useGraphStore.getState().nodes[0].data.label).toBe("Default 1.5")
        expect(useGraphStore.getState().dirty).toBe(true)
        expect(reload).not.toHaveBeenCalled()
      })

      it("says what it did, and reads the branch again, when an edit is made while the form reads again", async () => {
        let reread: () => void = () => {}
        const reload = vi.fn(() => new Promise<void>((resolve) => (reread = resolve)))
        useWorkbenchFormStore.setState({ reload })
        useWorkbenchStore.setState({ formDirty: true })
        useGraphStore.getState().loadGraphSnapshot({ nodes: [makeNode("step", "ratingStep")], edges: [], preamble: "", submodels: {} })
        useGraphStore.setState({ dirty: true })
        const historyNonce = useGitStore.getState().historyNonce
        render(<RemotePushControl pendingSaveCount={0} onSave={vi.fn()} />)
        await click()
        fireEvent.click(await screen.findByTestId("git-navigation-discard"))
        await waitFor(() => expect(reload).toHaveBeenCalledOnce())

        // Git has moved the files; the canvas, as the remote's, is edited before the form is read.
        useGraphStore.getState().setNodes((nodes) => nodes.map((node) => ({ ...node, data: { ...node.data, label: "Default 1.5" } })))
        await act(async () => reread())

        await waitFor(() => expect(useGitStore.getState().historyNonce).toBe(historyNonce + 1))
        expect(mockAddToast).toHaveBeenCalledWith("success", expect.any(String))
        expect(useGraphStore.getState().nodes[0].data.label).toBe("Default 1.5")
      })

      it("keeps the edits when it fails", async () => {
        request.mockRejectedValueOnce(new Error("ref locked on remote"))
        render(<RemotePushControl pendingSaveCount={0} onSave={vi.fn()} />)
        await click()

        fireEvent.click(await screen.findByTestId("git-navigation-discard"))
        await waitFor(() =>
          expect(mockAddToast).toHaveBeenCalledWith("error", expect.stringContaining("ref locked on remote")),
        )
        expect(useGraphStore.getState().dirty).toBe(true)
      })
    })

    it("drops the form's edits chosen over when the canvas, as saved, takes the remote's document before the answer", async () => {
      ways[0].setUp()
      const reload = vi.fn(async () => {})
      useWorkbenchFormStore.setState({ reload })
      useWorkbenchStore.setState({ formDirty: true, formEdits: { edited: true } })
      let answered: (value: unknown) => void = () => {}
      mockFastForward.mockReturnValueOnce(new Promise((resolve) => (answered = resolve)))
      render(<RemotePushControl pendingSaveCount={0} onSave={vi.fn()} />)
      await ways[0].click()
      fireEvent.click(await screen.findByTestId("git-navigation-discard"))
      await waitFor(() => expect(mockFastForward).toHaveBeenCalledWith("origin"))

      // Live sync brings the caught-up document to the canvas, which has no unsaved edits.
      useGraphStore.getState().loadGraphSnapshot({ nodes: [makeNode("step", "ratingStep")], edges: [], preamble: "", submodels: {} })
      await act(async () => answered({ remote: "origin", fast_forwarded: ["dev"], labels_added: [] }))

      await waitFor(() => expect(reload).toHaveBeenCalledOnce())
    })

    it("catches up at once, asking nothing, while the project is clean", async () => {
      ways[0].setUp()
      render(<RemotePushControl pendingSaveCount={0} onSave={vi.fn()} />)
      await ways[0].click()

      await waitFor(() => expect(mockFastForward).toHaveBeenCalledWith("origin"))
      expect(screen.queryByTestId("git-navigation-confirm")).not.toBeInTheDocument()
    })

    it("names the labels a catch-up brought alone, and keeps the canvas edits", async () => {
      ways[0].setUp()
      mockFastForward.mockResolvedValue({
        remote: "origin",
        working_branch: "dev",
        fast_forwarded: [],
        labels_added: ["2.0"],
      })
      useGraphStore.setState({ dirty: true })
      const historyNonce = useGitStore.getState().historyNonce
      render(<RemotePushControl pendingSaveCount={0} onSave={vi.fn()} />)
      await ways[0].click()
      fireEvent.click(await screen.findByTestId("git-navigation-discard"))

      await waitFor(() =>
        expect(mockAddToast).toHaveBeenCalledWith(
          "success",
          "Caught up - added version label 2.0 from origin",
        ),
      )
      // No file changed, so the edits chosen over are kept, and the history is read again.
      expect(useGraphStore.getState().dirty).toBe(true)
      await waitFor(() => expect(useGitStore.getState().historyNonce).toBe(historyNonce + 1))
    })

    it("closing the rejection dialog drops the question open in it", async () => {
      rejectPushWith(behind)
      useGraphStore.setState({ dirty: true })
      render(<RemotePushControl pendingSaveCount={0} onSave={vi.fn()} />)
      await ways[1].click()
      await screen.findByTestId("git-navigation-confirm")

      fireEvent.keyDown(document, { key: "Escape" })
      await waitFor(() => expect(screen.queryByTestId("git-push-rejected")).not.toBeInTheDocument())
      expect(screen.queryByTestId("git-navigation-confirm")).not.toBeInTheDocument()
      expect(mockFastForward).not.toHaveBeenCalled()
    })

    describe("with the selection moved to another remote", () => {
      const twoRemotes = (leg: typeof behind | null) =>
        mockGetGitRemotes.mockResolvedValue({
          remotes: [
            remote({ working: leg, ledger: leg }),
            remote({ name: "backup", url: "git@example.com:y.git", working: leg, ledger: leg }),
          ],
          working_branch: "dev",
        })
      const select = async (name: string) => {
        await waitFor(() => expect(screen.getByRole("option", { name: /backup/ })).toBeInTheDocument())
        fireEvent.change(screen.getByTestId("git-push-remote"), { target: { value: name } })
      }

      it.each([
        { action: "Catch up", leg: behind, button: "git-push-rejected-catch-up", request: mockFastForward, question: CATCH_UP },
        { action: "Spin off a copy", leg: diverged, button: "git-push-rejected-branch-away", request: mockBranchAway, question: SPIN_OFF },
      ])("the rejection dialog's $action acts on the remote that refused the push", async ({ leg, button, request, question }) => {
        twoRemotes(null)
        let refuse: (err: unknown) => void = () => {}
        mockGitPush.mockReturnValueOnce(new Promise((_, reject) => { refuse = reject }))
        useGraphStore.setState({ dirty: true })
        render(<RemotePushControl pendingSaveCount={0} onSave={vi.fn()} />)
        await select("origin")
        fireEvent.click(screen.getByTestId("git-push-button"))
        await select("backup")
        const rejection = {
          status: "rejected_diverged",
          remote: "origin",
          working: leg,
          ledger: leg,
          message: "origin has changed - haute never force-pushes.",
          is_rewrite: false,
        }
        refuse(new ApiError("HTTP 409", 409, JSON.stringify({ detail: rejection }), { detail: rejection }))

        fireEvent.click(await screen.findByTestId(button))
        expect(await screen.findByTestId("git-navigation-confirm")).toHaveTextContent(question)
        fireEvent.click(screen.getByTestId("git-navigation-discard"))
        await waitFor(() => expect(request).toHaveBeenCalledWith("origin"))
        expect(request).toHaveBeenCalledOnce()
      })

      it("drops the question the standalone Catch up left open about the previous remote", async () => {
        twoRemotes(behind)
        useGraphStore.setState({ dirty: true })
        render(<RemotePushControl pendingSaveCount={0} onSave={vi.fn()} />)
        await select("origin")
        fireEvent.click(await screen.findByTestId("git-catch-up-button"))
        expect(await screen.findByTestId("git-navigation-confirm")).toHaveTextContent(CATCH_UP)

        await select("backup")
        expect(screen.queryByTestId("git-navigation-confirm")).not.toBeInTheDocument()
        expect(mockFastForward).not.toHaveBeenCalled()
      })
    })

    it("starts neither Push nor Catch up while the other is running", async () => {
      ways[0].setUp()
      let pushed: (value: unknown) => void = () => {}
      mockGitPush.mockReturnValueOnce(new Promise((resolve) => { pushed = resolve }))
      mockFastForward.mockReturnValueOnce(new Promise(() => {}))
      render(<RemotePushControl pendingSaveCount={0} />)
      await waitFor(() => expect(screen.getByTestId("git-push-button")).toBeEnabled())

      fireEvent.click(screen.getByTestId("git-push-button"))
      await waitFor(() => expect(screen.getByTestId("git-catch-up-button")).toBeDisabled())
      pushed({ remote: "origin", working_branch: "dev", ledger_branch: "dev-save", pushed_refs: [], default_branch: "main", bootstrapped_default: false })
      await waitFor(() => expect(screen.getByTestId("git-catch-up-button")).toBeEnabled())

      fireEvent.click(screen.getByTestId("git-catch-up-button"))
      await waitFor(() => expect(screen.getByTestId("git-push-button")).toBeDisabled())
    })
  })
})

describe("RemotePushControl - error paths and catch-up matrix", () => {
  beforeEach(() => {
    vi.clearAllMocks()
    mockGetGitRemotes.mockResolvedValue({ remotes: [], working_branch: "dev" })
    mockGitPush.mockResolvedValue({
      remote: "origin",
      working_branch: "dev",
      ledger_branch: "dev-save",
      pushed_refs: ["dev", "dev-save"],
      default_branch: "main",
      bootstrapped_default: false,
    })
    mockFastForward.mockResolvedValue({
      remote: "origin",
      working_branch: "dev",
      fast_forwarded: ["dev", "dev-save"],
      labels_added: [],
    })
    mockBranchAway.mockResolvedValue({
      working_branch: "dev",
      set_aside_as: "dev-local-20260621",
    })
  })

  afterEach(cleanup)

  it("distinguishes a remote-list failure from a confirmed empty configuration", async () => {
    mockGetGitRemotes.mockRejectedValue(new Error("offline"))

    render(<RemotePushControl pendingSaveCount={0} />)

    expect(await screen.findByTestId("git-push-load-error")).toHaveTextContent(
      "Couldn't load remotes",
    )
    expect(screen.queryByTestId("git-push-no-remotes")).not.toBeInTheDocument()
  })

  it("keeps the rejection modal and last good remotes when its refresh fails", async () => {
    mockGetGitRemotes
      .mockResolvedValueOnce({ remotes: [remote()], working_branch: "dev" })
      .mockRejectedValueOnce(new Error("offline"))
    const rejection = {
      status: "rejected_diverged",
      remote: "origin",
      working: { status: "diverged", ahead: 1, behind: 2 },
      ledger: { status: "ahead", ahead: 1, behind: 0 },
      message: "The shared copy changed; local work is safe.",
      is_rewrite: false,
    }
    mockGitPush.mockRejectedValue(
      new ApiError("HTTP 409", 409, JSON.stringify({ detail: rejection }), { detail: rejection }),
    )
    render(<RemotePushControl pendingSaveCount={0} />)
    await waitFor(() => expect(screen.getByTestId("git-push-button")).toBeEnabled())
    fireEvent.click(screen.getByTestId("git-push-button"))

    expect(await screen.findByTestId("git-push-rejected")).toBeInTheDocument()
    expect(screen.getByTestId("git-push-remote")).toHaveValue("origin")
    expect(screen.getByTestId("git-push-load-error")).toHaveTextContent("refresh failed")
    expect(screen.queryByTestId("git-push-no-remotes")).not.toBeInTheDocument()
  })

  // ── catch-up (fast-forward) rejection / throw ────────────────────────────
  it("toasts 'Couldn't catch up' with the Error message when fast-forward throws", async () => {
    mockGetGitRemotes.mockResolvedValue({
      remotes: [
        remote({
          working: { status: "behind", ahead: 0, behind: 1 },
          ledger: { status: "behind", ahead: 0, behind: 1 },
        }),
      ],
      working_branch: "dev",
    })
    mockFastForward.mockRejectedValue(new Error("ref locked on remote"))
    render(<RemotePushControl pendingSaveCount={0} />)
    await waitFor(() => expect(screen.getByTestId("git-catch-up-button")).toBeInTheDocument())
    fireEvent.click(screen.getByTestId("git-catch-up-button"))
    await waitFor(() =>
      expect(mockAddToast).toHaveBeenCalledWith("error", "Couldn't catch up: ref locked on remote"),
    )
  })

  it("falls back to 'unknown error' when fast-forward rejects with a non-Error", async () => {
    mockGetGitRemotes.mockResolvedValue({
      remotes: [
        remote({
          working: { status: "behind", ahead: 0, behind: 1 },
          ledger: { status: "synced", ahead: 0, behind: 0 },
        }),
      ],
      working_branch: "dev",
    })
    mockFastForward.mockRejectedValue("boom")
    render(<RemotePushControl pendingSaveCount={0} />)
    await waitFor(() => expect(screen.getByTestId("git-catch-up-button")).toBeInTheDocument())
    fireEvent.click(screen.getByTestId("git-catch-up-button"))
    await waitFor(() =>
      expect(mockAddToast).toHaveBeenCalledWith("error", "Couldn't catch up: unknown error"),
    )
  })

  // ── branch-away (spin off a copy) rejection / throw ──────────────────────
  it("toasts 'Couldn't spin off a copy' with the Error message when branch-away throws", async () => {
    mockGetGitRemotes.mockResolvedValue({ remotes: [remote()], working_branch: "dev" })
    const rejection = {
      status: "rejected_diverged",
      remote: "origin",
      working: { status: "diverged", ahead: 1, behind: 2 },
      ledger: { status: "diverged", ahead: 1, behind: 2 },
      message: "forked 'origin' - never force-pushes.",
      is_rewrite: false,
    }
    mockGitPush.mockRejectedValue(
      new ApiError("HTTP 409", 409, JSON.stringify({ detail: rejection }), { detail: rejection }),
    )
    mockBranchAway.mockRejectedValue(new Error("worktree dirty"))
    render(<RemotePushControl pendingSaveCount={0} />)
    // Enabled implies the remotes have loaded AND the sole remote is selected;
    // clicking in that window would no-op on a disabled button.
    await waitFor(() => expect(screen.getByTestId("git-push-button")).toBeEnabled())
    fireEvent.click(screen.getByTestId("git-push-button"))
    await waitFor(() =>
      expect(screen.getByTestId("git-push-rejected-branch-away")).toBeInTheDocument(),
    )
    fireEvent.click(screen.getByTestId("git-push-rejected-branch-away"))
    await waitFor(() =>
      expect(mockAddToast).toHaveBeenCalledWith(
        "error",
        "Couldn't spin off a copy: worktree dirty",
      ),
    )
  })

  it("falls back to 'unknown error' when branch-away rejects with a non-Error", async () => {
    mockGetGitRemotes.mockResolvedValue({ remotes: [remote()], working_branch: "dev" })
    const rejection = {
      status: "rejected_diverged",
      remote: "origin",
      working: { status: "diverged", ahead: 1, behind: 2 },
      ledger: { status: "diverged", ahead: 1, behind: 2 },
      message: "forked 'origin' - never force-pushes.",
      is_rewrite: false,
    }
    mockGitPush.mockRejectedValue(
      new ApiError("HTTP 409", 409, JSON.stringify({ detail: rejection }), { detail: rejection }),
    )
    mockBranchAway.mockRejectedValue({ code: "EBUSY" })
    render(<RemotePushControl pendingSaveCount={0} />)
    // Enabled implies the remotes have loaded AND the sole remote is selected;
    // clicking in that window would no-op on a disabled button.
    await waitFor(() => expect(screen.getByTestId("git-push-button")).toBeEnabled())
    fireEvent.click(screen.getByTestId("git-push-button"))
    await waitFor(() =>
      expect(screen.getByTestId("git-push-rejected-branch-away")).toBeInTheDocument(),
    )
    fireEvent.click(screen.getByTestId("git-push-rejected-branch-away"))
    await waitFor(() =>
      expect(mockAddToast).toHaveBeenCalledWith(
        "error",
        "Couldn't spin off a copy: unknown error",
      ),
    )
  })

  // ── push 409 with an UNPARSEABLE body → plain toast fallback ─────────────
  it("falls back to a plain push-failed toast when a 409 body isn't a parseable rejection", async () => {
    mockGetGitRemotes.mockResolvedValue({ remotes: [remote()], working_branch: "dev" })
    // status !== "rejected_diverged" so parseGitPushRejection returns null.
    const garbage = { detail: { status: "something_else", oops: true } }
    mockGitPush.mockRejectedValue(
      new ApiError("HTTP 409 conflict", 409, JSON.stringify(garbage), garbage),
    )
    render(<RemotePushControl pendingSaveCount={0} />)
    // Enabled implies the remotes have loaded AND the sole remote is selected;
    // clicking in that window would no-op on a disabled button.
    await waitFor(() => expect(screen.getByTestId("git-push-button")).toBeEnabled())
    fireEvent.click(screen.getByTestId("git-push-button"))
    await waitFor(() =>
      expect(mockAddToast).toHaveBeenCalledWith("error", "Push failed: HTTP 409 conflict"),
    )
    // No honest fork modal — the body couldn't be parsed.
    expect(screen.queryByTestId("git-push-rejected")).not.toBeInTheDocument()
  })

  it("surfaces a malformed matching rejection instead of leaking a parser rejection", async () => {
    mockGetGitRemotes.mockResolvedValue({ remotes: [remote()], working_branch: "dev" })
    const malformed = { detail: { status: "rejected_diverged" } }
    mockGitPush.mockRejectedValue(
      new ApiError("HTTP 409 conflict", 409, JSON.stringify(malformed), malformed),
    )
    render(<RemotePushControl pendingSaveCount={0} />)
    // Enabled implies the remotes have loaded AND the sole remote is selected;
    // clicking in that window would no-op on a disabled button.
    await waitFor(() => expect(screen.getByTestId("git-push-button")).toBeEnabled())
    fireEvent.click(screen.getByTestId("git-push-button"))

    await waitFor(() =>
      expect(mockAddToast).toHaveBeenCalledWith(
        "error",
        "Push failed: GitPushRejection: invalid contract at /remote: required",
      ),
    )
    expect(screen.queryByTestId("git-push-rejected")).not.toBeInTheDocument()
  })

  it("falls back to a plain push-failed toast when a 409 carries no detail body", async () => {
    mockGetGitRemotes.mockResolvedValue({ remotes: [remote()], working_branch: "dev" })
    mockGitPush.mockRejectedValue(new ApiError("HTTP 409 conflict", 409, "no body"))
    render(<RemotePushControl pendingSaveCount={0} />)
    // Enabled implies the remotes have loaded AND the sole remote is selected;
    // clicking in that window would no-op on a disabled button.
    await waitFor(() => expect(screen.getByTestId("git-push-button")).toBeEnabled())
    fireEvent.click(screen.getByTestId("git-push-button"))
    await waitFor(() =>
      expect(mockAddToast).toHaveBeenCalledWith("error", "Push failed: no body"),
    )
    expect(screen.queryByTestId("git-push-rejected")).not.toBeInTheDocument()
  })

  it("keeps a parsed rejection visible when its best-effort remote refresh fails", async () => {
    mockGetGitRemotes
      .mockResolvedValueOnce({ remotes: [remote()], working_branch: "dev" })
      .mockRejectedValueOnce(new Error("transient remote refresh failure"))
    const rejection = {
      status: "rejected_diverged",
      remote: "origin",
      working: { status: "diverged", ahead: 1, behind: 2 },
      ledger: { status: "synced", ahead: 0, behind: 0 },
      message: "Remote history diverged.",
      is_rewrite: false,
    }
    mockGitPush.mockRejectedValue(
      new ApiError("HTTP 409", 409, JSON.stringify({ detail: rejection }), {
        detail: rejection,
      }),
    )

    render(<RemotePushControl pendingSaveCount={0} />)
    // Enabled implies the remotes have loaded AND the sole remote is selected;
    // clicking in that window would no-op on a disabled button.
    await waitFor(() => expect(screen.getByTestId("git-push-button")).toBeEnabled())
    fireEvent.click(screen.getByTestId("git-push-button"))

    await waitFor(() => expect(screen.getByTestId("git-push-rejected")).toBeInTheDocument())
    expect(mockGetGitRemotes).toHaveBeenCalledTimes(2)
    expect(mockAddToast).not.toHaveBeenCalledWith(
      "error",
      expect.stringMatching(/Push failed|malformed divergence response/),
    )
  })

  // ── canCatchUp mixed leg-state matrix ────────────────────────────────────
  // Behind-only on either leg, no leg ahead/diverged → "Catch up" offered.
  it("offers Catch up when only the working leg is behind (ledger synced)", async () => {
    mockGetGitRemotes.mockResolvedValue({
      remotes: [
        remote({
          working: { status: "behind", ahead: 0, behind: 1 },
          ledger: { status: "synced", ahead: 0, behind: 0 },
        }),
      ],
      working_branch: "dev",
    })
    render(<RemotePushControl pendingSaveCount={0} />)
    await waitFor(() => expect(screen.getByTestId("git-catch-up-button")).toBeInTheDocument())
  })

  it("offers Catch up when only the ledger leg is behind (working synced)", async () => {
    mockGetGitRemotes.mockResolvedValue({
      remotes: [
        remote({
          working: { status: "synced", ahead: 0, behind: 0 },
          ledger: { status: "behind", ahead: 0, behind: 2 },
        }),
      ],
      working_branch: "dev",
    })
    render(<RemotePushControl pendingSaveCount={0} />)
    await waitFor(() => expect(screen.getByTestId("git-catch-up-button")).toBeInTheDocument())
  })

  // A leg ahead (local work the remote lacks) blocks the clean fast-forward,
  // even when the other leg is behind → no Catch up button.
  it("does NOT offer Catch up when the working leg is ahead while the ledger is behind", async () => {
    mockGetGitRemotes.mockResolvedValue({
      remotes: [
        remote({
          working: { status: "ahead", ahead: 1, behind: 0 },
          ledger: { status: "behind", ahead: 0, behind: 2 },
        }),
      ],
      working_branch: "dev",
    })
    render(<RemotePushControl pendingSaveCount={0} />)
    await waitFor(() => expect(screen.getByTestId("git-push-control")).toBeInTheDocument())
    expect(screen.queryByTestId("git-catch-up-button")).not.toBeInTheDocument()
  })

  it("does NOT offer Catch up when the ledger leg is diverged while the working is behind", async () => {
    mockGetGitRemotes.mockResolvedValue({
      remotes: [
        remote({
          working: { status: "behind", ahead: 0, behind: 1 },
          ledger: { status: "diverged", ahead: 1, behind: 1 },
        }),
      ],
      working_branch: "dev",
    })
    render(<RemotePushControl pendingSaveCount={0} />)
    await waitFor(() => expect(screen.getByTestId("git-push-control")).toBeInTheDocument())
    expect(screen.queryByTestId("git-catch-up-button")).not.toBeInTheDocument()
  })

  // No leg behind (both synced / ahead-only) → nothing to catch up to.
  it("does NOT offer Catch up when no leg is behind (both synced)", async () => {
    mockGetGitRemotes.mockResolvedValue({
      remotes: [
        remote({
          working: { status: "synced", ahead: 0, behind: 0 },
          ledger: { status: "synced", ahead: 0, behind: 0 },
        }),
      ],
      working_branch: "dev",
    })
    render(<RemotePushControl pendingSaveCount={0} />)
    await waitFor(() => expect(screen.getByTestId("git-push-aheadbehind")).toBeInTheDocument())
    expect(screen.queryByTestId("git-catch-up-button")).not.toBeInTheDocument()
  })

  describe("Bring in", () => {
    it("is named after the remote's default and opens the dialog for the selected remote", async () => {
      mockGetGitRemotes.mockResolvedValue({ remotes: [remote({ default_branch: "develop" })], working_branch: "dev" })
      mockCheckBringIn.mockReturnValue(new Promise(() => {}))
      render(<RemotePushControl pendingSaveCount={0} />)
      const button = await screen.findByTestId("git-bring-in-button")
      expect(button).toHaveTextContent("Bring in develop")
      fireEvent.click(button)
      expect(await screen.findByTestId("bring-in-dialog")).toHaveTextContent("Bring in develop from origin")
      expect(mockCheckBringIn).toHaveBeenCalledWith("origin")
      // Push and Catch up wait while the dialog is open.
      expect(screen.getByTestId("git-push-button")).toBeDisabled()
    })

    it("asks for the milestone first and checks again once it is committed", async () => {
      const useGitStore = (await import("../../stores/useGitStore")).default
      mockGetGitRemotes.mockResolvedValue({ remotes: [remote({ default_branch: "main" })], working_branch: "dev" })
      mockCheckBringIn
        .mockRejectedValueOnce(Object.assign(new Error("Commit your saves as a milestone before bringing in main."), {
          rawDetail: { error_code: "pending_saves", message: "Commit your saves as a milestone before bringing in main." },
        }))
        .mockReturnValue(new Promise(() => {}))
      render(<RemotePushControl pendingSaveCount={2} />)
      fireEvent.click(await screen.findByTestId("git-bring-in-button"))
      await waitFor(() => expect(useGitStore.getState().modal).toBe("milestone"))
      expect(screen.queryByTestId("bring-in-dialog")).toBeNull()
      act(() => {
        useGitStore.getState().notifyMilestoneCommitted()
        useGitStore.getState().closeModal()
      })
      expect(await screen.findByTestId("bring-in-dialog")).toBeInTheDocument()
      expect(mockCheckBringIn).toHaveBeenCalledTimes(2)
    })

    it("does not open again when the milestone dialog closes without a milestone", async () => {
      const useGitStore = (await import("../../stores/useGitStore")).default
      mockGetGitRemotes.mockResolvedValue({ remotes: [remote({ default_branch: "main" })], working_branch: "dev" })
      mockCheckBringIn.mockRejectedValueOnce(Object.assign(new Error("Commit your saves as a milestone before bringing in main."), {
        rawDetail: { error_code: "pending_saves", message: "Commit your saves as a milestone before bringing in main." },
      }))
      render(<RemotePushControl pendingSaveCount={2} />)
      fireEvent.click(await screen.findByTestId("git-bring-in-button"))
      await waitFor(() => expect(useGitStore.getState().modal).toBe("milestone"))
      act(() => useGitStore.getState().closeModal())
      // A milestone made later, from elsewhere, does not bring the dialog back.
      act(() => useGitStore.getState().notifyMilestoneCommitted())
      await waitFor(() => expect(screen.getByTestId("git-push-button")).not.toBeDisabled())
      expect(screen.queryByTestId("bring-in-dialog")).toBeNull()
      expect(mockCheckBringIn).toHaveBeenCalledTimes(1)
    })

    it("Cancel closes the dialog and frees Push", async () => {
      mockGetGitRemotes.mockResolvedValue({ remotes: [remote({ default_branch: "main" })], working_branch: "dev" })
      mockCheckBringIn.mockReturnValue(new Promise(() => {}))
      render(<RemotePushControl pendingSaveCount={0} />)
      fireEvent.click(await screen.findByTestId("git-bring-in-button"))
      const dialog = await screen.findByTestId("bring-in-dialog")
      fireEvent.click(within(dialog).getByRole("button", { name: "Cancel" }))
      await waitFor(() => expect(screen.queryByTestId("bring-in-dialog")).toBeNull())
      expect(screen.getByTestId("git-push-button")).not.toBeDisabled()
    })
  })
})
