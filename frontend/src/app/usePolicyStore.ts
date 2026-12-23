/**
 * The policy's page's policy (specs/workbench): everything under one reference, read as the page
 * opens and again as an entry of it is archived or restored. The newest load wins, and one the
 * quote store refused says why until it is asked again (specs/frontend-shared, "Late answers").
 */
import { create } from "zustand"
import { fetchAppPolicy } from "../api/app"
import { apiErrorStatus } from "../api/errors"
import type { WorkbenchAppPolicyResponse } from "../api/types"
import { answer, newest, requestKind } from "../utils/answers"
import { appErrorMessage, storeRefused } from "./quoteValues"

interface PolicyState {
  /** The reference asked for. */
  reference: string | null
  policy: WorkbenchAppPolicyResponse | null
  status: "idle" | "loading" | "ready" | "missing" | "error"
  error: string | null
  /** The refusals of the quote store answered in a row, each the page's cue to ask again; 0 while it answers. */
  refusals: number
  /** Read `reference`'s policy: the one showing stays until it is answered, any other gives way at once. */
  load: (reference: string) => Promise<void>
  /** Read the policy again after a change to an entry of `reference`, unless the page has since moved to another. */
  reload: (reference: string) => Promise<void>
}

const policyAsked = requestKind()

const usePolicyStore = create<PolicyState>()((set, get) => ({
  reference: null,
  policy: null,
  status: "idle",
  error: null,
  refusals: 0,
  load: async (reference) => {
    const { status, refusals } = get()
    const again = get().reference === reference && (status === "ready" || (status === "error" && refusals > 0))
    if (!again) set({ reference, policy: null, status: "loading", error: null, refusals: 0 })
    await answer([newest(policyAsked)], fetchAppPolicy(reference), {
      ok: (policy) => set({ policy, status: "ready", error: null, refusals: 0 }),
      failed: (error) =>
        set((s) => ({
          policy: null,
          status: apiErrorStatus(error) === 404 ? "missing" : "error",
          error: appErrorMessage(error),
          refusals: storeRefused(error) ? s.refusals + 1 : 0,
        })),
    })
  },
  reload: async (reference) => {
    if (get().reference === reference) await get().load(reference)
  },
}))

export default usePolicyStore
