import { importAppRows, priceAppQuote } from "../api/app"
import type { FormSpec, WorkbenchAppQuoteEntry } from "../api/types"
import useWorkbenchFormStore from "../stores/useWorkbenchFormStore"
import useWorkbenchPreviewStore from "../stores/useWorkbenchPreviewStore"
import useWorkbenchPricingStore from "../stores/useWorkbenchPricingStore"
import useWorkbenchViewStore from "../stores/useWorkbenchViewStore"
import { answer, watch } from "../utils/answers"
import { QUOTE_DETAILS, QUOTE_DETAILS_NAME, referenceName, transactionType } from "../utils/quoteIdentity"
import { newQuoteValues } from "../utils/sheetValues"
import type { SampleRow } from "../utils/workbenchForm"
import { appErrorMessage, releaseMoved, storeMisfits, type Values } from "./quoteValues"
import useAppStore from "./useAppStore"

/** The quote `values` are of when it is an MTA or a cancellation, by the identity the app set on them; null for any other. */
function changeEntry(form: FormSpec, values: Values): WorkbenchAppQuoteEntry | null {
  if (transactionType(values) === "quote") return null
  const [details = {}] = values[QUOTE_DETAILS_NAME] ?? []
  return { reference: String(details[referenceName(form)]), option: Number(details[QUOTE_DETAILS.quote_option]) }
}

/**
 * Put the underwriter app's release (specs/workbench) in the stores Preview draws from:
 * the form read as at `revision`, Preview showing the app's quote rather than a sample, the
 * quote priced through the app's own route on that
 * revision of release `release` rather than on a pipeline in an editor, its Imports run
 * through the app's route on that revision too, an MTA or a cancellation as the entry it is
 * in both, a pricing the quote store's tables refuse
 * said in the bar naming each table and column that does not fit, and a new quote, holding
 * its columns' defaults, until a quote opens.
 */
export function openRelease(form: FormSpec, revision: string, release: string): void {
  useWorkbenchFormStore.getState().install(form, revision)
  useWorkbenchViewStore.setState({ underwriterApp: true })
  useWorkbenchViewStore.getState().showMode("preview")
  useWorkbenchPricingStore.getState().setQuotePricer((sheets, quote) => {
    const priced = priceAppQuote(revision, release, quote, changeEntry(sheets, quote))
    // The page is for another release than the one serving it: Reload, not a failed price,
    // while this is the app's pricer.
    void answer([watch(useWorkbenchPricingStore, (state) => state.quotePricer)], priced, {
      failed: (error) => {
        if (releaseMoved(error)) useAppStore.getState().noteReleaseChanged()
      },
    })
    return priced.then(
      ({ tables, request, row_numbers, charge }) => ({ tables, sample: request, row_numbers, charge }),
      (error: unknown) => {
        // Tables that do not fit are named in the bar's own words, on one line.
        if (storeMisfits(error) !== null) throw new Error(appErrorMessage(error, { oneLine: true }))
        throw error
      },
    )
  })
  useWorkbenchPreviewStore
    .getState()
    .setImporter((componentId, values, file) => importAppRows(revision, release, componentId, values, changeEntry(form, values), file))
  useWorkbenchPreviewStore.getState().open(structuredClone(newQuoteValues(form.schema)) as Record<string, SampleRow[]>, null, false)
}
