/**
 * The project's workbench (specs/workbench): whether it is enabled in haute.toml
 * (GET /api/workbench), its tables, sample and response tables, with the columns the quote
 * store keeps in each table that the form does not, as its saved form defines them now
 * (GET /api/workbench/tables), and the form itself with the file's revision
 * (GET /api/workbench/form), saved against that revision and captured on the save ledger
 * (PUT /api/workbench/form); a params file's header and a column's values, what allowed
 * values are read from (GET /api/workbench/params); and the SQL that brings each hosted
 * environment's tables to a form (POST /api/workbench/store-sql); the sample priced and
 * charged on the pipeline in the editor (POST /api/workbench/price); the workbook an Export
 * writes from Preview's last pricing (POST /api/workbench/export); and the test quotes
 * (specs/workbench, Test quotes): listed, saved, opened, run, accepted and deleted
 * under /api/workbench/test-quotes, none of them with a deadline of the panel's own,
 * so a write is never reported failed while it is under way.
 */

import { expectGeneratedContract } from "../types/generatedContractValidation"
import { post, postRawStream, request } from "./client"
import { chargedAmounts } from "../utils/transactionDetails"
import type {
  EntryCharge,
  FormSpec,
  PreparedGraph,
  WorkbenchFormResponse,
  WorkbenchFormSaveResponse,
  WorkbenchParamFileResponse,
  WorkbenchCatalogueTable,
  WorkbenchStatusResponse,
  WorkbenchStoreCatalogueResponse,
  WorkbenchStoreCompareResponse,
  WorkbenchStoreRename,
  WorkbenchStoreSqlResponse,
  WorkbenchTablesResponse,
  WorkbenchTestQuoteOpenResponse,
  WorkbenchTestQuoteRunResponse,
  WorkbenchTestQuotesAcceptResponse,
  WorkbenchTestQuotesResponse,
  WorkbenchTestQuoteTarget,
  WorkbenchTestQuoteWriteResponse,
} from "./types"

// Loads with the first response, so it never reaches the initial bundle.
const workbenchValidators = () => import("../generated/api-contracts.workbench.validators.mjs")

export async function fetchWorkbenchStatus(): Promise<WorkbenchStatusResponse> {
  const data = await request<unknown>("/api/workbench")
  return expectGeneratedContract(
    "WorkbenchStatusResponse",
    (await workbenchValidators()).validateWorkbenchStatusResponse,
    data,
  )
}

export async function fetchWorkbenchTables(): Promise<WorkbenchTablesResponse> {
  const data = await request<unknown>("/api/workbench/tables")
  return expectGeneratedContract(
    "WorkbenchTablesResponse",
    (await workbenchValidators()).validateWorkbenchTablesResponse,
    data,
  )
}

/**
 * The SQL that brings each environment the project declares to `form`, as the view
 * holds it, from the form the default branch holds (`branch`) or from none.
 */
export async function fetchStoreSql(form: FormSpec, start: "branch" | "none"): Promise<WorkbenchStoreSqlResponse> {
  const data = await request<unknown>("/api/workbench/store-sql", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ form, start }),
  })
  return expectGeneratedContract(
    "WorkbenchStoreSqlResponse",
    (await workbenchValidators()).validateWorkbenchStoreSqlResponse,
    data,
  )
}

/** The server bounds a read of an environment's database itself: the analyst's first
 * sign-in of the process opens their browser and is waited on for up to five minutes
 * (azure-identity's own wait), then the connection and each statement have their deadlines.
 * A browser deadline would report a failed check while the sign-in window is still open. */
const DATABASE_READ = { timeout: null } as const

/**
 * The tables `environment`'s database holds, read through its connection in connections.toml
 * under the analyst's own sign-in, with the quotes holding values in each table and column.
 * Reuses the project's saved snapshot unless refresh explicitly requests a new database read.
 */
export async function fetchStoreCatalogue(environment: string, refresh: boolean): Promise<WorkbenchStoreCatalogueResponse> {
  const data = await request<unknown>("/api/workbench/store-catalogue", {
    ...DATABASE_READ,
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ environment, refresh }),
  })
  return expectGeneratedContract(
    "WorkbenchStoreCatalogueResponse",
    (await workbenchValidators()).validateWorkbenchStoreCatalogueResponse,
    data,
  )
}

/**
 * `form`, as the view holds it, compared with `tables`, what `environment`'s database holds,
 * the columns in `renames` paired as renames: its differences, extras and the SQL from them.
 */
export async function fetchStoreCompare(
  form: FormSpec,
  environment: string,
  tables: WorkbenchCatalogueTable[],
  renames: WorkbenchStoreRename[],
  target: string,
): Promise<WorkbenchStoreCompareResponse> {
  const data = await request<unknown>("/api/workbench/store-compare", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ form, environment, tables, renames, target }),
  })
  return expectGeneratedContract(
    "WorkbenchStoreCompareResponse",
    (await workbenchValidators()).validateWorkbenchStoreCompareResponse,
    data,
  )
}

/** What pricing a quote gave: the values its sheets sent, as the server typed them, its output tables' rows by the table's name, and what it charges. */
export interface PricedQuote {
  /** A many-row input table's filled rows in order, which lines its output rows up with its input rows by key. An MTA or a cancellation is priced on its policy with these over it. */
  sample: Readonly<Record<string, unknown>>
  tables: Readonly<Record<string, readonly Readonly<Record<string, unknown>>[]>>
  /** What the index holds of each row the quote holds, by the name of each many-row table with inputs and outputs: `sample` leaves out one the sheets show nothing of, and `tables` one the pipeline gave nothing. */
  rows_held: Readonly<Record<string, readonly unknown[]>>
  /** Null for a saved quote whose history another Haute kept, which this one does not read. */
  charge: EntryCharge | null
}

/** The sample as Preview priced it, which always says what it charges and what it was priced on. */
export interface PricedSample extends PricedQuote {
  /** The request priced, as the server read the sample: of an MTA or a cancellation, all it holds of its policy, what its sheets hide of it too. */
  priced: Readonly<Record<string, unknown>>
  /** That in the cells the sheets of a change of it open with. */
  cells: FormSpec["sample"]
  charge: EntryCharge
}

/** Whether `price` is Preview's of the sample. */
export const isPricedSample = <P extends PricedQuote>(price: P): price is P & PricedSample => "priced" in price && price.charge !== null

/**
 * The sample of `form`, as the view holds it, saved or not, priced and charged on `graph`, the
 * pipeline open in the editor, with the data source it is on (POST /api/workbench/price):
 * throws with the reason when the pipeline cannot price it. It is given no time limit, as a
 * preview of the pipeline is given none.
 */
export async function priceWorkbenchSample(graph: PreparedGraph, form: FormSpec, source: string): Promise<PricedSample> {
  const data = await post<unknown>("/api/workbench/price", { graph, form, source }, { timeout: null })
  const { error, ...priced } = expectGeneratedContract(
    "WorkbenchPriceResponse",
    (await workbenchValidators()).validateWorkbenchPriceResponse,
    data,
  )
  if (error !== null) throw new Error(error)
  if (!isPricedSample(priced)) throw new Error("The price came back without what it charges")
  return priced
}

/** A file an Export wrote: its name and its bytes. */
export interface ExportedFile {
  fileName: string
  blob: Blob
}

/** What runs an Export to an Excel workbook of cells on what a sheet shows, by the Export's id. */
export type CellsExporter = (componentId: string) => Promise<ExportedFile>

/** The file an export's answer holds, named by its `Content-Disposition`. */
export async function exportedFile(response: Response): Promise<ExportedFile> {
  const fileName = attachmentName(response.headers.get("Content-Disposition"))
  if (fileName === null) throw new Error("The export's answer names no file")
  return { fileName, blob: await response.blob() }
}

/** A `Content-Disposition`'s file name: its `filename*` decoded, else its `filename`; null when it names none. */
export function attachmentName(disposition: string | null): string | null {
  if (disposition === null) return null
  const encoded = /filename\*=UTF-8''([^;\s]+)/i.exec(disposition)
  if (encoded !== null) return decodeURIComponent(encoded[1])
  const plain = /filename="([^"]*)"/i.exec(disposition)
  return plain === null ? null : plain[1]
}

/**
 * The workbook the Export `componentId` of `form`, as the view holds it, writes from
 * `price`, Preview's last pricing (POST /api/workbench/export), in one attempt: a refusal
 * throws with the server's reason.
 */
export async function exportWorkbenchFile(form: FormSpec, componentId: string, { priced, tables, charge }: PricedSample): Promise<ExportedFile> {
  return exportedFile(await postRawStream("/api/workbench/export", { form, component: componentId, priced, tables, charge: chargedAmounts(charge) }))
}

export async function fetchWorkbenchForm(): Promise<WorkbenchFormResponse> {
  const data = await request<unknown>("/api/workbench/form")
  return expectGeneratedContract(
    "WorkbenchFormResponse",
    (await workbenchValidators()).validateWorkbenchFormResponse,
    data,
  )
}

/**
 * Write the form, quoting the revision it was read at (null for a form never saved). A
 * file that changed since answers 409 with a `stale_document_revision` detail and is
 * left as it is. A save that lands answers the form with its new revision and what its
 * capture on the save ledger gave, as the pipeline's save does.
 */
/** Write the form; `workingBranch` is the branch the tab shows, and the server refuses the
 *  save (`branch_changed`), writing nothing, when the project has moved to another. */
export async function saveWorkbenchForm(
  form: FormSpec,
  baseRevision: string,
  workingBranch: string | null,
): Promise<WorkbenchFormSaveResponse> {
  const data = await request<unknown>("/api/workbench/form", {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ form, base_revision: baseRevision, working_branch: workingBranch }),
  })
  return expectGeneratedContract(
    "WorkbenchFormSaveResponse",
    (await workbenchValidators()).validateWorkbenchFormSaveResponse,
    data,
  )
}

/**
 * A params file's header, with the distinct values of `column` when one is named: what a
 * column's allowed values are read from. A file or column that cannot give them answers 409
 * with why.
 */
export async function fetchParamFile(file: string, column?: string): Promise<WorkbenchParamFileResponse> {
  const query = new URLSearchParams({ file, ...(column === undefined ? {} : { column }) })
  const data = await request<unknown>(`/api/workbench/params?${query}`)
  return expectGeneratedContract(
    "WorkbenchParamFileResponse",
    (await workbenchValidators()).validateWorkbenchParamFileResponse,
    data,
  )
}


/** The test quotes' calls wait on the server: a write that landed but whose answer was slow
 * is not reported failed, and, as every write, it is sent once. */
const TEST_QUOTE_CALL = { timeout: null } as const

function testQuotePath(file: string, action = ""): string {
  return `/api/workbench/test-quotes/${encodeURIComponent(file)}${action}`
}

/** The test-quote folder's files by name, and the branch they were read on. */
export async function fetchTestQuotes(): Promise<WorkbenchTestQuotesResponse> {
  const data = await request<unknown>("/api/workbench/test-quotes", TEST_QUOTE_CALL)
  return expectGeneratedContract(
    "WorkbenchTestQuotesResponse",
    (await workbenchValidators()).validateWorkbenchTestQuotesResponse,
    data,
  )
}

/**
 * Save the sample as saved: under a new `name`, or over the test quote `replace` names; on
 * `branch`, the form folder's `formRevision` the panel saved.
 */
export async function saveTestQuote(args: {
  name?: string
  replace?: WorkbenchTestQuoteTarget
  branch: string
  formRevision: string
}): Promise<WorkbenchTestQuoteWriteResponse> {
  const data = await request<unknown>("/api/workbench/test-quotes", {
    ...TEST_QUOTE_CALL,
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      name: args.name ?? null,
      replace: args.replace ?? null,
      branch: args.branch,
      form_revision: args.formRevision,
    }),
  })
  return expectGeneratedContract(
    "WorkbenchTestQuoteWriteResponse",
    (await workbenchValidators()).validateWorkbenchTestQuoteWriteResponse,
    data,
  )
}

/** A test quote's values put back onto `form`, as the view holds it, and what was not. */
export async function openTestQuote(file: string, form: FormSpec): Promise<WorkbenchTestQuoteOpenResponse> {
  const data = await request<unknown>(testQuotePath(file, "/open"), {
    ...TEST_QUOTE_CALL,
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ form }),
  })
  return expectGeneratedContract(
    "WorkbenchTestQuoteOpenResponse",
    (await workbenchValidators()).validateWorkbenchTestQuoteOpenResponse,
    data,
  )
}

/** A test quote priced on the project as saved and compared with its expected answer. */
export async function runTestQuote(file: string): Promise<WorkbenchTestQuoteRunResponse> {
  const data = await request<unknown>(testQuotePath(file, "/run"), { ...TEST_QUOTE_CALL, method: "POST" })
  return expectGeneratedContract(
    "WorkbenchTestQuoteRunResponse",
    (await workbenchValidators()).validateWorkbenchTestQuoteRunResponse,
    data,
  )
}

/** Accept the new answers of `quotes`, priced again on the server on the run's `basis`. */
export async function acceptTestQuotes(args: {
  branch: string
  basis: string
  quotes: WorkbenchTestQuoteTarget[]
}): Promise<WorkbenchTestQuotesAcceptResponse> {
  const data = await request<unknown>("/api/workbench/test-quotes/accept", {
    ...TEST_QUOTE_CALL,
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(args),
  })
  return expectGeneratedContract(
    "WorkbenchTestQuotesAcceptResponse",
    (await workbenchValidators()).validateWorkbenchTestQuotesAcceptResponse,
    data,
  )
}

/** Delete a test quote, while it is still `revision` on `branch`. */
export async function deleteTestQuote(file: string, revision: string, branch: string): Promise<WorkbenchTestQuoteWriteResponse> {
  const query = new URLSearchParams({ revision, branch })
  const data = await request<unknown>(`${testQuotePath(file)}?${query}`, { ...TEST_QUOTE_CALL, method: "DELETE" })
  return expectGeneratedContract(
    "WorkbenchTestQuoteWriteResponse",
    (await workbenchValidators()).validateWorkbenchTestQuoteWriteResponse,
    data,
  )
}
